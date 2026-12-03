"""Second look and consolidation.

1. Group candidates that point at the same problem (same shot, same category, close in time).
2. Verify every visual group with fresh eyes on higher-resolution evidence: the strongest
   model sees the full frame, the zoomed region and the neighbouring frames (so a smear that
   lasts one frame of motion blur is not confused with a deformed hand), or, for cross-shot
   problems, both shots as separate images. It can confirm, reject or rewrite.
3. One editorial pass over the confirmed notes removes duplicates across inspectors and
   keeps the list to what a strategist would actually send.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from .. import config
from . import llm
from .frames import crop, draw_boxes, resize_long, upper_body_box
from .prompts import STRATEGIST
from .schema import CATEGORY_LABEL, Candidate, Evidence, ReviewContext

FAMILY = {"character": "char", "continuity": "cont", "visual": "vis", "audio": "aud", "story": "story"}


class Verdict(BaseModel):
    verdict: Literal["confirmed", "rejected"]
    reason: str = Field(description="What you see that confirms or rejects it, briefly.")
    description: str = Field(description="Final one-sentence note in the strategist's voice (rewrite if needed).")
    severity: Literal["critical", "minor"]
    best_image: str = Field(description="Label of the image where the problem is clearest.")


VERIFY_SYSTEM = STRATEGIST + """

Your task now is QUALITY CONTROL of a first-pass reviewer's notes. The first pass over-reports. For each note you \
get the claim and the evidence images at higher resolution. Confirm it only if you can see the problem yourself \
in the evidence and a strategist would send it to an editor. Reject it if the evidence does not show it, if it is \
motion blur, occlusion, lighting, an angle change, an intended effect, or too trivial to act on. When you confirm, \
make the description specific and accurate to what you see, and set severity by the rubric.

Checks by note type:
- Character notes: decide identity from costume, hair, build, role and scene, not from the face alone. If those \
say it is the same character but the face (or hair, outfit, age) is different, that IS the consistency error: \
confirm it. Reject only when costume and role show two genuinely different people (two different soldiers or \
extras), or when the difference is just angle, lighting, expression or occlusion.
- Continuity notes: confirm both images are from the same scene and show the same object/area. A reverse angle or tighter framing that simply hides something is not a disappearance.
- Visual defect notes: the defect must be visible in the zoom and not be motion blur or depth-of-field blur; the neighbouring frames help you tell a one-frame smear from a malformed hand.
- Text notes: compare the claimed text with what is legible in the frames.
- "Lips not moving" notes: microdramas use voice-over and inner monologue constantly. Reject unless the visible \
character is clearly the one speaking aloud (answering someone in an exchange, shouting); if the line could be \
narration or a thought, reject it."""


class EditorialDecision(BaseModel):
    keep: list[str] = Field(description="Ids of notes to keep, in timecode order.")
    merges: list[list[str]] = Field(description="Groups of ids that describe the same problem; the first id survives.")
    severity_changes: dict[str, Literal["critical", "minor"]] = Field(default_factory=dict)


EDIT_SYSTEM = STRATEGIST + """

Your task now is the final edit of a review before it goes to the editor. You get every selected note. Merge \
notes that describe the same underlying problem at the same moment (even if filed under different categories), \
and grade severity across the whole review the way a strategist would: critical only for problems that break \
comprehension (the viewer cannot follow who/where/what), make a character unrecognisable or out of character, \
lose dialogue, or would make a viewer swipe away; roughly a third of the notes or fewer. Everything else (craft \
improvements, trims, framing, polish) is minor. Put every note whose severity you change in severity_changes. \
List every note id in keep. Keep every \
distinct, actionable problem; do not drop real issues just to shorten the list. Strategists on these episodes \
write a note on most shots that have a problem (often 15-35 per episode), so notes about different shots are \
not duplicates even when they share a theme. Be skeptical of notes that rest \
on a single inference you cannot see (e.g. "lips don't move" when the line could be voice-over, "subtitle \
missing" for a short interjection); drop them unless they are clearly a problem."""


def _group(cands: list[Candidate]) -> list[list[Candidate]]:
    groups: list[list[Candidate]] = []
    for c in sorted(cands, key=lambda c: c.t):
        for g in groups:
            h = g[0]
            if h.needs_visual_check != c.needs_visual_check or (h.source == "lipsync") != (c.source == "lipsync"):
                continue
            same_family = FAMILY[h.category] == FAMILY[c.category]
            same_shot = bool(set(h.shots) & set(c.shots)) or abs(h.t - c.t) < 0.6
            if same_family and same_shot and abs(h.t - c.t) < 2.5 and (
                    h.subtype == c.subtype or h.category in ("character", "continuity", "story", "audio")
                    or _similar(h.subtype, c.subtype)):
                g.append(c)
                break
        else:
            groups.append([c])
    return groups


def _similar(a: str, b: str) -> bool:
    keys = ("finger", "hand", "face", "eye", "teeth", "text", "morph", "glitch", "lip", "voice")
    return any(k in a and k in b for k in keys)


def _evidence_images(ctx: ReviewContext, g: list[Candidate]) -> list[dict]:
    c = max(g, key=lambda x: x.confidence)
    out: list[dict] = []
    seen = set()
    if c.category in ("character", "continuity"):
        for ev in c.evidence[:3]:
            f = ctx.frames.get(ev.t)
            if f is None:
                continue
            lab = ev.label or f"{ev.t:.1f}s"
            if ev.box is not None:
                out += llm.labelled(f"{lab} face ({ev.t:.1f}s)", crop(f, ev.box, pad=0.35, out=448), 448)
                out += llm.labelled(f"{lab} head and torso", crop(f, upper_body_box(ev.box), pad=0, square=False,
                                                                  out=640), 640)
            out += llm.labelled(f"{lab} full frame", resize_long(f, 900), 900)
        return out
    for ev in c.evidence:
        key = (round(ev.t, 1), ev.box)
        if key in seen:
            continue
        seen.add(key)
        if ev.kind == "exact":
            f = ctx.frames.exact(ev.t)
            if f is not None:
                out += llm.labelled(f"exact frame at {ev.t:.3f}s ({ev.label})", resize_long(f, 900), 900)
            continue
        f = ctx.frames.get(ev.t)
        if f is None:
            continue
        if ev.box is not None:
            out += llm.labelled(f"zoom at {ev.t:.1f}s", crop(f, ev.box, pad=0.5, out=640), 640)
            for dt in (-0.4, 0.4):
                t2 = ev.t + dt
                if ctx.shot_at(t2).index == ctx.shot_at(ev.t).index and (f2 := ctx.frames.get(t2)) is not None:
                    out += llm.labelled(f"same region at {t2:.1f}s", crop(f2, ev.box, pad=0.6, out=480), 480)
            out += llm.labelled(f"full frame at {ev.t:.1f}s (region boxed)",
                                resize_long(draw_boxes(f, [("", ev.box)]), 1024), 1024)
        else:
            out += llm.labelled(f"frame at {ev.t:.1f}s", resize_long(f, 1200), 1200)
            for dt in (-0.4, 0.4):
                t2 = ev.t + dt
                if ctx.shot_at(t2).index == ctx.shot_at(ev.t).index and (f2 := ctx.frames.get(t2)) is not None:
                    out += llm.labelled(f"frame at {t2:.1f}s", resize_long(f2, 900), 900)
        if len(out) >= 10:  # 5 images
            break
    return out


def verify(ctx: ReviewContext, cands: list[Candidate]) -> list[Candidate]:
    groups = _group(cands)
    direct: list[Candidate] = []
    to_check: list[list[Candidate]] = []
    for g in groups:
        best = max(g, key=lambda x: x.confidence)
        if all(not c.needs_visual_check for c in g):
            best.confidence = max(c.confidence for c in g)
            if best.confidence >= 0.5:
                direct.append(best)
        elif max(c.confidence for c in g) >= 0.4:
            to_check.append(g)

    def one(g: list[Candidate]):
        best = max(g, key=lambda x: x.confidence)
        claims = "\n".join(f"- [{CATEGORY_LABEL[c.category]} / {c.subtype}] at {c.t:.1f}s: {c.description}"
                           for c in g)
        content = [llm.text_block(f"First-pass note(s):\n{claims}\n\nEvidence:")] + _evidence_images(ctx, g)
        # Cross-shot judgements (who is who, same scene or not) go to the strongest model;
        # single-frame artifact checks on zoomed evidence are reliable on the mid tier.
        model = config.MODEL_SCAN if best.category == "visual" and best.subtype not in (
            "garbled_text", "subtitle_typo", "text_garbled") else config.MODEL_JUDGE
        v = llm.call_structured(stage="verify", model=model, system=VERIFY_SYSTEM, content=content,
                                schema=Verdict, ledger=ctx.ledger, effort="medium", max_tokens=6000)
        return best, g, v

    confirmed = list(direct)
    done = 0
    for best, g, v in llm.pmap(one, to_check):
        done += 1
        if v is None or v.verdict != "confirmed":
            continue
        best.description = v.description
        best.severity = v.severity
        best.data["verified_reason"] = v.reason
        best.data["merged_sources"] = sorted({c.source for c in g})
        best.confidence = min(1.0, max(c.confidence for c in g) + 0.1 * (len(g) - 1))
        _pin_time(ctx, best, v.best_image)
        confirmed.append(best)
    ctx.progress("verify", f"Second look: {len(confirmed)} of {len(groups)} candidate problems confirmed")
    return confirmed


STORY_SOURCES = {"story", "delivery", "lipsync"}


def select(ctx: ReviewContext, notes: list[Candidate]) -> list[Candidate]:
    """Keep what a strategist would act on, one note per shot.

    Measured on the studio's example notes (eval/selection_analysis.py, dev and held-out cuts):
    strategists write about one note per shot, so the director keeps its single strongest note
    per shot; the story and delivery notes all stay; technical findings are real but rarely what
    strategists write about, so only the strongest few stay. Rules that cut deeper (severity or
    confidence thresholds) looked good on the cuts they were tuned on and lost half the matches
    on held-out cuts, so they are not used.
    """
    rank = lambda n: (n.severity != "critical", -n.confidence)  # noqa: E731
    director = [n for n in notes if n.source == "director"]
    story = [n for n in notes if n.source in STORY_SOURCES]
    tech = [n for n in notes if n.source != "director" and n.source not in STORY_SOURCES]

    best_per_shot: dict[int, Candidate] = {}
    for n in sorted(director, key=rank):
        best_per_shot.setdefault(n.shots[0] if n.shots else -1, n)
    strong_tech = sorted([n for n in tech if n.severity == "critical" and n.confidence >= 0.7], key=rank)
    kept = list(best_per_shot.values()) + story + strong_tech[:config.TECH_NOTES_MAX]
    ctx.progress("edit", f"Selected {len(kept)} of {len(notes)} confirmed notes")
    return kept


def _pin_time(ctx: ReviewContext, c: Candidate, label: str) -> None:
    """Move a visual note's timecode to the frame the verifier said shows it best."""
    if c.category != "visual":
        return
    import re
    m = re.search(r"(\d+(?:\.\d+)?)s", label or "")
    if m:
        t = float(m.group(1))
        if any(abs(t - e.t) < 0.5 for e in c.evidence):
            c.t = ctx.safe_t(t)


def edit(ctx: ReviewContext, notes: list[Candidate]) -> list[Candidate]:
    notes = [n for n in notes if n.confidence >= 0.45 or n.severity == "critical"]
    if len(notes) <= 1:
        return notes
    for i, n in enumerate(sorted(notes, key=lambda n: n.t)):
        n.id = f"n{i + 1}"
    rows = "\n".join(f"{n.id} | {n.t:.1f}s | {CATEGORY_LABEL[n.category]} | {n.severity} | {n.description}"
                     for n in sorted(notes, key=lambda n: n.t))
    out = llm.call_structured(stage="edit", model=config.MODEL_JUDGE, system=EDIT_SYSTEM,
                              content=[llm.text_block("Verified notes:\n" + rows)], schema=EditorialDecision,
                              ledger=ctx.ledger, effort="medium", max_tokens=8000)
    if out is None:
        return notes
    by_id = {n.id: n for n in notes}
    dropped = set()
    for grp in out.merges:
        grp = [i for i in grp if i in by_id]
        for other in grp[1:]:
            dropped.add(other)
            by_id[grp[0]].evidence += by_id[other].evidence[:1]
    # Selection already happened; the editor only merges duplicates, so nothing else is dropped.
    keep = [n for n in notes if n.id not in dropped]
    for i, sev in out.severity_changes.items():
        if i in by_id:
            by_id[i].severity = sev
    ctx.progress("edit", f"Final edit: {len(keep)} notes")
    return sorted(keep, key=lambda n: n.t)
