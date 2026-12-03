"""The director's pass: shot-by-shot visual storytelling review, the way strategists watch a cut.

Most strategist notes are not defects but storytelling: "not clear what is happening",
"this frame does nothing", "too long, gets boring", "two wide shots in a row", "nothing is in
the centre of the frame", "transition too abrupt", "when he says X we should see X", "his
emotion is too casual", "looks very AI generated". Those judgements need sequence context, so
the cut is walked in overlapping windows of consecutive shots (frames + duration + the lines
spoken over them), with the whole episode's shot log and transcript as a cached prefix so
every window knows the story so far.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ... import config
from .. import llm
from ..frames import resize_long
from ..prompts import STRATEGIST
from ..schema import Candidate, Evidence, ReviewContext

WINDOW = 6


class ShotNote(BaseModel):
    shot: int = Field(description="Shot number (as labelled) the note is about.")
    kind: Literal["clarity", "unnecessary_shot", "too_long", "too_short", "framing", "transition",
                  "shows_not_tells", "performance", "emotional_continuity", "logic", "ai_look",
                  "on_screen_text", "pov_unclear", "location_unclear"]
    description: str = Field(description="One or two sentences in the strategist's voice: what is wrong and the "
                                         "concrete fix (cut it, trim it, add a close-up of X, show Y when Z is said).")
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


class WindowReview(BaseModel):
    notes: list[ShotNote]


SYSTEM = STRATEGIST + """

Your task now is the DIRECTOR'S PASS: watch the cut shot by shot, like a strategist scrubbing the edit, and note \
every shot that does not do its job. Short-form vertical drama rules you enforce:
- Every frame must do a job and lead into the next one; a frame that communicates nothing should be cut.
- No lingering: a shot that holds after its information has landed is too long; a reaction or beat cut before \
it can land is too short. Static shots of a few seconds with nothing happening drag.
- The viewer must always know who, where and what: establish location and who is speaking; make clear whose \
camera/POV we are watching when there are cameras or monitors in the story; make clear what an object is (a box, \
a letter, a device) when the dialogue refers to it.
- Show what the line says: when a character mentions something (the clerk, the door, the salt lines, what she \
is typing), the picture should show it, ideally as a close-up.
- Framing: close-ups carry emotion and must be used; avoid strings of wide shots, shots from behind, and frames \
with nothing in the centre or no clear subject; important details (a screen, an envelope, writing) must be \
readable.
- Transitions: scene changes must be clear; angle jumps (front to back), choppy cuts between very short frames, \
or a sequence whose order does not make sense are notes.
- Performance: the face and body must play the moment; emotion too casual, too calm, too positive or absent is \
a note, and so is a mood that does not carry over from the previous frame (emotional continuity).
- Logic: actions must match the dialogue and the scene (they say they are dancing but are not; he answers a \
question nobody asked).
- AI look: shots that look obviously AI-generated, plastic or uncanny, or effects (ghosts, magic) that look fake.
- On-screen text (names, titles) must be legible and well laid out.

You get the whole episode's shot log and transcript first (for context), then a window of consecutive shots, \
each labelled with its number, time, duration, frames and the dialogue heard over it. Write notes ONLY for the \
shots in the window marked as yours to review.

Calibrate to how these strategists actually write. Real notes from them, for the level and kind of problem that \
earns a note:
- "two wide shots in a row. not very interesting to watch. try to use wide shots to the minimum"
- "we add his name but do not actually introduce him properly. we didn't see his face"
- "camera angle jumps from front to back too fast. front frame is way too short"
- "what angle is this? is this someone's camera? who is shooting then? not clear"
- "when he says this phrase, looking at the camera being installed does not communicate what he is saying; \
better visuals would be him observing the room"
- "nothing is in the centre of this frame"
- "many 'back' frames. they do not add to the story"
- "moving from reaction too fast"
- "suddenly she goes through the door although we didn't see any door in the frame"
- "wide then zoom frame should be here to communicate what's happening; now she grips her throat but it's not clear why"
- "this frame is too long, gets boring to watch"
- "we do not see properly what she is typing, need a better close up"
- "location is not clear. character stands too far away for us to understand who this is. start with close ups"
- "continuity missing, he was just with a wet face, and now not anymore"
- "her face a bit too casual here"
- "make her take the envelope and show it to him while she says the line about the second letter"
- "he should walk to him first. she does not know who this guy is"
- "looks very much AI generated"
- "ghost too sharp, does not look realistic" / "need a smoother ghost entrance into the frame"
- "the elongated sentence on screen does not look good. the name should be larger than the role below"
These are the bar: a viewer-facing problem in this shot that the editor can fix. Do not note what a strategist \
would let pass (a fine shot that could be marginally better, generic "could be more cinematic" remarks). Usually \
between one and three of the shots in a window earn a note; a rough sequence can earn more, a clean one none."""


def _context(ctx: ReviewContext) -> str:
    rows = []
    for s in ctx.shots:
        l = ctx.shot_log.get(s.index, {})
        rows.append(f"#{s.index + 1} {s.start:.1f}-{s.end:.1f}s ({s.duration:.1f}s) "
                    f"[{l.get('shot_type', '?')}, {l.get('location', '?')}] {l.get('summary', '')}")
    story = ctx.characters.get("story") or {}
    head = f"Episode length {ctx.info.duration:.0f}s, {len(ctx.shots)} shots."
    if ctx.series is not None:
        head = (ctx.series.brief() + "\n\nFaces recognised in this episode: " +
                ", ".join(f"{n}" for n in sorted(set(ctx.series.names.values()))) +
                ". Hold every performance to how the bible says the character must (and must never) be played, "
                "and the episode to the series rules above.\n\n" + head)
    if story.get("logline"):
        head += f" Story so far: {story['logline']}"
    return (head + "\n\nSHOT LOG\n" + "\n".join(rows) + "\n\nTRANSCRIPT\n" +
            (ctx.audio.transcript_text() or "(no dialogue)"))


def _frames_for(ctx: ReviewContext, s) -> list[float]:
    d = s.duration
    if d < 1.2:
        return [s.start + d / 2]
    if d < 4.0:
        return [s.start + min(0.25, d / 4), s.end - min(0.25, d / 4)]
    return [s.start + 0.3, s.mid, s.end - 0.3]


def run(ctx: ReviewContext) -> list[Candidate]:
    shots = ctx.shots
    if not shots:
        return []
    context_block = {"type": "text", "text": _context(ctx), "cache_control": {"type": "ephemeral"}}
    windows = []
    i = 0
    while i < len(shots):
        own = list(range(i, min(len(shots), i + WINDOW)))
        lead = [i - 1] if i > 0 else []
        windows.append((lead, own))
        i += WINDOW

    def one(win):
        lead, own = win
        content: list[dict] = [context_block]
        content.append(llm.text_block(
            f"WINDOW: review shots {own[0] + 1}-{own[-1] + 1}" + (f" (shot {lead[0] + 1} is shown for context only)"
                                                                 if lead else "")))
        for k in lead + own:
            s = shots[k]
            lines = [ln for ln in ctx.audio.lines if ln.end > s.start and ln.start < s.end]
            said = " / ".join(f"\"{ln.text.strip()}\"" for ln in lines) or "(no dialogue)"
            content.append(llm.text_block(
                f"Shot {k + 1} | {s.start:.1f}-{s.end:.1f}s | {s.duration:.1f}s | dialogue: {said}"
                + (" | context only" if k in lead else "")))
            times = [_frames_for(ctx, s)[-1]] if k in lead else _frames_for(ctx, s)
            for t in times:
                f = ctx.frames.get(t)
                if f is not None:
                    content.append(llm.image_block(resize_long(f, 640), 640))
        out = llm.call_structured(stage="director", model=config.MODEL_DIRECTOR, system=SYSTEM, content=content,
                                  schema=WindowReview, ledger=ctx.ledger, effort="medium", max_tokens=12000)
        return own, out

    cands: list[Candidate] = []
    seen: set[tuple[int, str]] = set()
    for own, out in llm.pmap(one, windows):
        if out is None:
            continue
        # A strategist stops on the worst shots, not on every shot: keep the strongest notes per window.
        ranked = sorted(out.notes, key=lambda n: (n.severity != "critical", -n.confidence))
        for n in ranked[:config.DIRECTOR_PER_WINDOW]:
            k = n.shot - 1
            if k not in own or (k, n.kind) in seen:
                continue
            seen.add((k, n.kind))
            s = shots[k]
            t = s.start + min(0.4, s.duration / 3)
            cat = {"performance": "story", "emotional_continuity": "continuity", "ai_look": "visual",
                   "on_screen_text": "visual", "logic": "story"}.get(n.kind, "story")
            cands.append(Candidate(
                source="director", category=cat, subtype=n.kind, t=t, end=s.end, description=n.description,
                severity=n.severity, confidence=n.confidence, shots=[k],
                evidence=[Evidence(ctx.safe_t(t, s)), Evidence(ctx.safe_t(s.mid, s))],
                needs_visual_check=False))
    ctx.progress("director", f"Director's pass over {len(shots)} shots")
    return cands
