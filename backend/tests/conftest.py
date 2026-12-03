import os
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="slate-test-"))


def write_video(path: Path, frames: list[np.ndarray], fps: int = 30, audio: np.ndarray | None = None) -> Path:
    h, w = frames[0].shape[:2]
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", str(fps),
           "-i", "-"]
    wav = None
    if audio is not None:
        import soundfile as sf
        wav = path.with_suffix(".wav")
        sf.write(str(wav), audio, 16000)
        cmd += ["-i", str(wav), "-c:a", "aac", "-shortest"]
    cmd += ["-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "18", str(path)]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    for f in frames:
        p.stdin.write(np.ascontiguousarray(f).tobytes())
    p.stdin.close()
    assert p.wait() == 0
    return path


def textured(color, h=320, w=180, seed=0, t=0):
    """A coloured frame with gentle moving texture, so it is not a 'freeze'."""
    rng = np.random.default_rng(seed)
    base = np.zeros((h, w, 3), np.uint8)
    base[:] = color
    noise = rng.integers(0, 40, (h, w, 1), dtype=np.uint8)
    yy = (np.arange(h)[:, None] + t * 2) % 40 < 20
    return np.clip(base.astype(int) + noise + yy[..., None] * 25, 0, 255).astype(np.uint8)


@pytest.fixture
def tmp(tmp_path):
    return tmp_path
