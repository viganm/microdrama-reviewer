"""Review orchestrator.

  perception (CPU, parallel)      shots + signals | faces + mouths | transcript + loudness | stills | proxy
  inspection (Claude, parallel)   shot log, lip-sync -> characters, continuity x2, artifacts, text, audio, story
  judgement (Claude)              group -> second look on evidence -> final edit
"""
from __future__ import annotations

import json
import shutil
import tempfile
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

import numpy as np

from . import audio, faces, llm, media, signals
from .frames import FrameStore, crop, save_jpeg
from .inspectors import (artifacts, audio_judge, characters, colour, continuity, delivery, director, lipsync,
                         shot_log, story, text_audio_xcheck)
from . import cuts, judge
from . import series as series_lib
from .schema import CATEGORY_LABEL, Candidate, ReviewContext

STAGES = [
    ("ingest", "Reading the file"),
    ("perceive", "Shots, faces, mouths, speech and loudness"),
    ("shot_log", "Logging every shot like a script supervisor"),
    ("inspect", "Director's pass, characters, continuity, artifacts, delivery, audio, story"),
    ("verify", "Second look at every suspected problem"),
    ("edit", "Final edit"),
    ("cuts", "Checking notes from the previous cut"),
]

ProgressFn = Callable[[dict], None]


def review(src: Path, job_dir: Path, on_progress: ProgressFn | None = None,
           make_proxy: bool = True, keep_scratch: bool = False,
           previous: Path | None = None, candidates: list[Path] | None = None,
           remember: bool = False) -> dict:
    t_start = time.time()
    state = {"stage": "ingest", "stages": {k: {"label": l, "status": "pending", "detail": ""} for k, l in STAGES},
             "log": []}
    timings: dict[str, float] = {}

    def emit():
        if on_progress:
            on_progress(json.loads(json.dumps(state)))

    def stage(key: str, status: str, detail: str = ""):
        state["stage"] = key
        st = state["stages"][key]
        if status == "running" and st["status"] != "running":
            st["t0"] = time.time()
        if status == "done" and "t0" in st:
            timings[key] = round(time.time() - st.pop("t0"), 1)
            st["seconds"] = timings[key]
        st["status"] = status
        if detail:
            st["detail"] = detail
        emit()

    def note(stage_key: str, msg: str):
        state["log"].append({"t": round(time.time() - t_start, 1), "stage": stage_key, "msg": msg})
        state["stages"].get(stage_key, state["stages"]["inspect"])["detail"] = msg
        emit()

    # ---------------------------------------------------------------- ingest
    stage("ingest", "running")
    info = media.probe(src)
    job_dir.mkdir(parents=True, exist_ok=True)
    pool = ThreadPoolExecutor(max_workers=4)
    proxy_f = pool.submit(media.make_proxy, src, job_dir / "proxy.mp4", info) if make_proxy else None
    scratch = Path(tempfile.mkdtemp(prefix="slate-"))
    store = FrameStore(src, scratch, info)
    store.start()
    wav = scratch / "audio.wav"
    has_audio = info.has_audio and media.extract_audio(src, wav)
    stage("ingest", "done", f"{info.width}x{info.height}, {info.duration:.1f}s, {info.fps:.2f} fps")

    # ------------------------------------------------------------- perceive
    stage("perceive", "running")
    audio_f = pool.submit(audio.analyze, wav if has_audio else None, info.duration)
    sig = signals.analyze(src, info)
    note("perceive", f"{len(sig.shots)} shots, {len(sig.events)} technical events")
    face_rep = faces.analyze(src, info, sig.shots)
    note("perceive", f"{len(face_rep.tracks)} face tracks, {len(face_rep.clusters)} identities")
    aud = audio_f.result()
    audio.add_events(aud, sig.shots)
    store.wait()
    stage("perceive", "done", f"{len(sig.shots)} shots · {len(face_rep.clusters)} identities · "
                              f"{len(aud.lines)} dialogue lines")

    ledger = llm.Ledger()
    ctx = ReviewContext(job_dir=job_dir, src=src, info=info, signals=sig, faces=face_rep, audio=aud,
                        frames=store, ledger=ledger, progress=lambda k, m: note(k if k in state["stages"] else "inspect", m))

    try:
        ctx.series = series_lib.recognise(face_rep)
    except Exception:
        traceback.print_exc()
    if ctx.series:
        note("perceive", f"Recognised {ctx.series.name}: " + ", ".join(sorted(set(ctx.series.names.values()))))

    cands: list[Candidate] = [_technical(ctx, e) for e in sig.events + aud.events]
    cands = [c for c in cands if c is not None]
    final: list[Candidate] = []
    errors: list[str] = []
    prev_cut: dict | None = None

    if llm.available():
        llm.preflight()   # a dead key or empty account fails here, with a clear message, not as an empty review
        # -------------------------------------------------------- shot log
        stage("shot_log", "running")
        lip_f = pool.submit(_safe, lipsync.run, ctx, errors)
        cands += _safe(shot_log.run, ctx, errors)
        stage("shot_log", "done", f"{len(ctx.shot_log)} shots logged")

        # --------------------------------------------------------- inspect
        stage("inspect", "running")
        with ThreadPoolExecutor(max_workers=9) as ex:
            futs = [ex.submit(_safe, m.run, ctx, errors) for m in
                    (director, characters, continuity, colour, artifacts, delivery, text_audio_xcheck, audio_judge, story)]
            for f in futs:
                cands += f.result()
        cands += lip_f.result()
        if ledger.fatal:
            raise llm.ServiceUnavailable(ledger.fatal)
        stage("inspect", "done", f"{len(cands)} candidate problems")

        # ---------------------------------------------------------- verify
        stage("verify", "running")
        confirmed = judge.verify(ctx, cands)
        stage("verify", "done", f"{len(confirmed)} confirmed")

        stage("edit", "running")
        final = judge.edit(ctx, judge.select(ctx, confirmed))
        stage("edit", "done", f"{len(final)} notes")

        # ------------------------------------------------------ previous cut
        stage("cuts", "running")
        try:
            found = cuts.find_previous(ctx, candidates or [], previous)
            if found:
                prev_cut = cuts.carry_over(ctx, *found)
                c = prev_cut["counts"]
                stage("cuts", "done", f"{c['fixed']} fixed, {c['still_there']} still there, {c['removed']} removed")
            else:
                stage("cuts", "done", "no earlier cut of this episode")
        except Exception as e:  # never lose the review over the comparison
            traceback.print_exc()
            errors.append(f"previous-cut comparison: {type(e).__name__}: {e}")
            stage("cuts", "done", "comparison failed")
    else:
        errors.append("ANTHROPIC_API_KEY is not set: only deterministic technical checks ran.")
        final = [c for c in cands if c.confidence >= 0.7]
        for k in ("shot_log", "inspect", "verify", "edit", "cuts"):
            stage(k, "done", "skipped (no API key)")

    if proxy_f:
        proxy_f.result()
    pool.shutdown(wait=False)

    if ctx.series and remember:
        try:
            series_lib.remember(ctx.series, face_rep, store, job_dir.name)
        except Exception:
            traceback.print_exc()
    issues = _issues(ctx, final)
    analysis = _analysis(ctx)
    result = {
        "version": 1,
        "video": info.to_dict(),
        "issues": issues,
        "summary": {
            "total": len(issues),
            "critical": sum(i["severity"] == "critical" for i in issues),
            "by_category": {k: sum(i["category"] == k for i in issues) for k in CATEGORY_LABEL},
            "story": ctx.characters.get("story"),
        },
        "analysis": analysis,
        "previous_cut": prev_cut,
        "series": ctx.series.to_dict() if ctx.series else None,
        "candidates": [c.to_dict() for c in cands],
        "cost": ledger.to_dict(),
        "timings": {**timings, "total": round(time.time() - t_start, 1)},
        "errors": errors,
    }
    result = json.loads(json.dumps(result, default=_jsonable))
    if not keep_scratch:
        shutil.rmtree(scratch, ignore_errors=True)
    (job_dir / "result.json").write_text(json.dumps(result, indent=1))
    return result


def _jsonable(o):
    if isinstance(o, np.generic):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    if isinstance(o, (set, tuple)):
        return list(o)
    raise TypeError(type(o).__name__)


def _safe(fn, ctx, errors) -> list[Candidate]:
    try:
        return fn(ctx)
    except Exception as e:  # one inspector failing must not sink the review
        traceback.print_exc()
        errors.append(f"{fn.__module__.split('.')[-1]}: {type(e).__name__}: {e}")
        return []


def _technical(ctx: ReviewContext, e: dict) -> Candidate | None:
    """Deterministic signal events become candidates; the verifier decides if they matter."""
    kind = e["kind"]
    t = e["t"]
    if kind == "flash_frame":
        aba = e.get("aba", False)
        if not aba:
            return None  # a very short shot between two others is usually a deliberate fast cut
        desc = (f"A {e['frames']}-frame flash of an unrelated image cuts into the shot." if aba
                else f"A {e['detail']} flashes on screen.")
        return Candidate(source="signals", category="visual", subtype="flash_frame", t=t, end=e.get("end"),
                         description=desc, severity="minor", confidence=0.85 if aba else 0.55,
                         shots=[ctx.shot_at(t).index], evidence=_ev(ctx, t, exact=True), needs_visual_check=not aba)
    if kind == "intra_shot_jump" and e.get("score", 0) > 20:
        return Candidate(source="signals", category="visual", subtype="rendering_glitch", t=t,
                         description="The picture jumps abruptly mid-shot (possible generation glitch).",
                         severity="minor", confidence=0.45, shots=[ctx.shot_at(t).index],
                         evidence=_ev(ctx, t, exact=True))
    if kind == "freeze":
        # Editors hold the last frame when a generated clip runs short; strategists let holds under ~1.5 s pass.
        if e["end"] - t < 1.5:
            return None
        sure = e.get("inside_motion", False)
        return Candidate(source="signals", category="visual", subtype="frozen_frame", t=t, end=e.get("end"),
                         description=f"The picture freezes for {e['end'] - t:.1f}s mid-shot while the sound carries on."
                         if sure else f"The {e['detail']}.", severity="minor", confidence=0.8 if sure else 0.4,
                         shots=[ctx.shot_at(t).index], evidence=_ev(ctx, t), needs_visual_check=not sure)
    if kind == "black":
        return None  # dips to black are deliberate transitions in these edits; shown in Sound/analysis, not as notes
    if kind == "audio_dropout":
        # Some mixes drop to digital silence between every line; there, silence carries no signal
        # and the audio judge decides with context. Otherwise: silence punched into the middle of
        # a sentence (speech right before and after, no sentence end before it) is a drop-out.
        if sum(x["kind"] == "audio_dropout" for x in ctx.audio.events) > 4:
            return None
        words = ctx.audio.words()
        before = [w for w in words if e["t"] - 0.35 <= w.end <= e["t"] + 0.1]
        after = [w for w in words if e["end"] - 0.1 <= w.start <= e["end"] + 0.6]
        if before and after and not before[-1].text.rstrip().endswith((".", "?", "!")):
            return Candidate(source="signals", category="audio", subtype="dropout", t=t, end=e.get("end"),
                             description=f"The dialogue cuts out for {e['end'] - t:.1f}s in the middle of the line.",
                             severity="critical", confidence=0.85, shots=[ctx.shot_at(t).index],
                             evidence=_ev(ctx, t), needs_visual_check=False)
    return None


def _ev(ctx: ReviewContext, t: float, exact: bool = False):
    from .schema import Evidence
    k = "exact" if exact else "frame"
    dt = 1.5 / ctx.info.fps if exact else 0.25
    return [Evidence(max(0.0, t - dt), k, label="just before"), Evidence(t + 0.5 / ctx.info.fps, k, label="event"),
            Evidence(min(ctx.info.duration - 0.05, t + (4.0 / ctx.info.fps if exact else 0.3)), k, label="just after")]


def _issues(ctx: ReviewContext, notes: list[Candidate]) -> list[dict]:
    out = []
    ev_dir = ctx.job_dir / "evidence"
    for i, n in enumerate(sorted(notes, key=lambda n: n.t)):
        iid = f"i{i + 1:02d}"
        images = []
        for k, ev in enumerate(n.evidence[:3]):
            f = ctx.frames.exact(ev.t) if ev.kind == "exact" else ctx.frames.get(ev.t)
            if f is None:
                continue
            name = f"{iid}_{k}.jpg"
            if ev.box is not None:
                save_jpeg(crop(f, ev.box, pad=0.45, out=480), ev_dir / name, long_side=480)
            else:
                save_jpeg(f, ev_dir / name, long_side=640)
            images.append({"src": f"evidence/{name}", "t": round(ev.t, 2), "label": ev.label,
                           "zoom": ev.box is not None})
        out.append({
            "id": iid,
            "t": round(n.t, 2),
            "end": round(n.end, 2) if n.end is not None and n.end > n.t + 0.2 else None,
            "timecode": _tc(n.t),
            "category": n.category,
            "category_label": CATEGORY_LABEL[n.category],
            "subtype": n.subtype,
            "description": n.description,
            "severity": n.severity,
            "confidence": round(n.confidence, 2),
            "source": n.source,
            "sources": n.data.get("merged_sources", [n.source]),
            "reason": n.data.get("verified_reason"),
            "shots": [s + 1 for s in n.shots],
            "evidence": images,
            "box": next(([round(v, 4) for v in e.box] for e in n.evidence if e.box), None),
        })
    return out


def _tc(t: float) -> str:
    return f"{int(t // 60):02d}:{t % 60:05.2f}"


def _analysis(ctx: ReviewContext) -> dict:
    """What the system perceived, for the 'how it saw it' panel in the UI."""
    env = ctx.audio.env_db
    step = max(1, len(env) // 600)
    loud = [round(float(np.max(env[i:i + step])), 1) for i in range(0, len(env), step)]
    shots = []
    thumbs = ctx.job_dir / "thumbs"
    for s in ctx.shots:
        name = f"s{s.index + 1:03d}.jpg"
        f = ctx.frames.get(ctx.safe_t(s.mid, s))
        if f is not None and not (thumbs / name).exists():
            save_jpeg(f, thumbs / name, long_side=200, quality=78)
        log = ctx.shot_log.get(s.index, {})
        shots.append({**s.to_dict(), "thumb": f"thumbs/{name}", "summary": log.get("summary"),
                      "location": log.get("location"), "shot_type": log.get("shot_type")})
    chars = []
    for cid, ids in ctx.faces.clusters.items():
        trs = [ctx.faces.tracks[i] for i in ids]
        if not trs:
            continue
        best = max(trs, key=lambda t: t.size * len(t.obs))
        ob = best.best()
        f = ctx.frames.get(ob.t)
        name = f"c{cid}.jpg"
        if f is not None:
            save_jpeg(crop(f, ob.box, pad=0.3, out=160), ctx.job_dir / "faces" / name, long_side=160)
        chars.append({"id": f"C{cid}", "name": ctx.series.names.get(cid) if ctx.series else None,
                      "face": f"faces/{name}", "shots": sorted({t.shot + 1 for t in trs}),
                      "screen_time": round(sum(t.end - t.start for t in trs), 1),
                      "min_similarity": round(min(t.sim_to_cluster for t in trs), 2)})
    chars.sort(key=lambda c: -c["screen_time"])
    return {
        "shots": shots,
        "characters": chars[:12],
        "character_names": ctx.characters.get("characters", []),
        "transcript": [ln.to_dict() for ln in ctx.audio.lines],
        "loudness": {"step_s": round(0.05 * step, 3), "values": loud},
        "integrated_db": round(ctx.audio.integrated_db, 1),
        "language": ctx.audio.language,
        "events": [{k: (round(v, 2) if isinstance(v, float) else v) for k, v in e.items()}
                   for e in ctx.signals.events + ctx.audio.events],
    }
