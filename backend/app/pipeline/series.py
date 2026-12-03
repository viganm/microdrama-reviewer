"""Series library and series memory.

The upload is only a video, so a series is recognised from the faces in it: every face
identity found in the episode is compared (SFace) with the cast reference images of the
series in the library (series bible + cast/ images, as editors use them to generate shots).
When a series matches, the inspectors get the characters' names, their canonical look, how
they are meant to be played, and the series' own rules. After each review the episode's
character crops are added to the series memory, so later episodes are checked against
how the characters looked before.

Library layout: DATA_DIR/series/<slug>/series.json, cast/*.jpg, memory/<review>/<name>.jpg
"""
from __future__ import annotations

import json
import re
import threading
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

from .. import config
from .faces import _models
from .frames import crop, save_jpeg

LIB = config.DATA_DIR / "series"
MATCH = 0.40          # SFace cosine for "this face is that cast member" (OpenCV: 0.363 same person)
_lock = threading.Lock()
_cache: dict[str, dict] = {}


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _face_embs(img_bgr: np.ndarray) -> list[np.ndarray]:
    det, rec, _ = _models()
    h, w = img_bgr.shape[:2]
    s = min(1.0, 1280 / max(h, w))
    img = cv2.resize(img_bgr, (int(w * s), int(h * s))) if s < 1 else img_bgr
    det.setInputSize((img.shape[1], img.shape[0]))
    _, faces = det.detect(img)
    out = []
    for row in (faces if faces is not None else []):
        if row[14] < 0.8 or row[2] < 40:
            continue
        f = rec.feature(rec.alignCrop(img, row)).flatten()
        out.append(f / (np.linalg.norm(f) + 1e-9))
    return out


def _load(d: Path) -> dict | None:
    """Series bible + per-character embeddings (from cast images and from earlier episodes)."""
    key = str(d)
    with _lock:
        if key in _cache:
            return _cache[key]
    try:
        data = json.loads((d / "series.json").read_text())
    except (OSError, json.JSONDecodeError):
        return None
    cast: dict[str, list[np.ndarray]] = {}
    images: dict[str, Path] = {}
    for ref in data.get("reference_images", []):
        p = d / ref["image"]
        img = cv2.imread(str(p))
        if img is None:
            continue
        name = _canonical(ref["character"], data)
        embs = _face_embs(img)
        if embs:
            cast.setdefault(name, []).extend(embs)
            images.setdefault(name, p)
    for mem in sorted((d / "memory").glob("*/*.npy")):
        cast.setdefault(mem.stem, []).append(np.load(mem))
    entry = {"dir": d, "data": data, "cast": cast, "images": images}
    with _lock:
        _cache[key] = entry
    return entry


def _canonical(name: str, data: dict) -> str:
    """Cast file names differ in case/detail from the bible ('ELIAS VALE' vs 'Elias Vale — field lead')."""
    n = name.strip().lower()
    for c in data.get("characters", []):
        full = c["name"].lower()
        first = re.split(r"\s+[—-]\s+|\s*\(", full)[0].strip()
        if n == first or n in full or first in n:
            return re.split(r"\s+[—-]\s+", c["name"])[0].strip()
    return name.strip().title()


def invalidate() -> None:
    with _lock:
        _cache.clear()


@dataclass
class SeriesMatch:
    name: str
    dir: Path
    bible: dict
    characters: list[dict]
    names: dict[int, str] = field(default_factory=dict)            # face cluster -> character name
    sims: dict[int, float] = field(default_factory=dict)
    references: dict[str, Path] = field(default_factory=dict)      # name -> reference image
    memory: dict[str, list[Path]] = field(default_factory=dict)    # name -> crops from earlier episodes

    def brief(self) -> str:
        b = self.bible
        keep = ("logline", "tone", "visual_style", "non_negotiables")
        parts = [f"SERIES: {self.name}"] + [f"{k.upper()}: {b[k]}" for k in keep if b.get(k)]
        chars = "\n".join(f"- {c['name']}: {c.get('description', '')[:700]}" for c in self.characters)
        return "\n".join(parts) + "\nCHARACTERS:\n" + chars

    def to_dict(self) -> dict:
        return {"name": self.name, "characters": [{"cluster": f"C{c}", "name": n, "similarity": round(self.sims[c], 2)}
                                                  for c, n in self.names.items()]}


def recognise(face_report) -> SeriesMatch | None:
    if not config.SERIES_LIBRARY or not LIB.exists() or not face_report.tracks:
        return None
    clusters = {}
    for cid, ids in face_report.clusters.items():
        trs = [face_report.tracks[i] for i in ids]
        embs = [t.mean_emb for t in trs if t.mean_emb is not None]
        screen = sum(t.end - t.start for t in trs)
        if embs and screen >= 1.0:
            m = np.mean(embs, axis=0)
            clusters[cid] = (m / (np.linalg.norm(m) + 1e-9), screen)
    best = None
    for d in sorted(p for p in LIB.iterdir() if (p / "series.json").exists()):
        entry = _load(d)
        if not entry or not entry["cast"]:
            continue
        names, sims, score = {}, {}, 0.0
        for cid, (emb, screen) in clusters.items():
            cand = [(max(float(e @ emb) for e in embs), n) for n, embs in entry["cast"].items()]
            sim, n = max(cand)
            if sim >= MATCH:
                names[cid], sims[cid] = n, sim
                score += sim * min(screen, 20.0)
        strong = sum(s >= 0.5 for s in sims.values())
        if (len(names) >= 2 or strong >= 1) and (best is None or score > best[0]):
            best = (score, entry, names, sims)
    if best is None:
        return None
    _, entry, names, sims = best
    data = entry["data"]
    # one cluster per name: keep the best-matching cluster for each character
    by_name: dict[str, int] = {}
    for cid, n in names.items():
        if n not in by_name or sims[cid] > sims[by_name[n]]:
            by_name[n] = cid
    names = {cid: n for n, cid in by_name.items()}
    mem: dict[str, list[Path]] = {}
    for p in sorted((entry["dir"] / "memory").glob("*/*.jpg"), reverse=True):
        mem.setdefault(p.stem, []).append(p)
    return SeriesMatch(name=data.get("series", entry["dir"].name), dir=entry["dir"], bible=data.get("bible", {}),
                       characters=data.get("characters", []), names=names,
                       sims={c: sims[c] for c in names}, references=entry["images"], memory=mem)


def remember(match: SeriesMatch, face_report, frames, review_id: str) -> None:
    """Add this episode's look of each recognised character to the series memory."""
    out = match.dir / "memory" / review_id
    for cid, name in match.names.items():
        trs = [face_report.tracks[i] for i in face_report.clusters.get(cid, [])]
        if not trs:
            continue
        tr = max(trs, key=lambda t: t.size * len(t.obs))
        ob = tr.best()
        f = frames.get(ob.t)
        if f is None or tr.mean_emb is None:
            continue
        out.mkdir(parents=True, exist_ok=True)
        save_jpeg(crop(f, ob.box, pad=0.6, out=384), out / f"{name}.jpg", long_side=384)
        np.save(out / f"{name}.npy", tr.mean_emb)
    invalidate()


def import_folder(src: Path) -> Path:
    """Copy a series folder (series.json + cast/) into the library."""
    import shutil
    data = json.loads((src / "series.json").read_text())
    dst = LIB / slug(data.get("series", src.name))
    (dst / "cast").mkdir(parents=True, exist_ok=True)
    shutil.copy2(src / "series.json", dst / "series.json")
    for ref in data.get("reference_images", []):
        p = src / ref["image"]
        if p.exists():
            shutil.copy2(p, dst / ref["image"])
    invalidate()
    return dst
