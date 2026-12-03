"""Audio notes from measurements. Claude cannot hear, so it judges numbers plus context:
which measured level jumps, drop-outs and hard edits are real problems and which are
intended (a scene change, a music sting, a deliberate silence)."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ... import config
from .. import llm
from ..prompts import STRATEGIST
from ..schema import Candidate, Evidence, ReviewContext

IGNORED = {"word_across_cut", "abrupt_end"}  # an episode ending on a hard cut is normal for a cliffhanger  # L-cuts/J-cuts are normal editing; only meaningful combined with a hard drop


class AudioNote(BaseModel):
    event: int = Field(description="Index of the measured event this note is about.")
    subtype: Literal["volume_jump", "abrupt_cut", "dropout", "missing_voice", "clipping",
                     "level_inconsistent", "room_tone_jump"]
    description: str
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


class AudioReview(BaseModel):
    notes: list[AudioNote]


SYSTEM = STRATEGIST + """

Your task now is AUDIO. You cannot hear the episode; instead you get precise measurements: a list of detected \
audio events (level jumps on cuts, drop-outs, sound stopping dead on an edit, dialogue lines much louder or \
quieter than the rest, clipping), the transcript with each line's level, and the shot list with what happens in \
each shot. Decide which events a strategist would note. A level change that coincides with a scene change, a \
deliberate music hit or a dramatic silence is fine; a dialogue line 8+ dB off the rest of the conversation, \
background ambience that jumps on a cut inside one scene, audio that cuts mid-word, or a drop-out in the middle \
of a scene are notes. AI-voiced episodes often have the ambience bed shift a little on cuts; only note a bed jump \
when it is large and clearly audible inside one continuous scene, and at most once per episode. Do not write notes about the episode's overall loudness (delivery normalises it); judge \
changes within the episode. Merge events that are the same problem; one note per real problem."""


def run(ctx: ReviewContext) -> list[Candidate]:
    a = ctx.audio
    events = [e for e in a.events if e["kind"] not in IGNORED]
    if not a.present:
        return [Candidate(source="audio", category="audio", subtype="missing_audio", t=0.0,
                          description="The episode has no audio track.", severity="critical", confidence=1.0,
                          needs_visual_check=False)]
    if not events and -20 < a.integrated_db < -10:
        return []
    shots = "\n".join(f"#{s.index + 1} {s.start:.1f}-{s.end:.1f}s: "
                      f"{ctx.shot_log.get(s.index, {}).get('summary', '')} "
                      f"[{ctx.shot_log.get(s.index, {}).get('location', '')}]" for s in ctx.shots)
    ev_txt = "\n".join(f"[{i}] {e['kind']} at {e['t']:.2f}s: {e['detail']}"
                       + (f" (line: \"{e['text']}\")" if e.get("text") else "") for i, e in enumerate(events))
    lines = "\n".join(f"{ln.start:.2f}-{ln.end:.2f}s ({ln.level_db:.0f} dBFS): {ln.text.strip()}" for ln in a.lines)
    content = [llm.text_block(
        f"Integrated level (approx, active audio): {a.integrated_db:.1f} dBFS; sample peak {a.peak_dbfs:.1f} dBFS.\n\n"
        f"Detected events:\n{ev_txt or '(none)'}\n\nTranscript with line levels:\n{lines or '(no dialogue)'}\n\n"
        f"Shots:\n{shots}")]
    out = llm.call_structured(stage="audio", model=config.MODEL_JUDGE, system=SYSTEM, content=content,
                              schema=AudioReview, ledger=ctx.ledger, effort="medium", max_tokens=8000)
    cands = []
    if out is None:
        return cands
    for n in out.notes:
        if not 0 <= n.event < len(events):
            continue
        e = events[n.event]
        cands.append(Candidate(source="audio", category="audio", subtype=n.subtype, t=e["t"], end=e.get("end"),
                               description=n.description, severity=n.severity, confidence=n.confidence,
                               shots=[ctx.shot_at(e["t"]).index], evidence=[Evidence(ctx.safe_t(e["t"]))],
                               needs_visual_check=False, data={"event": e}))
    ctx.progress("audio", f"Judged {len(events)} measured audio events")
    return cands
