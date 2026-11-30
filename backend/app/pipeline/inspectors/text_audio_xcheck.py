"""Cross-modal text check: what is written on screen vs what is heard.

Subtitles read by the shot log are aligned with the speech transcript. A subtitle with no
matching speech means a missing voice line; a heard line with no subtitle (in an episode
that subtitles everything) is a missing subtitle; a subtitle that says something different
from the audio is a mismatch. ASR mishearings are expected, so near-homophones are not notes.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ... import config
from .. import llm
from ..prompts import STRATEGIST
from .. import audio as audio_mod
from ..schema import Candidate, Evidence, ReviewContext


def _words(s: str) -> set[str]:
    return {w for w in "".join(c.lower() if c.isalnum() else " " for c in s).split() if len(w) > 1}


def _overlap(heard: str, texts: list[dict]) -> float:
    sub = _words(" ".join(t["text"] for t in texts if t.get("kind") == "subtitle"))
    if not sub:
        return 0.0
    return len(sub & _words(heard)) / len(sub)


class TextNote(BaseModel):
    shot: int = Field(description="Shot number where the problem is visible/audible.")
    subtype: Literal["missing_voice", "missing_subtitle", "subtitle_mismatch", "subtitle_typo", "garbled_text"]
    description: str
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


class TextReview(BaseModel):
    uses_subtitles: bool
    notes: list[TextNote]


SYSTEM = STRATEGIST + """

Your task now is ON-SCREEN TEXT vs AUDIO. You get, per shot, the text visible on screen (read from the frames) \
and the speech-recognition transcript with timings. Find: subtitles shown with no corresponding speech (missing \
voice line), speech with no subtitle when the episode otherwise subtitles its dialogue, subtitles that say \
something materially different from what is said, spelling mistakes in subtitles, and in-world text (signs, \
letters, phone screens) that is garbled. Speech recognition makes mistakes on names and invented words: when the \
subtitle is a plausible word and the transcript is a near-homophone, trust the subtitle and do not report it."""


def run(ctx: ReviewContext) -> list[Candidate]:
    rows = []
    for s in ctx.shots:
        l = ctx.shot_log.get(s.index)
        if not l:
            continue
        txt = "; ".join(f"[{o['kind']}{'' if o['legible'] else ', illegible'}{', garbled' if o['garbled'] else ''}] "
                        f"\"{o['text']}\"" for o in l.get("onscreen_text", []))
        rows.append(f"#{s.index + 1} {s.start:.2f}-{s.end:.2f}s: {txt or '(no text)'}")
    if not rows:
        return []
    content = [llm.text_block("On-screen text per shot:\n" + "\n".join(rows) +
                              "\n\nTranscript:\n" + (ctx.audio.transcript_text() or "(no speech detected)"))]
    out = llm.call_structured(stage="text_xcheck", model=config.MODEL_JUDGE, system=SYSTEM, content=content,
                              schema=TextReview, ledger=ctx.ledger, effort="medium", max_tokens=8000)
    if out is None:
        return []
    cands = []
    for n in out.notes:
        i = n.shot - 1
        if not 0 <= i < len(ctx.shots):
            continue
        s = ctx.shots[i]
        if n.subtype == "missing_subtitle":
            continue  # house style varies and 3 sampled frames per shot can miss a short subtitle
        if n.subtype == "subtitle_mismatch":
            n.confidence *= 0.8  # speech recognition errors look like mismatches
        if n.subtype == "missing_voice":
            # Re-listen to the shot (and its neighbours) without voice-activity gating.
            lo = ctx.shots[max(0, i - 1)].start
            hi = ctx.shots[min(len(ctx.shots) - 1, i + 1)].end
            heard = audio_mod.heard_text(ctx.audio, lo, hi)
            if _overlap(heard, ctx.shot_log.get(i, {}).get("onscreen_text", [])) >= 0.34:
                continue
        cat = "audio" if n.subtype == "missing_voice" else "visual"
        cands.append(Candidate(source="text_xcheck", category=cat, subtype=n.subtype, t=ctx.safe_t(s.start + 0.2, s),
                               description=n.description, severity=n.severity, confidence=n.confidence,
                               shots=[i], evidence=[Evidence(ctx.safe_t(s.mid, s))],
                               needs_visual_check=n.subtype in ("garbled_text", "subtitle_typo")))
    return cands
