"""HTTP API + static frontend."""
from __future__ import annotations

import hmac
from contextlib import asynccontextmanager
import json
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import config, jobs
from .pipeline import llm, media
from .pipeline import series as series_lib

@asynccontextmanager
async def lifespan(_: FastAPI):
    config.JOBS_DIR.mkdir(parents=True, exist_ok=True)
    jobs.recover()
    yield


app = FastAPI(title="Slate: AI episode reviewer", docs_url="/api/docs", openapi_url="/api/openapi.json",
              lifespan=lifespan)

ALLOWED = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}


@app.get("/api/health")
def health() -> dict:
    return {"ok": True, "llm": llm.available(), "models": {
        "judge": config.MODEL_JUDGE, "scan": config.MODEL_SCAN}}


@app.post("/api/reviews")
async def create_review(file: UploadFile = File(...), previous: str = Form(""), candidates: str = Form("")) -> dict:
    """previous: id of a review this upload is a new cut of (optional).
    candidates: ids of this browser's earlier reviews, used to recognise a new cut automatically."""
    name = Path(file.filename or "episode.mp4").name
    if Path(name).suffix.lower() not in ALLOWED:
        raise HTTPException(415, "Upload a video file (MP4, MOV, M4V, WebM, MKV or AVI).")
    jid, dst = jobs.create(name, previous.strip(), [c.strip() for c in candidates.split(",")])
    size = 0
    limit = config.MAX_UPLOAD_MB * 1024 * 1024
    with dst.open("wb") as out:
        while chunk := await file.read(1024 * 1024):
            size += len(chunk)
            if size > limit:
                out.close()
                dst.unlink(missing_ok=True)
                shutil.rmtree(jobs.job_dir(jid), ignore_errors=True)
                raise HTTPException(413, f"The file is larger than {config.MAX_UPLOAD_MB} MB.")
            out.write(chunk)
    try:
        info = media.probe(dst)
    except Exception:
        dst.unlink(missing_ok=True)
        shutil.rmtree(jobs.job_dir(jid), ignore_errors=True)
        raise HTTPException(422, "This file could not be read as a video. Upload an MP4, MOV or WebM episode.")
    if info.duration > config.MAX_DURATION_S:
        dst.unlink(missing_ok=True)
        shutil.rmtree(jobs.job_dir(jid), ignore_errors=True)
        raise HTTPException(422, f"Episodes up to {int(config.MAX_DURATION_S // 60)} minutes are supported; "
                                 f"this one is {info.duration / 60:.1f} minutes.")
    jobs.start(jid, dst)
    return {"id": jid}


@app.get("/api/reviews")
def list_reviews(ids: str = "") -> list[dict]:
    """Only the reviews this browser created or opened (it sends their ids). There is no global listing:
    episodes are often confidential and a review link is the only key to it."""
    wanted = [i for i in ids.split(",") if i and "/" not in i and ".." not in i][:50]
    out = []
    for jid in wanted:
        m = jobs.read(jid)
        if m:
            m.pop("progress", None)
            out.append(m)
    return sorted(out, key=lambda m: -m.get("created", 0))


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
        p = next(iter(sorted(jobs.UPLOADS.glob(f"{jid}.*"))), None)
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


# ---- series library (admin) ---------------------------------------------------
# Series bibles are studio material, so they never ship in the repo or the image. An operator loads
# them onto the server's volume with a token: zip of <Series>/series.json + <Series>/cast/*.jpg.

def _admin(authorization: str | None) -> None:
    token = os.getenv("ADMIN_TOKEN", "")
    given = (authorization or "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(token, given):
        raise HTTPException(404)


@app.post("/api/admin/series")
async def add_series(file: UploadFile = File(...), authorization: str | None = Header(None)) -> dict:
    _admin(authorization)
    with tempfile.TemporaryDirectory() as tmp:
        zpath = Path(tmp) / "series.zip"
        zpath.write_bytes(await file.read())
        out = Path(tmp) / "x"
        with zipfile.ZipFile(zpath) as z:
            for m in z.infolist():
                target = (out / m.filename).resolve()
                if out.resolve() not in target.parents and target != out.resolve():
                    raise HTTPException(400, "Unsafe path in zip.")
            z.extractall(out)
        added = []
        for sj in sorted(out.rglob("series.json")):
            if "__MACOSX" in sj.parts:
                continue
            dst = series_lib.import_folder(sj.parent)
            entry = series_lib._load(dst) or {}
            added.append({"series": dst.name, "characters": {k: len(v) for k, v in entry.get("cast", {}).items()}})
    return {"added": added}


@app.get("/api/admin/series")
def list_series(authorization: str | None = Header(None)) -> list[dict]:
    _admin(authorization)
    lib = series_lib.LIB
    return [{"series": d.name, "memory_episodes": len(list((d / "memory").glob("*")))}
            for d in sorted(lib.iterdir()) if (d / "series.json").exists()] if lib.exists() else []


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
        if path == "api" or path.startswith("api/"):
            raise HTTPException(404, "No such API route.")
        f = config.FRONTEND_DIST / path
        if path and f.is_file() and config.FRONTEND_DIST in f.resolve().parents:
            return FileResponse(f)
        return FileResponse(config.FRONTEND_DIST / "index.html", headers={"Cache-Control": "no-cache"})
