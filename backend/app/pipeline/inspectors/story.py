"""Story and pacing: hook, slow stretches, cliffhanger, clarity.

The judge reads the episode as structured data (shot-by-shot log, timed transcript,
measured pacing) and sees the opening and closing frames, then applies explicit
microdrama craft rules instead of a vague "is this good?".
"""
from __future__ import annotations

from typing import Literal

import numpy as np
from pydantic import BaseModel, Field

from ... import config
from .. import llm
from ..frames import resize_long
from ..prompts import STRATEGIST
from ..schema import Candidate, Evidence, ReviewContext


class StoryNote(BaseModel):
    t: float = Field(description="Seconds from the start where the note applies (start of the stretch).")
    end: float = Field(description="End of the stretch in seconds (same as t for a moment).")
    subtype: Literal["weak_hook", "slow_stretch", "weak_cliffhanger", "confusing_beat", "exposition",
                     "dead_air", "abrupt_transition", "repetition"]
    description: str
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


class StoryReview(BaseModel):
    logline: str = Field(description="What this episode is about in one sentence.")
    hook_assessment: str
    cliffhanger_assessment: str
    notes: list[StoryNote]


RULES = """Microdrama craft rules you apply:
- Hook: by 3 s the viewer sees a face, hears a charged line or sees a conflict; by ~5 s they know who is \
involved and what is wrong. Opening on scenery, a logo or slow atmosphere with no character or tension is weak.
- Pacing: a new piece of information, reaction or turn every ~5-10 s; cuts every ~2-5 s. A stretch of 6 s+ \
where nothing new happens (repeated reaction shots, atmosphere, no dialogue or action) drags. Dead air of \
1.5 s+ with no reaction, sound design or purpose drags.
- Cliffhanger: the last 3-5 s open a new question or threat that makes the next episode necessary, ideally on \
a line or reveal, ending on a hard out. Trailing off, resolving the tension, or ending mid-beat is weak.
- Clarity: the viewer must understand who wants what. Unexplained jumps in place/time or a reveal the viewer \
cannot parse are notes. Characters explaining things they both know is exposition.
Only write a story note when the problem is clear; a solid episode may have none, and three is the most an \
episode warrants: pick the ones that matter most for retention. Use the episode's own moments in your \
description (quote the line or describe the shot)."""

SYSTEM = STRATEGIST + "\n\nYour task now is STORY AND PACING.\n" + RULES


def _pacing(ctx: ReviewContext) -> str:
    d = np.array([s.duration for s in ctx.shots])
    words = ctx.audio.words()
    gaps = []
    prev = 0.0
    for w in words:
        if w.start - prev >= 2.5:
            gaps.append((prev, w.start))
        prev = w.end
    if ctx.info.duration - prev >= 2.5:
        gaps.append((prev, ctx.info.duration))
    first_line = ctx.audio.lines[0].start if ctx.audio.lines else None
    long_shots = [f"#{s.index + 1} ({s.start:.1f}s, {s.duration:.1f}s)" for s in ctx.shots if s.duration >= 5]
    return (f"Duration {ctx.info.duration:.1f}s, {len(ctx.shots)} shots, median shot {np.median(d):.1f}s, "
            f"longest {d.max():.1f}s. First spoken line at {first_line if first_line is not None else 'never'}"
            f"{'s' if first_line is not None else ''}. Stretches without dialogue >= 2.5s: "
            f"{', '.join(f'{a:.1f}-{b:.1f}s' for a, b in gaps) or 'none'}. Shots >= 5s: {', '.join(long_shots) or 'none'}.")


def run(ctx: ReviewContext) -> list[Candidate]:
    shots = "\n".join(f"#{s.index + 1} {s.start:.1f}-{s.end:.1f}s [{ctx.shot_log.get(s.index, {}).get('shot_type', '?')}]"
                      f" {ctx.shot_log.get(s.index, {}).get('summary', '(no log)')}" for s in ctx.shots)
    dur = ctx.info.duration
    bible = (ctx.series.brief() + "\n\n") if ctx.series is not None else ""
    content = [llm.text_block(
        f"{bible}Pacing measurements: {_pacing(ctx)}\n\nShot-by-shot:\n{shots}\n\nTranscript:\n"
        f"{ctx.audio.transcript_text() or '(no dialogue)'}\n\nOpening frames:")]
    for t in (0.3, 1.5, 3.0, 5.0):
        if t < dur and (f := ctx.frames.get(t)) is not None:
            content += llm.labelled(f"{t:.1f}s", resize_long(f, 640), 640)
    content.append(llm.text_block("Closing frames:"))
    for t in (dur - 5.0, dur - 3.0, dur - 1.5, dur - 0.3):
        if t > 0 and (f := ctx.frames.get(t)) is not None:
            content += llm.labelled(f"{t:.1f}s", resize_long(f, 640), 640)
    out = llm.call_structured(stage="story", model=config.MODEL_JUDGE, system=SYSTEM, content=content,
                              schema=StoryReview, ledger=ctx.ledger, effort="high", max_tokens=16000)
    if out is None:
        return []
    ctx.characters["story"] = {"logline": out.logline, "hook": out.hook_assessment,
                               "cliffhanger": out.cliffhanger_assessment}
    cands = []
    for n in sorted(out.notes, key=lambda n: -n.confidence)[:3]:
        t = float(min(max(n.t, 0.0), dur - 0.1))
        cands.append(Candidate(source="story", category="story", subtype=n.subtype, t=t,
                               end=float(min(max(n.end, t), dur)), description=n.description,
                               severity=n.severity, confidence=n.confidence,
                               shots=[ctx.shot_at(t).index], evidence=[Evidence(ctx.safe_t(t))],
                               needs_visual_check=False))
    ctx.progress("story", "Assessed hook, pacing and cliffhanger")
    return cands
