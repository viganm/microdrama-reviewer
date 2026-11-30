"""Hand localisation (MediaPipe HandLandmarker) so hands can be inspected as zoomed crops."""
from __future__ import annotations

import threading

import cv2
import mediapipe as mp
import numpy as np
from mediapipe.tasks import python as mpt
from mediapipe.tasks.python import vision

from .. import config

_lock = threading.Lock()
_hand = None


def _model():
    global _hand
    if _hand is None:
        opts = vision.HandLandmarkerOptions(
            base_options=mpt.BaseOptions(model_asset_path=str(config.MODELS_DIR / "hand_landmarker.task")),
            num_hands=4, running_mode=vision.RunningMode.IMAGE,
            min_hand_detection_confidence=0.35, min_hand_presence_confidence=0.35)
        _hand = vision.HandLandmarker.create_from_options(opts)
    return _hand


def detect(rgb: np.ndarray, work_long: int = 720) -> list[dict]:
    """Return hands as {box: (x, y, w, h) normalised, score, spread} on a full-res RGB frame."""
    h, w = rgb.shape[:2]
    s = work_long / max(h, w)
    small = np.ascontiguousarray(cv2.resize(rgb, (int(w * s), int(h * s)), interpolation=cv2.INTER_AREA))
    with _lock:  # one shared model: MediaPipe graphs are not thread-safe and each copy costs memory
        res = _model().detect(mp.Image(image_format=mp.ImageFormat.SRGB, data=small))
    out = []
    for i, lm in enumerate(res.hand_landmarks or []):
        xs = np.array([p.x for p in lm])
        ys = np.array([p.y for p in lm])
        x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
        bw, bh = max(x1 - x0, 0.02), max(y1 - y0, 0.02)
        score = res.handedness[i][0].score if res.handedness and res.handedness[i] else 0.5
        out.append({"box": (float(x0), float(y0), float(bw), float(bh)), "score": float(score)})
    return out
