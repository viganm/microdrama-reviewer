"""Tracking notes across cuts of the same episode.

Editors upload a new cut after each round of notes; later cuts fix an issue, move the moment
or remove it. Given the previous cut's review, we:
  1. recognise that the upload is a new cut of it (transcript similarity),
  2. map every earlier note's time onto the new cut through a word-level alignment of the two
     transcripts (edits shift everything after them),
  3. look at the earlier evidence frame next to the same moment in the new cut and decide
     whether the problem is fixed, still there, or the moment was cut.
"""
from __future__ import annotations

import difflib
import json
import re
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from pydantic import BaseModel, Field

from .. import config
from . import llm
from .frames import resize_long
from .prompts import STRATEGIST
from .schema import ReviewContext


def _norm(w: str) -> str:
    return re.sub(r"[^a-z0-9']", "", w.lower())


def _words_from_result(res: dict) -> list[tuple[str, float]]:
    """Previous reviews keep line-level transcripts; spread each line's words evenly over it."""
    out = []
    for ln in res.get("analysis", {}).get("transcript", []):
        ws = [w for w in ln["text"].split() if _norm(w)]
        if not ws:
            continue
        step = (ln["end"] - ln["start"]) / max(1, len(ws))
        out += [(_norm(w), ln["start"] + step * (k + 0.5)) for k, w in enumerate(ws)]
    return out


def similarity(a: list[tuple[str, float]], b: list[tuple[str, float]]) -> float:
    if len(a) < 5 or len(b) < 5:
        return 0.0
    return difflib.SequenceMatcher(None, [w for w, _ in a], [w for w, _ in b], autojunk=False).ratio()


def find_previous(ctx: ReviewContext, candidates: list[Path], chosen: Path | None) -> tuple[Path, dict, float] | None:
    new_words = [(_norm(w.text), w.start) for w in ctx.audio.words() if _norm(w.text)]
    best = None
    for d in ([chosen] if chosen else []) + candidates:
        p = d / "result.json"
        if not p.exists():
            continue
        try:
            res = json.loads(p.read_text())
        except json.JSONDecodeError:
            continue
        sim = similarity(_words_from_result(res), new_words)
        if d == chosen:
            return d, res, sim
        dur = res.get("video", {}).get("duration", 0)
        if sim >= 0.45 and 0.6 < ctx.info.duration / max(dur, 1) < 1.6 and (best is None or sim > best[2]):
            best = (d, res, sim)
    return best


def time_map(old: list[tuple[str, float]], new: list[tuple[str, float]]):
    """Return f(t_old) -> (t_new, anchored) from matching word runs of the two transcripts."""
    sm = difflib.SequenceMatcher(None, [w for w, _ in old], [w for w, _ in new], autojunk=False)
    pairs = []
    for blk in sm.get_matching_blocks():
        if blk.size >= 2:
            pairs += [(old[blk.a + k][1], new[blk.b + k][1]) for k in range(blk.size)]
    pairs.sort()
    if not pairs:
        return lambda t: (t, False)
    xs = np.array([p[0] for p in pairs])
    ys = np.array([p[1] for p in pairs])

    def f(t: float) -> tuple[float, bool]:
        j = int(np.argmin(np.abs(xs - t)))
        if abs(xs[j] - t) > 6.0:            # no dialogue nearby: carry the nearest anchor's offset
            return t + float(ys[j] - xs[j]), False
        if xs[0] <= t <= xs[-1]:            # piecewise-linear between the surrounding anchors
            return float(np.interp(t, xs, ys)), True
        return t + float(ys[j] - xs[j]), True
    return f


class Status(BaseModel):
    status: Literal["fixed", "still_there", "removed", "unclear"]
    explanation: str = Field(description="One short sentence: what changed or what is still wrong.")


SYSTEM = STRATEGIST + """

Your task now is CHECKING A NEW CUT against a note written on the previous cut. You get the note, the frame it \
was written on, and frames from the matching moment of the new cut. Decide: fixed (the problem is gone in the new \
cut), still_there (the same problem is visible again), removed (the moment or shot is no longer in the new cut), \
or unclear (cannot be judged from frames, e.g. an audio-only note with no visible change). Be concrete."""


def carry_over(ctx: ReviewContext, prev_dir: Path, prev: dict, sim: float) -> dict:
    old_words = _words_from_result(prev)
    new_words = [(_norm(w.text), w.start) for w in ctx.audio.words() if _norm(w.text)]
    fmap = time_map(old_words, new_words)
    issues = prev.get("issues", [])

    def one(i: dict):
        t_new, anchored = fmap(i["t"])
        t_new = float(min(max(t_new, 0.0), ctx.info.duration - 0.05))
        content = [llm.text_block(f"Note on the previous cut at {i['t']:.1f}s [{i['category_label']}]: "
                                  f"{i['description']}\n\nFrame the note was written on (previous cut):")]
        ev = next((e for e in i.get("evidence", []) if not e.get("zoom")), (i.get("evidence") or [None])[0])
        if ev:
            img = cv2.imread(str(prev_dir / ev["src"]))
            if img is not None:
                content.append(llm.image_block(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), 720))
        content.append(llm.text_block(f"Matching moment in the new cut (around {t_new:.1f}s"
                                      f"{', aligned by dialogue' if anchored else ', estimated'}):"))
        for dt in (-0.6, 0.0, 0.6):
            f = ctx.frames.get(min(max(t_new + dt, 0.0), ctx.info.duration - 0.05))
            if f is not None:
                content += llm.labelled(f"new cut {t_new + dt:.1f}s", resize_long(f, 720), 720)
        st = llm.call_structured(stage="cuts", model=config.MODEL_SCAN, system=SYSTEM, content=content,
                                 schema=Status, ledger=ctx.ledger, effort="low", max_tokens=2000)
        return {"prev_id": i["id"], "prev_t": i["t"], "t": round(t_new, 2), "anchored": anchored,
                "category": i["category"], "category_label": i["category_label"], "severity": i["severity"],
                "description": i["description"], "status": st.status if st else "unclear",
                "explanation": st.explanation if st else ""}

    notes = llm.pmap(one, issues)
    counts = {k: sum(n["status"] == k for n in notes) for k in ("fixed", "still_there", "removed", "unclear")}
    ctx.progress("cuts", f"Checked {len(notes)} notes from the previous cut")
    return {"id": prev_dir.name, "filename": _filename(prev_dir), "similarity": round(sim, 2),
            "notes": notes, "counts": counts}


def _filename(d: Path) -> str:
    try:
        return json.loads((d / "job.json").read_text()).get("filename", d.name)
    except (OSError, json.JSONDecodeError):
        return d.name
