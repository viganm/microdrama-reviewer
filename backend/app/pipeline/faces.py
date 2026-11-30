"""Face tracks, identities and mouth motion.

A 10 fps pass at 540 px wide runs:
  * YuNet face detection (OpenCV Zoo, Apache-2.0)
  * SFace identity embeddings (OpenCV Zoo, Apache-2.0) on aligned crops
  * MediaPipe FaceLandmarker on each face crop -> inner-lip gap and jawOpen blendshape

Detections are linked into per-shot tracks (IoU), tracks are clustered into
characters across the episode (average-linkage on cosine similarity), and every
track keeps a mouth-openness time series for the lip-sync check.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mpt
from mediapipe.tasks.python import vision

from .. import config
from .media import VideoInfo, frame_stream
from .signals import Shot

_local = threading.local()


def _models():
    if not hasattr(_local, "det"):
        cv2.setNumThreads(config.CV_THREADS)
        _local.det = cv2.FaceDetectorYN.create(
            str(config.MODELS_DIR / "face_detection_yunet_2023mar.onnx"), "", (320, 320), 0.7, 0.3, 50)
        _local.rec = cv2.FaceRecognizerSF.create(
            str(config.MODELS_DIR / "face_recognition_sface_2021dec.onnx"), "")
        opts = vision.FaceLandmarkerOptions(
            base_options=mpt.BaseOptions(model_asset_path=str(config.MODELS_DIR / "face_landmarker.task")),
            output_face_blendshapes=True, num_faces=1, running_mode=vision.RunningMode.IMAGE,
            min_face_detection_confidence=0.3, min_face_presence_confidence=0.3)
        _local.lmk = vision.FaceLandmarker.create_from_options(opts)
    return _local.det, _local.rec, _local.lmk


@dataclass
class FaceObs:
    t: float
    box: tuple[float, float, float, float]   # x, y, w, h normalised to frame
    score: float
    frontal: float                           # 1 = frontal, 0 = profile
    mouth: float | None = None               # inner-lip gap / face height
    jaw: float | None = None                 # MediaPipe jawOpen blendshape


@dataclass
class FaceTrack:
    id: int
    shot: int
    obs: list[FaceObs] = field(default_factory=list)
    embs: list[np.ndarray] = field(default_factory=list)
    cluster: int = -1
    sim_to_cluster: float = 1.0

    @property
    def start(self) -> float:
        return self.obs[0].t

    @property
    def end(self) -> float:
        return self.obs[-1].t

    @property
    def mean_emb(self) -> np.ndarray | None:
        if not self.embs:
            return None
        m = np.mean(self.embs, axis=0)
        return m / (np.linalg.norm(m) + 1e-9)

    @property
    def size(self) -> float:
        return float(np.median([o.box[2] for o in self.obs]))

    def best(self) -> FaceObs:
        """Most usable frame for a portrait crop: big, frontal, confidently detected."""
        return max(self.obs, key=lambda o: o.box[2] * o.box[3] * (0.4 + o.frontal) * o.score)

    def to_dict(self) -> dict:
        b = self.best()
        return {
            "id": self.id, "shot": self.shot, "cluster": self.cluster,
            "start": round(self.start, 2), "end": round(self.end, 2),
            "size": round(self.size, 3), "sim_to_cluster": round(self.sim_to_cluster, 3),
            "best_t": round(b.t, 2), "best_box": [round(v, 4) for v in b.box],
            "n_emb": len(self.embs),
        }


def _iou(a, b) -> float:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    return inter / (aw * ah + bw * bh - inter + 1e-9)


def _frontalness(row: np.ndarray) -> float:
    rex, rey, lex, ley, nx, ny = row[4:10]
    eye_d = abs(lex - rex) + 1e-6
    mid = (rex + lex) / 2
    return float(max(0.0, 1.0 - abs(nx - mid) / (0.5 * eye_d)))


def _mouth_metrics(lmk, rgb: np.ndarray, box_px) -> tuple[float | None, float | None]:
    x, y, w, h = box_px
    cx, cy, s = x + w / 2, y + h / 2, max(w, h) * 1.7
    x0, y0 = int(max(0, cx - s / 2)), int(max(0, cy - s / 2))
    x1, y1 = int(min(rgb.shape[1], cx + s / 2)), int(min(rgb.shape[0], cy + s / 2))
    crop = rgb[y0:y1, x0:x1]
    if crop.size == 0 or min(crop.shape[:2]) < 24:
        return None, None
    crop = np.ascontiguousarray(cv2.resize(crop, (256, 256)))
    res = lmk.detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=crop))
    if not res.face_landmarks:
        return None, None
    L = res.face_landmarks[0]
    face_h = abs(L[152].y - L[10].y) + 1e-6
    gap = abs(L[14].y - L[13].y) / face_h
    jaw = None
    if res.face_blendshapes:
        for c in res.face_blendshapes[0]:
            if c.category_name == "jawOpen":
                jaw = float(c.score)
                break
    return float(gap), jaw


@dataclass
class FaceReport:
    tracks: list[FaceTrack]
    clusters: dict[int, list[int]]          # cluster id -> track ids
    fps: float

    def tracks_in(self, t0: float, t1: float) -> list[FaceTrack]:
        return [tr for tr in self.tracks if tr.end >= t0 and tr.start <= t1]


def analyze(src: Path, info: VideoInfo, shots: list[Shot]) -> FaceReport:
    det, rec, lmk = _models()
    fps = config.ANALYSIS_FPS
    width = config.ANALYSIS_WIDTH
    height = int(round(info.height * width / info.width / 2) * 2)
    det.setInputSize((width, height))
    shot_starts = np.array([s.start for s in shots])

    tracks: list[FaceTrack] = []
    active: list[FaceTrack] = []
    cur_shot = -1
    for k, rgb in frame_stream(src, fps, width, info):
        t = k / fps
        shot_idx = int(np.searchsorted(shot_starts, t, side="right") - 1)
        if shot_idx != cur_shot:
            active, cur_shot = [], shot_idx
        bgr = cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)
        _, faces = det.detect(bgr)
        if faces is None:
            faces = np.zeros((0, 15), np.float32)
        used: set[int] = set()
        for row in faces:
            x, y, w, h = row[:4]
            if w < 28 or h < 28 or row[14] < 0.75:
                continue
            nbox = (x / width, y / height, w / width, h / height)
            best, best_iou = None, 0.25
            for tr in active:
                if tr.id in used or t - tr.obs[-1].t > 0.6:
                    continue
                iou = _iou(tr.obs[-1].box, nbox)
                if iou > best_iou:
                    best, best_iou = tr, iou
            if best is None:
                best = FaceTrack(id=len(tracks), shot=shot_idx)
                tracks.append(best)
                active.append(best)
            used.add(best.id)
            obs = FaceObs(t=t, box=nbox, score=float(row[14]), frontal=_frontalness(row))
            if w >= 48:
                obs.mouth, obs.jaw = _mouth_metrics(lmk, rgb, (x, y, w, h))
            best.obs.append(obs)
            if (len(best.obs) - 1) % config.FACE_EMBED_EVERY == 0 and obs.frontal > 0.35 and w >= 40:
                aligned = rec.alignCrop(bgr, row)
                f = rec.feature(aligned).flatten()
                best.embs.append(f / (np.linalg.norm(f) + 1e-9))

    tracks = [tr for tr in tracks if len(tr.obs) >= 3 and tr.embs]
    for i, tr in enumerate(tracks):
        tr.id = i
    clusters = _cluster(tracks)
    return FaceReport(tracks=tracks, clusters=clusters, fps=fps)


def _cluster(tracks: list[FaceTrack]) -> dict[int, list[int]]:
    """Average-linkage agglomerative clustering on track embeddings."""
    n = len(tracks)
    if n == 0:
        return {}
    E = np.stack([tr.mean_emb for tr in tracks])
    S = E @ E.T
    groups = [[i] for i in range(n)]
    while len(groups) > 1:
        best, pair = -1.0, None
        for a in range(len(groups)):
            for b in range(a + 1, len(groups)):
                # Two tracks in the same shot at the same time are different people.
                if _overlap(tracks, groups[a], groups[b]):
                    continue
                s = float(np.mean(S[np.ix_(groups[a], groups[b])]))
                if s > best:
                    best, pair = s, (a, b)
        if pair is None or best < config.FACE_CLUSTER_LINK:
            break
        a, b = pair
        groups[a] += groups[b]
        del groups[b]
    groups.sort(key=lambda g: -sum(len(tracks[i].obs) for i in g))
    out: dict[int, list[int]] = {}
    for cid, g in enumerate(groups):
        out[cid] = g
        for i in g:
            tracks[i].cluster = cid
        for i in g:
            others = [j for j in g if j != i]
            tracks[i].sim_to_cluster = float(np.mean(S[i, others])) if others else 1.0
    return out


def _overlap(tracks, ga, gb) -> bool:
    for i in ga:
        for j in gb:
            a, b = tracks[i], tracks[j]
            if a.shot == b.shot and a.start <= b.end and b.start <= a.end:
                return True
    return False


def identity_matrix(report: FaceReport) -> np.ndarray:
    E = np.stack([tr.mean_emb for tr in report.tracks]) if report.tracks else np.zeros((0, 128))
    return E @ E.T
