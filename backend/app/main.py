"""HTTP API + static frontend."""
from __future__ import annotations

import json
import shutil
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, jobs
from .pipeline import llm, media

app = FastAPI(title="Slate: AI episode reviewer", docs_url="/api/docs", openapi_url="/api/openapi.json")

ALLOWED = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}


@app.on_event("startup")
def _startup() -> None:
    config.JOBS_DIR.mkdir(parents=True, exist_ok=True)
    jobs.recover()


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "llm": llm.available(), "models": {
        "judge": config.MODEL_JUDGE, "scan": config.MODEL_SCAN}}


@app.post("/api/reviews")
async def create_review(file: UploadFile = File(...)) -> dict:
    name = Path(file.filename or "episode.mp4").name
    if Path(name).suffix.lower() not in ALLOWED:
        raise HTTPException(415, "Upload a video file (MP4, MOV, M4V, WebM, MKV or AVI).")
    jid, dst = jobs.create(name)
    size = 0
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    with dst.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                out.close()
                shutil.rmtree(jobs.job_dir(jid), ignore_errors=True)
                raise HTTPException(413, f"The file is larger than {config.MAX_UPLOAD_MB} MB.")
            out.write(chunk)
    try:
        info = media.probe(dst)
    except Exception:
        shutil.rmtree(jobs.job_dir(jid), ignore_errors=True)
        raise HTTPException(422, "This file could not be read as a video. Upload an MP4, MOV or WebM episode.")
    if info.duration > config.MAX_DURATION_S:
        shutil.rmtree(jobs.job_dir(jid), ignore_errors=True)
        raise HTTPException(422, f"Episodes up to {int(config.MAX_DURATION_S // 60)} minutes are supported; "
                                 f"this one is {info.duration / 60:.1f} minutes.")
    jobs.start(jid, dst)
    return {"id": jid}


@app.get("/api/reviews")
def list_reviews() -> list[dict]:
    return jobs.list_jobs()


@app.get("/api/reviews/{jid}")
def get_review(jid: str) -> JSONResponse:
    meta = _meta(jid)
    if meta.get("status") == "done":
        p = jobs.job_dir(jid) / "result.json"
        if p.exists():
            meta["result"] = json.loads(p.read_text())
            meta["result"].pop("candidates", None)
    return JSONResponse(meta, headers={"Cache-Control": "no-store"})


@app.get("/api/reviews/{jid}/candidates")
def get_candidates(jid: str) -> list[dict]:
    """Everything the inspectors raised before verification (for transparency / debugging)."""
    _meta(jid)
    p = jobs.job_dir(jid) / "result.json"
    if not p.exists():
        raise HTTPException(404, "Not finished yet.")
    return json.loads(p.read_text()).get("candidates", [])


@app.get("/api/reviews/{jid}/video")
def get_video(jid: str) -> FileResponse:
    _meta(jid)
    d = jobs.job_dir(jid)
    p = d / "proxy.mp4"
    if not p.exists():
        p = next(iter(sorted(d.glob("upload.*"))), None)
    if p is None or not p.exists():
        raise HTTPException(404, "Video not available yet.")
    return FileResponse(p, media_type="video/mp4")


@app.get("/api/reviews/{jid}/files/{kind}/{name}")
def get_file(jid: str, kind: str, name: str) -> FileResponse:
    _meta(jid)
    if kind not in ("evidence", "thumbs", "faces") or "/" in name or ".." in name:
        raise HTTPException(404)
    p = jobs.job_dir(jid) / kind / name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=86400"})


def _meta(jid: str) -> dict:
    if "/" in jid or ".." in jid:
        raise HTTPException(404)
    meta = jobs.read(jid)
    if meta is None:
        raise HTTPException(404, "No review with this id.")
    return meta


# ---- frontend (built by Vite) -------------------------------------------------
if config.FRONTEND_DIST.exists():
    app.mount("/assets", StaticFiles(directory=config.FRONTEND_DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    def spa(path: str) -> FileResponse:
        f = config.FRONTEND_DIST / path
        if path and f.is_file() and config.FRONTEND_DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(config.FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})
