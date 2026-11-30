"""Full-frame-rate signal pass.

One cheap decode of every frame at thumbnail size gives us, per frame:
  * a content-change score (HSV histogram + luma difference)  -> hard cuts
  * a raw luma difference                                     -> freezes, flashes
  * mean luma                                                 -> flicker, black frames

Cuts are found with an adaptive rule (score far above its local neighbourhood),
the same idea as PySceneDetect's AdaptiveDetector, so fast camera motion inside a
generated shot does not get mistaken for an edit.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .. import config
from .media import VideoInfo, frame_stream


@dataclass
class Shot:
    index: int
    start: float
    end: float
    start_frame: int
    end_frame: int  # exclusive

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def mid(self) -> float:
        return (self.start + self.end) / 2

    def to_dict(self) -> dict:
        return {"index": self.index, "start": round(self.start, 3), "end": round(self.end, 3),
                "duration": round(self.duration, 3)}


@dataclass
class SignalReport:
    fps: float
    n_frames: int
    content: np.ndarray        # per-frame change score vs previous frame
    luma_diff: np.ndarray      # mean |Y_t - Y_{t-1}|
    luma: np.ndarray           # mean Y
    cuts: list[int] = field(default_factory=list)      # frame index where a new shot starts
    shots: list[Shot] = field(default_factory=list)
    events: list[dict] = field(default_factory=list)   # flash frames, freezes, black, flicker


def _hist(frame_hsv: np.ndarray) -> np.ndarray:
    h = cv2.calcHist([frame_hsv], [0, 1, 2], None, [16, 4, 4], [0, 180, 0, 256, 0, 256])
    return cv2.normalize(h, None).flatten()


def analyze(src: Path, info: VideoInfo) -> SignalReport:
    content, ldiff, luma, hists = [], [], [], []
    prev_h = prev_y = None
    for _, rgb in frame_stream(src, None, config.SIGNAL_WIDTH, info):
        hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
        y = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY).astype(np.float32)
        h = _hist(hsv)
        if prev_h is None:
            content.append(0.0)
            ldiff.append(0.0)
        else:
            hd = cv2.compareHist(prev_h, h, cv2.HISTCMP_BHATTACHARYYA)  # 0..1
            ld = float(np.mean(np.abs(y - prev_y))) / 255.0
            content.append(0.6 * hd + 0.4 * min(1.0, ld * 4))
            ldiff.append(ld * 255.0)
        luma.append(float(y.mean()))
        hists.append(h)
        prev_h, prev_y = h, y

    rep = SignalReport(fps=info.fps, n_frames=len(content), content=np.array(content),
                       luma_diff=np.array(ldiff), luma=np.array(luma))
    rep.cuts = _detect_cuts(rep.content, info.fps)
    rep.cuts, flashes = _absorb_flashes(rep.cuts, hists, info.fps)
    rep.cuts = _merge_close(rep.cuts, rep.content, info.fps)
    rep.shots = _shots_from_cuts(rep.cuts, rep.n_frames, info.fps)
    rep.events = flashes + _events(rep, info)
    rep.events = _dedupe(_spikes_to_flashes(rep.events, hists, rep.content, info.fps), info.fps)
    return rep


def _dedupe(events: list[dict], fps: float) -> list[dict]:
    flashes = sorted((e for e in events if e["kind"] == "flash_frame"), key=lambda e: (not e.get("aba"), e["t"]))
    kept: list[dict] = []
    for f in flashes:
        if all(abs(f["t"] - k["t"]) > 0.15 for k in kept):
            kept.append(f)
    covered = lambda t: any(k["t"] - 0.1 <= t <= k.get("end", k["t"]) + 0.1 for k in kept)  # noqa: E731
    rest = [e for e in events if e["kind"] != "flash_frame" and not (e["kind"] == "intra_shot_jump" and covered(e["t"]))]
    return sorted(kept + rest, key=lambda e: e["t"])


def _spikes_to_flashes(events: list[dict], hists, content: np.ndarray, fps: float) -> list[dict]:
    """An intra-shot jump that jumps back within a few frames to the same picture is an inserted
    flash (A-B-A), the cleanest glitch signature there is."""
    out, used = [], set()
    jumps = sorted((e for e in events if e["kind"] == "intra_shot_jump"), key=lambda e: e["t"])
    for e in jumps:
        fi = int(round(e["t"] * fps))
        if fi in used or fi < 1:
            continue
        for k in range(1, 6):
            j = fi + k
            if j >= len(hists):
                break
            if content[j] > 0.10 and cv2.compareHist(hists[fi - 1], hists[j], cv2.HISTCMP_BHATTACHARYYA) < 0.25 \
                    and cv2.compareHist(hists[fi - 1], hists[fi], cv2.HISTCMP_BHATTACHARYYA) > 0.3:
                out.append({"kind": "flash_frame", "t": fi / fps, "end": j / fps, "frames": k, "aba": True,
                            "detail": f"{k}-frame flash of a different image inside a continuous shot"})
                used.update(range(fi, j + 1))
                break
    keep = [e for e in events if not (e["kind"] == "intra_shot_jump" and int(round(e["t"] * fps)) in used)]
    return keep + out


def _absorb_flashes(cuts: list[int], hists: list[np.ndarray], fps: float) -> tuple[list[int], list[dict]]:
    """A-B-A: a segment of a few frames whose neighbours on both sides are the same shot is an
    inserted flash, not two edits. Remove both 'cuts' and report the flash with high confidence."""
    out, flashes, i = [], [], 0
    max_len = max(2, int(round(fps * 0.25)))
    while i < len(cuts):
        a = cuts[i]
        b = cuts[i + 1] if i + 1 < len(cuts) else None
        if b is not None and b - a <= max_len and a >= 1 and b < len(hists):
            before, after = hists[a - 1], hists[b]
            same = cv2.compareHist(before, after, cv2.HISTCMP_BHATTACHARYYA) < 0.25
            if same:
                flashes.append({"kind": "flash_frame", "t": a / fps, "end": b / fps, "frames": b - a,
                                "aba": True, "detail": f"{b - a}-frame flash of a different image inside a continuous shot"})
                i += 2
                continue
        out.append(a)
        i += 1
    return out, flashes


def _detect_cuts(score: np.ndarray, fps: float) -> list[int]:
    n = len(score)
    if n < 3:
        return []
    win = max(2, int(round(fps * 0.35)))
    cuts: list[int] = []
    min_gap = max(2, int(round(fps * 0.12)))
    for i in range(1, n):
        s = score[i]
        if s < 0.12:
            continue
        lo, hi = max(1, i - win), min(n, i + win + 1)
        neigh = np.concatenate([score[lo:i], score[i + 1:hi]])
        base = float(np.mean(neigh)) if len(neigh) else 0.0
        ratio = s / (base + 0.02)
        if (s > 0.35 and ratio > 2.2) or (s > 0.18 and ratio > 3.5) or s > 0.6:
            cuts.append(i)
    return cuts


def _merge_close(cuts: list[int], score: np.ndarray, fps: float) -> list[int]:
    min_gap = max(2, int(round(fps * 0.12)))
    out: list[int] = []
    for c in cuts:
        if out and c - out[-1] < min_gap:
            if score[c] > score[out[-1]]:
                out[-1] = c
            continue
        out.append(c)
    return out


def _shots_from_cuts(cuts: list[int], n: int, fps: float) -> list[Shot]:
    bounds = [0] + cuts + [n]
    shots = []
    for k in range(len(bounds) - 1):
        a, b = bounds[k], bounds[k + 1]
        if b <= a:
            continue
        shots.append(Shot(index=len(shots), start=a / fps, end=b / fps, start_frame=a, end_frame=b))
    return shots


def _events(rep: SignalReport, info: VideoInfo) -> list[dict]:
    """Deterministic technical events. These become candidates, never final notes on their own."""
    fps = info.fps
    ev: list[dict] = []

    # Flash frames / ultra-short shots: an inserted shot shorter than ~0.3 s reads as a glitch.
    for s in rep.shots:
        if 0 < s.duration < 0.30 and 0 < s.index < len(rep.shots) - 1:
            ev.append({"kind": "flash_frame", "t": s.start, "end": s.end,
                       "detail": f"{int(round(s.duration * fps))}-frame shot between two cuts"})

    # Black / near-black stretches (not at the very start or end).
    dark = rep.luma < 12
    for a, b in _runs(dark):
        dur = (b - a) / fps
        if dur >= 0.25 and a / fps > 0.3 and b / fps < info.duration - 0.3:
            ev.append({"kind": "black", "t": a / fps, "end": b / fps, "detail": f"{dur:.2f}s of black"})

    # Frozen video: an exact hold (no pixel change at all) inside a shot that moves around it.
    still = rep.luma_diff < 0.15
    dark_near = lambda a, b: bool(np.any(rep.luma[max(0, a - int(fps * 0.5)):b + int(fps * 0.5)] < 14))  # noqa: E731
    for a, b in _runs(still):
        dur = (b - a) / fps
        if dur < 0.6 or dark_near(a, b):
            continue
        w = int(fps * 0.6)
        before = rep.luma_diff[max(1, a - w):a]
        after = rep.luma_diff[b + 1:b + 1 + w]
        moving = max(float(np.mean(before)) if len(before) else 0, float(np.mean(after)) if len(after) else 0)
        ev.append({"kind": "freeze", "t": a / fps, "end": b / fps, "inside_motion": moving > 0.6,
                   "detail": f"picture frozen for {dur:.1f}s"})

    # Intra-shot spikes: a single-frame jump far above the shot's own motion level
    # (morph pops, frame drops, generation seams) that is not a cut.
    cutset = set(rep.cuts)
    for s in rep.shots:
        seg = rep.content[s.start_frame + 1:s.end_frame]
        if len(seg) < fps * 0.8:
            continue
        med = float(np.median(seg))
        mad = float(np.median(np.abs(seg - med))) + 1e-3
        for j, v in enumerate(seg):
            fi = s.start_frame + 1 + j
            if fi in cutset:
                continue
            z = (v - med) / (1.4826 * mad)
            if z > 12 and v > 0.10:
                ev.append({"kind": "intra_shot_jump", "t": fi / fps, "end": fi / fps,
                           "score": round(float(z), 1),
                           "detail": f"sudden picture jump inside shot {s.index + 1}"})

        # Flicker: oscillating brightness inside a shot.
        lum = rep.luma[s.start_frame:s.end_frame]
        if len(lum) > fps:
            d = np.diff(lum)
            sign_changes = np.sum(np.abs(np.diff(np.sign(d[np.abs(d) > 2.5]))) > 0)
            if sign_changes / (len(lum) / fps) > 4 and np.std(d) > 3:
                ev.append({"kind": "flicker", "t": s.start, "end": s.end,
                           "detail": f"brightness flicker inside shot {s.index + 1}"})
    return ev


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    runs, start = [], None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i
        elif not v and start is not None:
            runs.append((start, i))
            start = None
    if start is not None:
        runs.append((start, len(mask)))
    return runs
