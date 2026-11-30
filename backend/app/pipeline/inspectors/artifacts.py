"""AI-artifact scan per shot: a filmstrip across the shot (for morphing/glitches over time)
plus zoomed crops of every detected hand and face (for anatomy).

Why crops: VLMs count fingers from priors when the hand is small in a busy frame
("VLMs are Biased", arXiv 2505.23941); a tight, upscaled crop forces them to look.
Why a filmstrip: generation artifacts are temporal (a hand that melts for 6 frames, an
object that blinks out of existence) and a single still cannot show them.
"""
from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from ... import config
from .. import hands as hand_det
from .. import llm
from ..frames import crop, resize_long
from ..prompts import STRATEGIST
from ..schema import Candidate, Evidence, ReviewContext


class ArtifactFinding(BaseModel):
    ref: str = Field(description="Id of the frame or crop where it is clearest, exactly as labelled (e.g. F2, H1, P0).")
    subtype: Literal["extra_fingers", "missing_fingers", "fused_fingers", "hand_distortion", "face_distortion",
                     "eye_artifact", "teeth_artifact", "body_distortion", "duplicate_limb", "morphing",
                     "object_glitch", "background_warp", "text_garbled", "rendering_glitch", "frozen_motion",
                     "physics_violation"]
    description: str
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


class ArtifactReview(BaseModel):
    hands_checked: list[str] = Field(description="For each hand crop id: 'H#: N fingers visible, looks ok/defective'.")
    findings: list[ArtifactFinding]


SYSTEM = STRATEGIST + """

Your task now is AI-GENERATION ARTIFACTS only, in one continuous shot. You get a filmstrip of frames across \
the shot (F0, F1, ...) and zoomed crops of every hand (H#) and face (P#) the detectors found.

Check, deliberately and one by one:
- Every hand crop: count the fingers you can actually see; look for extra, missing, fused or boneless fingers, \
impossible bends, hands melting into objects or other hands. Write your count in hands_checked before deciding.
- Every face crop: asymmetric or misaligned eyes, smeared or melting features, warped jaw, garbled teeth.
- Across the filmstrip: objects, limbs, clothing or faces that morph, duplicate, appear or vanish within the \
shot; background that warps or swims; garbled text; frozen motion; physically impossible movement.

Motion blur, depth-of-field blur, partial occlusion by frame edges and stylised lighting are NOT defects. \
A hand partly hidden behind an object is not missing fingers. Only report what you can clearly see; it is \
fine to report nothing."""


def _sample_times(shot) -> list[float]:
    d = shot.duration
    if d < 1.0:
        n = 2
    elif d < 3.0:
        n = 3
    elif d < 6.0:
        n = 4
    else:
        n = 5
    m = min(0.15, d / 6)
    return list(np.linspace(shot.start + m, shot.end - m, n))


def run(ctx: ReviewContext) -> list[Candidate]:
    def one(shot):
        if shot.duration < 0.4:
            return shot, None, {}
        log = ctx.shot_log.get(shot.index, {})
        if log.get("shot_type") in ("title_card", "transition"):
            return shot, None, {}
        refs: dict[str, tuple[float, tuple | None]] = {}
        film: list[dict] = []
        crops: list[dict] = []
        times = _sample_times(shot)
        for i, t in enumerate(times):
            f = ctx.frames.get(t)
            if f is None:
                continue
            fid = f"F{i}"
            refs[fid] = (t, None)
            film += llm.labelled(f"{fid} at {t:.2f}s", resize_long(f, 900), 900)
            # Crops from the middle samples (and all samples on short shots).
            if len(times) <= 3 or 0 < i < len(times) - 1:
                for hd in hand_det.detect(f):
                    hid = f"H{sum(k.startswith('H') for k in refs)}"
                    refs[hid] = (t, hd["box"])
                    crops += llm.labelled(f"{hid}: hand from {fid}", crop(f, hd["box"], pad=0.45, out=384), 384)
                for tr in ctx.faces.tracks_in(t - 0.1, t + 0.1):
                    ob = min(tr.obs, key=lambda o: abs(o.t - t))
                    if abs(ob.t - t) > 0.2 or ob.box[2] < 0.07:
                        continue
                    pid = f"P{sum(k.startswith('P') for k in refs)}"
                    refs[pid] = (t, ob.box)
                    crops += llm.labelled(f"{pid}: face from {fid}", crop(f, ob.box, pad=0.25, out=320), 320)
        if not film:
            return shot, None, {}
        head = (f"Shot {shot.index + 1}, {shot.start:.2f}s-{shot.end:.2f}s. "
                f"What happens: {log.get('summary', 'unknown')}.")
        content = [llm.text_block(head + "\nFilmstrip:")] + film
        if crops:
            content += [llm.text_block("Zoomed crops:")] + crops
        out = llm.call_structured(stage="artifacts", model=config.MODEL_SCAN, system=SYSTEM, content=content,
                                  schema=ArtifactReview, ledger=ctx.ledger, effort="medium", max_tokens=8000)
        return shot, out, refs

    cands: list[Candidate] = []
    for shot, out, refs in llm.pmap(one, ctx.shots):
        if out is None:
            continue
        for f in out.findings:
            t, box = refs.get(f.ref, (ctx.safe_t(shot.mid, shot), None))
            ev = [Evidence(t, "crop" if box else "frame", box, f.ref)]
            if box is not None:
                ev.append(Evidence(t, "frame"))
            cands.append(Candidate(
                source="artifacts", category="visual", subtype=f.subtype, t=ctx.safe_t(t, shot),
                description=f.description, severity=f.severity, confidence=f.confidence,
                evidence=ev, shots=[shot.index], data={"ref": f.ref}))
    ctx.progress("artifacts", f"Scanned {len(ctx.shots)} shots for generation artifacts")
    return cands
