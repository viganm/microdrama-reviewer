"""Full-resolution stills on disk + crop helpers.

Stills are written by one ffmpeg process at STILL_FPS; any later request for "the frame
at t" resolves to the nearest still (<= 0.1 s away), which keeps crops cheap and lets the
UI show the exact evidence image the model looked at.
"""
from __future__ import annotations

import subprocess
import threading
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from .media import VideoInfo, grab_frame

STILL_FPS = 5


class FrameStore:
    def __init__(self, src: Path, root: Path, info: VideoInfo):
        self.src = src
        self.dir = root / "stills"  # root is a scratch dir; stills are deleted after the review
        self.info = info
        self.dir.mkdir(parents=True, exist_ok=True)
        self._proc: subprocess.Popen | None = None
        self._lock = threading.Lock()

    # ffmpeg's fps filter emits frame k at t = k / fps (k from 0); files are 1-indexed.
    def start(self) -> None:
        self._proc = subprocess.Popen(
            ["ffmpeg", "-y", "-v", "error", "-threads", "2", "-i", str(self.src), "-vf", f"fps={STILL_FPS}",
             "-q:v", "2", "-threads", "2", str(self.dir / "%05d.jpg")],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def wait(self) -> None:
        if self._proc is not None:
            self._proc.wait()

    def path_at(self, t: float) -> Path:
        k = int(round(max(0.0, t) * STILL_FPS))
        n = int(self.info.duration * STILL_FPS)
        k = min(k, max(0, n - 1))
        return self.dir / f"{k + 1:05d}.jpg"

    def time_of(self, t: float) -> float:
        return int(round(max(0.0, t) * STILL_FPS)) / STILL_FPS

    def exact(self, t: float) -> np.ndarray | None:
        """The exact frame at t (for events shorter than the still spacing, e.g. flash frames)."""
        return grab_frame(self.src, t)

    def get(self, t: float) -> np.ndarray | None:
        p = self.path_at(t)
        if not p.exists():
            return grab_frame(self.src, t)
        return _read(str(p))


@lru_cache(maxsize=16)
def _read(path: str) -> np.ndarray | None:
    img = cv2.imread(path, cv2.IMREAD_COLOR)
    return None if img is None else cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def crop(img: np.ndarray, box: tuple[float, float, float, float], pad: float = 0.3,
         square: bool = True, out: int | None = None) -> np.ndarray:
    """Crop a normalised (x, y, w, h) box with padding; optionally square and resized."""
    H, W = img.shape[:2]
    x, y, w, h = box[0] * W, box[1] * H, box[2] * W, box[3] * H
    cx, cy = x + w / 2, y + h / 2
    w2, h2 = w * (1 + 2 * pad), h * (1 + 2 * pad)
    if square:
        w2 = h2 = max(w2, h2)
    x0, y0 = int(max(0, cx - w2 / 2)), int(max(0, cy - h2 / 2))
    x1, y1 = int(min(W, cx + w2 / 2)), int(min(H, cy + h2 / 2))
    c = img[y0:y1, x0:x1]
    if out and c.size:
        s = out / max(c.shape[:2])
        c = cv2.resize(c, (max(1, int(c.shape[1] * s)), max(1, int(c.shape[0] * s))),
                       interpolation=cv2.INTER_CUBIC if s > 1 else cv2.INTER_AREA)
    return c


def upper_body_box(face_box: tuple[float, float, float, float]) -> tuple[float, float, float, float]:
    """Head-and-shoulders/torso region implied by a face box (for hair + wardrobe)."""
    x, y, w, h = face_box
    bw, bh = w * 3.2, h * 4.2
    return (x + w / 2 - bw / 2, y - h * 0.6, bw, bh)


def resize_long(img: np.ndarray, long_side: int) -> np.ndarray:
    h, w = img.shape[:2]
    s = long_side / max(h, w)
    return cv2.resize(img, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_CUBIC)


def save_jpeg(img: np.ndarray, path: Path, long_side: int | None = 720, quality: int = 85) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if long_side and max(img.shape[:2]) > long_side:
        img = resize_long(img, long_side)
    cv2.imwrite(str(path), cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, quality])


def draw_boxes(img: np.ndarray, boxes: list[tuple[str, tuple[float, float, float, float]]]) -> np.ndarray:
    """Overlay labelled boxes (e.g. face-cluster ids) so the model can refer to who is who."""
    out = img.copy()
    H, W = out.shape[:2]
    th = max(2, int(round(min(H, W) / 300)))
    fs = max(0.6, min(H, W) / 700)
    for label, (x, y, w, h) in boxes:
        p0 = (int(x * W), int(y * H))
        p1 = (int((x + w) * W), int((y + h) * H))
        cv2.rectangle(out, p0, p1, (255, 214, 0), th)
        (tw, tht), _ = cv2.getTextSize(label, cv2.FONT_HERSHEY_SIMPLEX, fs, th)
        cv2.rectangle(out, (p0[0], max(0, p0[1] - tht - 8)), (p0[0] + tw + 8, p0[1]), (255, 214, 0), -1)
        cv2.putText(out, label, (p0[0] + 4, max(tht, p0[1] - 5)), cv2.FONT_HERSHEY_SIMPLEX, fs, (0, 0, 0), th)
    return out
