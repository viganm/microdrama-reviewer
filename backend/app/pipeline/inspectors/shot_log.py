"""Script-supervisor log: one structured description per shot.

This is the backbone for the cross-shot checks. VLMs are unreliable at spotting the
difference between two pictures, but reliable at describing one picture; so every shot is
described on its own (wardrobe, hair, props, light, time of day, on-screen text), and the
continuity/character inspectors compare the descriptions afterwards.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from ... import config
from .. import llm
from ..frames import draw_boxes, resize_long
from ..prompts import STRATEGIST
from ..schema import Candidate, Evidence, ReviewContext


class CharacterInShot(BaseModel):
    label: str = Field(description="The yellow box label (a name, or C2 etc.) if this person has one, else 'none'.")
    who: str = Field(description="Short identifying description, e.g. 'little girl in red hood'.")
    hair: str
    outfit: str
    accessories: str = Field(description="Jewellery, horns, scars, glasses, hats... or 'none'.")
    apparent_age: str
    holding: str = Field(description="What is in their hands, or 'nothing'/'not visible'.")
    action: str


class OnScreenText(BaseModel):
    text: str = Field(description="The text exactly as it appears, including misspellings or gibberish.")
    kind: Literal["subtitle", "in_world", "title_card", "branding"]
    legible: bool
    garbled: bool = Field(description="True if letters are malformed/nonsense as AI image generators produce.")
    frame: Literal["A", "B", "C"]


class ShotDefect(BaseModel):
    frame: Literal["A", "B", "C", "A-C"]
    subtype: str = Field(description="e.g. hand_distortion, face_distortion, morphing, object_glitch, duplicate_limb.")
    description: str
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


class ShotLog(BaseModel):
    summary: str = Field(description="What happens in this shot, one sentence.")
    shot_type: Literal["extreme_close_up", "close_up", "medium", "wide", "insert", "establishing",
                       "transition", "title_card", "other"]
    location: str = Field(description="Short canonical location label reused across shots of the same place.")
    interior: bool
    time_of_day: Literal["day", "night", "dusk_dawn", "unclear"]
    lighting: str = Field(description="Key light direction/quality/colour, e.g. 'warm low sun from left'.")
    weather: str
    characters: list[CharacterInShot]
    props: list[str] = Field(description="Notable objects and their state/position, e.g. 'golden scale amulet in girl's hands'.")
    onscreen_text: list[OnScreenText]
    within_shot_changes: list[ShotDefect] = Field(
        description="Things that change impossibly between frames A, B and C of this single continuous shot "
                    "(object appears/vanishes, outfit or face morphs, limbs merge).")
    visible_defects: list[ShotDefect] = Field(
        description="Clearly visible AI artefacts in any frame: distorted hands/faces, glitches, melted objects.")


SYSTEM = STRATEGIST + """

Your task now is the continuity log, like a script supervisor. You get three frames (A = start, B = middle, \
C = end) of ONE continuous shot, plus the dialogue heard during it. People recognised by face recognition carry \
a yellow box label (C0, C1...) in frame B; reuse those labels. Describe what is actually visible, concretely \
(colours, garment types, hair length/colour/style, which hand holds what). Use the same short location label for \
the same place. Record every piece of on-screen text verbatim. Report defects only when you can clearly see them."""


def _times(shot) -> tuple[float, float, float]:
    d = shot.duration
    m = min(0.2, d / 4)
    return shot.start + m, shot.start + d / 2, shot.end - m


def run(ctx: ReviewContext) -> list[Candidate]:
    cands: list[Candidate] = []

    def one(shot):
        if shot.duration < 0.3:
            return shot, None
        ta, tb, tc_ = _times(shot)
        imgs = []
        for name, t in (("A", ta), ("B", tb), ("C", tc_)):
            f = ctx.frames.get(t)
            if f is None:
                continue
            if name == "B":
                boxes = []
                for tr in ctx.faces.tracks_in(t - 0.15, t + 0.15):
                    ob = min(tr.obs, key=lambda o: abs(o.t - t))
                    if abs(ob.t - t) < 0.25:
                        boxes.append((ctx.who(tr.cluster), ob.box))
                f = draw_boxes(f, boxes)
            imgs += llm.labelled(f"Frame {name} at {t:.2f}s", resize_long(f, 1024), 1024)
        lines = [ln for ln in ctx.audio.lines if ln.end > shot.start and ln.start < shot.end]
        dialogue = " / ".join(ln.text.strip() for ln in lines) or "(no dialogue)"
        content = [llm.text_block(
            f"Shot {shot.index + 1} of {len(ctx.shots)}, {shot.start:.2f}s to {shot.end:.2f}s "
            f"({shot.duration:.1f}s). Dialogue heard: {dialogue}")] + imgs
        out = llm.call_structured(stage="shot_log", model=config.MODEL_FAST, system=SYSTEM, content=content,
                                  schema=ShotLog, ledger=ctx.ledger, effort="low", max_tokens=8000)
        return shot, out

    done = 0
    for shot, log in llm.pmap(one, ctx.shots):
        done += 1
        if log is None:
            continue
        ctx.shot_log[shot.index] = log.model_dump()
        ta, tb, tc_ = _times(shot)
        tmap = {"A": ta, "B": tb, "C": tc_, "A-C": tb}
        for d in log.within_shot_changes + log.visible_defects:
            cands.append(Candidate(
                source="shot_log", category="visual", subtype=d.subtype, t=ctx.safe_t(tmap[d.frame], shot),
                description=d.description, severity=d.severity, confidence=d.confidence * 0.9,
                shots=[shot.index], evidence=[Evidence(ta), Evidence(tb), Evidence(tc_)],
                data={"frames": d.frame}))
        for txt in log.onscreen_text:
            if txt.kind == "in_world" and (txt.garbled or not txt.legible):
                cands.append(Candidate(
                    source="shot_log", category="visual", subtype="garbled_text",
                    t=ctx.safe_t(tmap[txt.frame], shot),
                    description=f"On-screen text reads \"{txt.text}\" and is garbled/illegible.",
                    severity="minor", confidence=0.6, shots=[shot.index], evidence=[Evidence(tmap[txt.frame])],
                    data={"text": txt.text}))
    ctx.progress("shot_log", f"Logged {len(ctx.shot_log)} shots")
    return cands
