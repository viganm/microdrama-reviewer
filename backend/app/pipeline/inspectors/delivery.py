"""Voice and delivery notes from measured prosody.

The model cannot hear, so each line arrives with numbers a sound editor would read off:
pitch range and movement (monotone, flat, "robotic"), speaking rate (rushed), pauses
("no pauses, nothing"), level against the rest of the episode (VO too quiet), and speech
over the music/ambience bed ("not clearly heard"). Plus what is happening on screen, so the
judge can tell whether the delivery fits the moment ("too positive, should be concerned").
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ... import config
from .. import llm, prosody
from ..prompts import STRATEGIST
from ..schema import Candidate, Evidence, ReviewContext


class DeliveryNote(BaseModel):
    line: int = Field(description="Index of the line this note is about.")
    kind: Literal["robotic_flat", "rushed", "no_pauses", "wrong_emotion", "too_quiet", "masked_by_music",
                  "volume_jump", "intonation"]
    description: str
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


class DeliveryReview(BaseModel):
    notes: list[DeliveryNote]


SYSTEM = STRATEGIST + """

Your task now is VOICE AND DELIVERY. These episodes use AI-generated voices, and strategists catch delivery that \
sounds synthetic or wrong for the moment: a machine-read line with no breaths or pauses, a flat robotic voice, a \
line rushed so fast it is hard to follow, a voice-over too quiet to hear in full, a key word lost under the music, \
a cheerful tone over a worried moment, the wrong intonation, not enough anger where the scene needs it.

You cannot hear the audio, so every line comes with measurements:
- pitch_range_st / pitch_sd_st: how much the pitch moves (semitones). Natural dramatic speech usually spans \
6-14 st with sd above 2.5; under about 3 st range or 1.2 sd sounds flat and synthetic, especially on emotional lines.
- syll_per_s: speaking rate. 3-5 is normal; above about 6 is rushed and hard to follow.
- pauses: internal pauses over 0.25 s. Long lines with none sound machine-read.
- level_vs_median_db: loudness against the episode's other lines (-4 dB or lower on an important line or VO is \
too quiet).
- speech_over_bed_db: speech above the music/ambience. Under about 6 dB the words get lost.
Combine the numbers with what the line says and what is happening on screen. Only note lines where the \
measurements give a real reason, and say what the delivery should be instead. Short interjections and single \
words have unreliable pitch numbers; judge them on level and clarity only."""


def run(ctx: ReviewContext) -> list[Candidate]:
    if not ctx.audio.present or not ctx.audio.lines:
        return []
    feats = prosody.lines(ctx.audio)
    if not feats:
        return []
    rows = []
    for f in feats:
        shot = ctx.shot_at(f["start"])
        log = ctx.shot_log.get(shot.index, {})
        rows.append(f"[{f['line']}] {f['start']:.1f}-{f['end']:.1f}s \"{f['text']}\" | on screen: "
                    f"{log.get('summary', '?')} | pitch_range_st={f['pitch_range_st']} pitch_sd_st={f['pitch_sd_st']} "
                    f"f0={f['f0_hz']}Hz syll_per_s={f['syll_per_s']} pauses={f['pauses']} "
                    f"level_vs_median_db={f['level_vs_median_db']} speech_over_bed_db={f['speech_over_bed_db']}")
    story = (ctx.characters.get("story") or {}).get("logline", "")
    head = (f"Episode: {story}\n\n" if story else "")
    if ctx.series is not None:
        head = ctx.series.brief() + "\n(Use each character's VOICE description from the bible to judge delivery.)\n\n" + head
    content = [llm.text_block(head + "Lines with measurements:\n" + "\n".join(rows))]
    out = llm.call_structured(stage="delivery", model=config.MODEL_JUDGE, system=SYSTEM, content=content,
                              schema=DeliveryReview, ledger=ctx.ledger, effort="medium", max_tokens=8000)
    if out is None:
        return []
    cands = []
    for n in out.notes:
        if not 0 <= n.line < len(feats):
            continue
        f = feats[n.line]
        t = f["start"]
        cands.append(Candidate(source="delivery", category="audio", subtype=n.kind, t=t, end=f["end"],
                               description=n.description, severity=n.severity, confidence=n.confidence,
                               shots=[ctx.shot_at(t).index], evidence=[Evidence(ctx.safe_t(t + 0.2))],
                               needs_visual_check=False, data={"prosody": f}))
    ctx.progress("delivery", f"Measured delivery of {len(feats)} lines")
    return cands
