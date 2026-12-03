"""Review jobs: a tiny file-backed queue. Each job lives in data/jobs/<id>/ (upload, proxy,
stills, evidence, job.json, result.json), so a restart loses nothing that finished."""
from __future__ import annotations

import json
import shutil
import threading
import time
import traceback
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config
from .pipeline.run import review

_executor = ThreadPoolExecutor(max_workers=int(__import__("os").getenv("MAX_PARALLEL_REVIEWS", "2")))
_lock = threading.Lock()


def job_dir(jid: str) -> Path:
    return config.JOBS_DIR / jid


def _write(jid: str, data: dict) -> None:
    d = job_dir(jid)
    d.mkdir(parents=True, exist_ok=True)
    tmp = d / "job.json.tmp"
    tmp.write_text(json.dumps(data))
    tmp.replace(d / "job.json")


def read(jid: str) -> dict | None:
    p = job_dir(jid) / "job.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text())
    except json.JSONDecodeError:
        time.sleep(0.05)
        return json.loads(p.read_text())


def _done_dir(jid: str) -> Path | None:
    if not jid or "/" in jid or ".." in jid:
        return None
    m = read(jid)
    return job_dir(jid) if m and m.get("status") == "done" else None


UPLOADS = Path(__import__("tempfile").gettempdir()) / "slate-uploads"   # container disk, not the small volume


def create(filename: str, previous: str = "", candidates: list[str] | None = None) -> tuple[str, Path]:
    # Time-sortable prefix plus 64 random bits: review links are capabilities, so they must not be guessable.
    jid = time.strftime("%y%m%d-%H%M%S-") + uuid.uuid4().hex[:16]
    d = job_dir(jid)
    d.mkdir(parents=True, exist_ok=True)
    suffix = Path(filename).suffix.lower() or ".mp4"
    _write(jid, {"id": jid, "filename": filename, "status": "uploading", "created": time.time(),
                 "previous": previous or None, "candidates": [c for c in (candidates or []) if c][:30]})
    _prune()
    UPLOADS.mkdir(parents=True, exist_ok=True)
    return jid, UPLOADS / f"{jid}{suffix}"


def start(jid: str, src: Path) -> None:
    meta = read(jid) or {"id": jid}
    meta.update({"status": "queued", "queued_at": time.time()})
    _write(jid, meta)
    _executor.submit(_run, jid, src)


def _run(jid: str, src: Path) -> None:
    meta = read(jid) or {"id": jid}
    meta.update({"status": "running", "started": time.time()})
    _write(jid, meta)

    def on_progress(state: dict) -> None:
        with _lock:
            m = read(jid) or meta
            m["progress"] = state
            _write(jid, m)

    try:
        prev = _done_dir(meta.get("previous") or "")
        cands = [d for c in meta.get("candidates", []) if (d := _done_dir(c)) is not None]
        result = review(src, job_dir(jid), on_progress, previous=prev, candidates=cands, remember=True)
        m = read(jid) or meta
        _prune()
        m.update({"status": "done", "finished": time.time(),
                  "summary": result["summary"], "duration": result["video"]["duration"],
                  "cost_usd": result["cost"]["cost_usd"], "seconds": result["timings"]["total"]})
        _write(jid, m)
    except Exception as e:
        traceback.print_exc()
        m = read(jid) or meta
        m.update({"status": "error", "error": _friendly(e), "finished": time.time()})
        _write(jid, m)
    finally:
        src.unlink(missing_ok=True)  # the upload is only needed while reviewing; the proxy stays


def _friendly(e: Exception) -> str:
    msg = str(e)
    if type(e).__name__ == "ServiceUnavailable":
        return msg
    if "No video stream" in msg or "Invalid data" in msg or "ffprobe" in msg:
        return "This file could not be read as a video. Upload an MP4, MOV or WebM episode."
    return f"The review stopped: {type(e).__name__}: {msg[:300]}"


def _size(d: Path) -> int:
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file())


def _prune() -> None:
    """The volume is small: keep the newest reviews within a count and a size budget.
    Reviews still queued or running are never touched."""
    import os
    keep_n = int(os.getenv("KEEP_REVIEWS", "40"))
    budget = int(os.getenv("MAX_STORAGE_MB", "350")) * 1024 * 1024
    total = 0
    for k, d in enumerate(sorted((d for d in config.JOBS_DIR.iterdir() if d.is_dir()), reverse=True)):
        m = read(d.name) or {}
        if m.get("status") in ("uploading", "queued", "running"):
            total += _size(d)
            continue
        total += _size(d)
        if k >= keep_n or total > budget:
            shutil.rmtree(d, ignore_errors=True)


def list_jobs(limit: int = 30) -> list[dict]:
    if not config.JOBS_DIR.exists():
        return []
    out = []
    for d in sorted(config.JOBS_DIR.iterdir(), reverse=True):
        m = read(d.name) if d.is_dir() else None
        if m:
            m.pop("progress", None)
            out.append(m)
        if len(out) >= limit:
            break
    return out


def recover() -> None:
    """Jobs interrupted by a restart are marked failed instead of spinning forever."""
    for m in list_jobs(200):
        if m.get("status") in ("queued", "running", "uploading"):
            m["status"] = "error"
            m["error"] = "The server restarted during this review. Upload the episode again."
            _write(m["id"], m)
