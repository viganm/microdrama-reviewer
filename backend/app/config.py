"""Runtime configuration. Everything tunable lives here so the eval harness can sweep it."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
load_dotenv(ROOT / ".env")

BACKEND_DIR = ROOT / "backend"
MODELS_DIR = BACKEND_DIR / "models"
DATA_DIR = Path(os.getenv("DATA_DIR", ROOT / "data"))
JOBS_DIR = DATA_DIR / "jobs"
FRONTEND_DIST = ROOT / "frontend" / "dist"

# ---- Claude models ------------------------------------------------------------
# Opus does the judging (verification, story, continuity reasoning); the cheap
# tier does the wide per-frame scanning where we need many looks, not deep ones.
MODEL_JUDGE = os.getenv("MODEL_JUDGE", "claude-opus-5-5")
MODEL_SCAN = os.getenv("MODEL_SCAN", "claude-sonnet-5-5")
MODEL_FAST = os.getenv("MODEL_FAST", "claude-haiku-5-5")
MODEL_DIRECTOR = os.getenv("MODEL_DIRECTOR", MODEL_JUDGE)
DIRECTOR_PER_WINDOW = int(os.getenv("DIRECTOR_PER_WINDOW", "99"))   # selection happens later, in judge.select
TECH_NOTES_MAX = int(os.getenv("TECH_NOTES_MAX", "5"))
SERIES_LIBRARY = os.getenv("SERIES_LIBRARY", "1") != "0"   # 0 = review from the video alone
LLM_CONCURRENCY = int(os.getenv("LLM_CONCURRENCY", "12"))

# $ per 1M tokens (input, output, cache_read). Used for the per-review cost meter.
PRICING = {
    "claude-opus-5-5": (4.00, 20.00, 0.20),
    "claude-sonnet-5-5": (2.00, 10.00, 0.10),
    "claude-haiku-5-5": (0.10, 0.50, 0.01),
}

# ---- Perception ---------------------------------------------------------------
SIGNAL_WIDTH = 128            # full-fps signal pass (cuts, flashes, freezes)
ANALYSIS_FPS = 10             # face / mouth tracking pass
ANALYSIS_WIDTH = 540
KEYFRAME_FPS = 2              # full-resolution stills kept on disk for inspection
FACE_EMBED_EVERY = 3          # embed every Nth analysis frame per track

# SFace cosine similarity: OpenCV's published same-identity threshold is 0.363.
FACE_SAME_ID = 0.363
FACE_CLUSTER_LINK = 0.30      # looser link so drifted shots stay attached to their character

WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
def _effective_cpus() -> int:
    """CPUs this process may actually use. In a container os.cpu_count() reports the host's cores,
    not the cgroup quota, and sizing thread pools from it oversubscribes the CPU badly."""
    try:
        quota, period = Path("/sys/fs/cgroup/cpu.max").read_text().split()[:2]
        if quota != "max":
            return max(1, int(int(quota) / int(period)))
    except (OSError, ValueError):
        pass
    try:
        return max(1, len(os.sched_getaffinity(0)))
    except AttributeError:
        return os.cpu_count() or 4


CPUS = int(os.getenv("CPUS", "0")) or _effective_cpus()
# Whisper runs in parallel with the face pass and ffmpeg; give it about half the cores so the
# three do not oversubscribe the CPU (that alone made perception 4x slower in testing).
WHISPER_THREADS = int(os.getenv("WHISPER_THREADS", "0")) or max(2, CPUS // 2)
CV_THREADS = int(os.getenv("CV_THREADS", "0")) or max(1, CPUS // 4)
FFMPEG_THREADS = max(1, CPUS // 4)

MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "600"))
MAX_DURATION_S = float(os.getenv("MAX_DURATION_S", "420"))
