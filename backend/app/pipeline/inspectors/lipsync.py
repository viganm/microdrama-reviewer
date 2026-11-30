"""Lip-sync and voice presence.

Signals (per face track, 10 fps): inner-lip gap from MediaPipe landmarks, the speech mask
from word timings, and the audio envelope. From those we measure, for every dialogue
line, whether the on-screen face is actually articulating, and for every silent stretch,
whether a face is mouthing words with no sound (the "silent lip stability" cue that
correlates best with human lip-sync ratings, THEval arXiv 2511.04520). We also estimate the
audio/mouth lag by cross-correlation.

The judge then sees a strip of mouth crops with the word being spoken under each one and
those measurements, and decides: in sync, out of sync, lips not moving, mouthing without
voice, or off-screen speaker (fine).
"""
from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from ... import config
from .. import audio as audio_mod
from .. import llm
from ..frames import crop
from ..prompts import STRATEGIST
from ..schema import Candidate, Evidence, ReviewContext

FPS = config.ANALYSIS_FPS


class LipVerdict(BaseModel):
    speaker_visible: bool = Field(description="Is the person speaking this line visible in the crops?")
    verdict: Literal["in_sync", "out_of_sync", "lips_not_moving", "mouthing_without_voice",
                     "wrong_person_moving", "off_screen_speaker", "cannot_tell"]
    description: str = Field(description="One strategist sentence describing the problem, or 'ok'.")
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


SYSTEM = STRATEGIST + """

Your task now is LIP-SYNC only. You get a strip of face crops of one on-screen character sampled every 0.2 s, \
each captioned with the word being spoken at that instant ('-' means silence), plus measurements from the \
audio and mouth-landmark analysis. Decide whether the mouth movement matches the dialogue: lips should open on \
vowels, close on m/b/p, be still in silence. Typical failures in AI video: lips frozen while the line plays, \
lips flapping during silence, mouth movement visibly early or late, the wrong character's mouth moving. \
If the speaker is clearly someone else off-screen (the visible character is listening), the verdict is \
off_screen_speaker, which is fine. Be conservative: only call out_of_sync when it is visible in the strip."""


def _series(track):
    t = np.array([o.t for o in track.obs])
    m = np.array([o.mouth if o.mouth is not None else np.nan for o in track.obs], float)
    if np.isnan(m).all():
        return t, None
    idx = np.arange(len(m))
    good = ~np.isnan(m)
    m = np.interp(idx, idx[good], m[good])
    return t, m


def _env_at(ctx: ReviewContext, times: np.ndarray) -> np.ndarray:
    env = ctx.audio.env_db
    idx = np.clip((times / 0.05).astype(int), 0, len(env) - 1)
    return env[idx]


def measure(ctx: ReviewContext) -> list[dict]:
    """Per (track, line) and per (track, silence) measurements."""
    words = ctx.audio.words()
    out = []
    for tr in ctx.faces.tracks:
        if tr.size < 0.09 or len(tr.obs) < 8:
            continue
        t, m = _series(tr)
        if m is None:
            continue
        speak = np.zeros(len(t), bool)
        for w in words:
            speak |= (t >= w.start - 0.05) & (t <= w.end + 0.05)
        motion = np.abs(np.diff(m, prepend=m[0]))
        # Dialogue lines overlapping this track.
        for li, ln in enumerate(ctx.audio.lines):
            sel = (t >= ln.start) & (t <= ln.end)
            if sel.sum() < 6:
                continue
            seg_m = m[sel]
            env = _env_at(ctx, t[sel])
            lag, corr = _xcorr(seg_m, env)
            out.append({"kind": "line", "track": tr.id, "line": li, "t0": max(ln.start, t[sel][0]),
                        "t1": min(ln.end, t[sel][-1]), "open_range": float(np.ptp(seg_m)),
                        "motion": float(np.mean(motion[sel])), "lag": lag, "corr": corr,
                        "frontal": float(np.mean([o.frontal for o, s in zip(tr.obs, sel) if s])),
                        "size": tr.size})
        # Silent stretches where the mouth keeps moving.
        quiet = ~speak
        i = 0
        while i < len(quiet):
            if quiet[i]:
                j = i
                while j < len(quiet) and quiet[j]:
                    j += 1
                if j - i >= int(0.8 * FPS):
                    seg = m[i:j]
                    mot = float(np.mean(motion[i:j]))
                    if np.ptp(seg) > 0.035 and mot > 0.008:
                        out.append({"kind": "silence", "track": tr.id, "t0": float(t[i]), "t1": float(t[j - 1]),
                                    "open_range": float(np.ptp(seg)), "motion": mot, "size": tr.size,
                                    "frontal": float(np.mean([o.frontal for o in tr.obs[i:j]]))})
                i = j
            else:
                i += 1
    return out


def _xcorr(m: np.ndarray, env: np.ndarray, max_lag: int = 6) -> tuple[float, float]:
    if len(m) < 8 or np.std(m) < 1e-4 or np.std(env) < 1e-3:
        return 0.0, 0.0
    a = (m - m.mean()) / (m.std() + 1e-9)
    b = (env - env.mean()) / (env.std() + 1e-9)
    best = (0, -1.0)
    for lag in range(-max_lag, max_lag + 1):
        if lag >= 0:
            x, y = a[lag:], b[:len(b) - lag]
        else:
            x, y = a[:lag], b[-lag:]
        if len(x) < 5:
            continue
        c = float(np.mean(x * y))
        if c > best[1]:
            best = (lag, c)
    return best[0] / FPS, best[1]


def _offsets(ctx: ReviewContext, meas: list[dict], tracks: dict) -> list[Candidate]:
    """Audio/mouth lag that departs from the episode's own typical lag. A VLM cannot see a
    0.3 s offset in stills, but cross-correlation of lip opening and speech energy can."""
    lines = [m for m in meas if m["kind"] == "line" and m["t1"] - m["t0"] >= 1.2 and m["frontal"] > 0.4]
    strong = [m for m in lines if m["corr"] >= 0.3]
    if len(strong) < 3:
        return []
    base = float(np.median([m["lag"] for m in strong]))
    out = []
    for m in strong:
        d = m["lag"] - base
        if abs(d) >= 0.25 and m["corr"] >= 0.35:
            tr = tracks[m["track"]]
            ob = min(tr.obs, key=lambda o: abs(o.t - (m["t0"] + 0.3)))
            side = "the voice trails the lips" if d < 0 else "the lips trail the voice"
            out.append(Candidate(
                source="lipsync", category="visual", subtype="lip_sync_offset", t=m["t0"], end=m["t1"],
                description=f"Dialogue is out of sync with the mouth here: {side} by about {abs(d):.1f}s.",
                severity="critical" if abs(d) >= 0.35 else "minor", confidence=min(0.85, 0.45 + m["corr"] * 0.6),
                shots=[tr.shot], evidence=[Evidence(ob.t, "crop", ob.box, "mouth"), Evidence(ob.t)],
                needs_visual_check=False, data={"lag": m["lag"], "episode_lag": base, "corr": m["corr"]}))
    return out


def _word_at(ctx: ReviewContext, t: float) -> str:
    for w in ctx.audio.words():
        if w.start - 0.03 <= t <= w.end + 0.03:
            return w.text
    return "-"


def run(ctx: ReviewContext) -> list[Candidate]:
    if not ctx.audio.present:
        return []
    meas = measure(ctx)
    tracks = {tr.id: tr for tr in ctx.faces.tracks}
    # Keep, per dialogue line, the most prominent visible face; plus clear silent-mouthing cases.
    per_line: dict[int, dict] = {}
    for m in meas:
        if m["kind"] == "line":
            cur = per_line.get(m["line"])
            score = m["size"] * (0.5 + m["frontal"]) * (m["t1"] - m["t0"])
            if cur is None or score > cur["_score"]:
                m["_score"] = score
                per_line[m["line"]] = m
    jobs = list(per_line.values()) + [m for m in meas if m["kind"] == "silence" and m["frontal"] > 0.4]

    def one(m):
        tr = tracks[m["track"]]
        t0, t1 = m["t0"], m["t1"]
        if t1 - t0 > 3.0:
            t1 = t0 + 3.0
        times = np.arange(t0, t1 + 1e-6, 0.2)
        content: list[dict] = []
        for t in times:
            ob = min(tr.obs, key=lambda o: abs(o.t - t))
            f = ctx.frames.get(t)
            if f is None:
                continue
            content += llm.labelled(f"{t:.1f}s  word: {_word_at(ctx, t)}", crop(f, ob.box, pad=0.15, out=224), 224)
        if len(content) < 6:
            return m, None
        if m["kind"] == "line":
            ln = ctx.audio.lines[m["line"]]
            head = (f"Dialogue line {ln.start:.2f}-{ln.end:.2f}s: \"{ln.text.strip()}\". Measured: lip-opening range "
                    f"{m['open_range']:.3f} (typical speech > 0.04), mouth motion {m['motion']:.4f}, "
                    f"best audio/mouth lag {m['lag']:+.1f}s (corr {m['corr']:.2f}).")
        else:
            head = (f"No dialogue is heard between {t0:.2f}s and {m['t1']:.2f}s. Measured lip-opening range "
                    f"{m['open_range']:.3f}, mouth motion {m['motion']:.4f}.")
        content.insert(0, llm.text_block(head))
        return m, llm.call_structured(stage="lipsync", model=config.MODEL_SCAN, system=SYSTEM, content=content,
                                      schema=LipVerdict, ledger=ctx.ledger, effort="medium", max_tokens=4000)

    cands = _offsets(ctx, meas, tracks)
    bad = {"out_of_sync": "lip_sync_offset", "lips_not_moving": "lips_not_moving",
           "mouthing_without_voice": "missing_voice", "wrong_person_moving": "wrong_speaker"}
    for m, v in llm.pmap(one, jobs):
        if v is None or v.verdict not in bad:
            continue
        if v.verdict == "mouthing_without_voice":
            heard = audio_mod.heard_text(ctx.audio, m["t0"] - 0.3, m["t1"] + 0.3)
            if sum(c.isalpha() for c in heard) >= 3:
                continue  # a voice is there; VAD/ASR had just missed it
        tr = tracks[m["track"]]
        ob = min(tr.obs, key=lambda o: abs(o.t - (m["t0"] + 0.3)))
        cat = "audio" if v.verdict == "mouthing_without_voice" else "visual"
        conf = v.confidence
        if v.verdict == "lips_not_moving":
            # Voice-over and inner monologue look exactly like this; only a strong case survives.
            conf *= 0.6 if m.get("open_range", 0) < 0.02 else 0.45
        cands.append(Candidate(
            source="lipsync", category=cat, subtype=bad[v.verdict], t=m["t0"], end=m["t1"],
            description=v.description, severity=v.severity, confidence=conf, shots=[tr.shot],
            evidence=[Evidence(ob.t, "crop", ob.box, "mouth"), Evidence(ob.t)],
            data={k: (round(val, 3) if isinstance(val, float) else val) for k, val in m.items() if k != "_score"}))
    ctx.progress("lipsync", f"Checked lip-sync on {len(jobs)} dialogue moments")
    return cands
