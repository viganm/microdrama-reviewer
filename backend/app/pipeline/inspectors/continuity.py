"""Continuity across shots: props/set/blocking, and light/time-of-day, as two separate passes.

Input is the script-supervisor log (text) plus one still per shot, each as its own image.
The judge first reads the logs (where description beats visual diffing), then checks the
stills to confirm. Two narrow passes instead of one broad one: in our tests and in the
literature (Spotlight, arXiv 2511.18102) per-error-type questions find more.
"""
from __future__ import annotations

import json
from typing import Literal

from pydantic import BaseModel, Field

from ... import config
from .. import llm
from ..frames import resize_long
from ..prompts import STRATEGIST
from ..schema import Candidate, Evidence, ReviewContext


class ContFinding(BaseModel):
    from_shot: int = Field(description="Shot number where the established state is shown.")
    to_shot: int = Field(description="Shot number where it is broken.")
    subtype: str = Field(description="prop_jump, prop_vanishes, set_change, blocking_jump, wardrobe_jump, "
                                     "lighting_jump, time_of_day_jump, weather_jump, location_jump, screen_direction")
    description: str
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


class ContinuityReview(BaseModel):
    scenes: list[list[int]] = Field(description="Shot numbers grouped into scenes (same place and time).")
    findings: list[ContFinding]


FOCUS = {
    "all": "PROPS, SET DRESSING, WARDROBE, HAIR/MAKEUP STATE (wet, bloody, dirty), BLOCKING, LIGHTING, TIME OF DAY "
           "AND LOCATION: objects that appear, vanish, move or change; costume and grooming state that changes "
           "(wet face then dry, a wound that vanishes); positions and screen direction that jump; light, time of day "
           "or weather that flips between shots of the same scene.",
    "objects": "PROPS, SET DRESSING, WARDROBE AND BLOCKING: objects that appear, vanish, move, change hands, "
               "change colour/shape/state; furniture and set details that change; costume pieces that come and go; "
               "characters whose position/pose jumps (sitting then standing, near then far) without a cut-worthy reason; "
               "screen direction flips (a character on the left suddenly on the right of the same two-shot).",
    "light": "LIGHTING, TIME OF DAY, WEATHER AND LOCATION: key light direction or colour that flips between shots of "
             "the same scene, day turning to night or golden hour, snow/rain starting or stopping, background "
             "environment that does not match (indoor vs outdoor, different architecture) within one scene.",
}


def _system(focus: str) -> str:
    return STRATEGIST + f"""

Your task now is CONTINUITY between shots, focused on: {FOCUS[focus]}

You get the script supervisor's log of every shot and one still per shot. First group the shots into scenes \
(same place and continuous time). Then, within each scene, compare consecutive and related shots and report \
breaks. A change between different scenes is not a continuity error. Only report what you can see in the \
stills; use the log to know where to look. Reference shots by number."""


def _log_table(ctx: ReviewContext) -> str:
    rows = []
    for s in ctx.shots:
        l = ctx.shot_log.get(s.index)
        if not l:
            rows.append(f"#{s.index + 1} {s.start:.1f}-{s.end:.1f}s: (no log)")
            continue
        chars = "; ".join(f"{c['label']}:{c['who']} [hair {c['hair']}; outfit {c['outfit']}; "
                          f"acc {c['accessories']}; holding {c['holding']}; {c['action']}]"
                          for c in l.get("characters", []))
        rows.append(f"#{s.index + 1} {s.start:.1f}-{s.end:.1f}s {l['shot_type']} | {l['location']} | "
                    f"{l['time_of_day']} | light: {l['lighting']} | weather: {l['weather']} | "
                    f"{l['summary']} | people: {chars or 'none'} | props: {', '.join(l.get('props', [])) or 'none'}")
    return "\n".join(rows)


def run(ctx: ReviewContext) -> list[Candidate]:
    table = _log_table(ctx)
    stills: list[dict] = []
    for s in ctx.shots:
        if s.duration < 0.3:
            continue
        f = ctx.frames.get(ctx.safe_t(s.mid, s))
        if f is not None:
            stills += llm.labelled(f"Shot {s.index + 1} ({s.start:.1f}s)", resize_long(f, 640), 640)

    def one(focus: str):
        content = [llm.text_block("Script supervisor log:\n" + table + "\n\nStills, one per shot:")] + stills
        return focus, llm.call_structured(stage=f"continuity_{focus}", model=config.MODEL_JUDGE,
                                          system=_system(focus), content=content, schema=ContinuityReview,
                                          ledger=ctx.ledger, effort="high", max_tokens=24000)

    cands: list[Candidate] = []
    n = len(ctx.shots)
    for focus, out in llm.pmap(one, ["all"]):
        if out is None:
            continue
        if focus == "objects":
            ctx.characters.setdefault("scenes", out.scenes)
        for f in out.findings:
            a, b = f.from_shot - 1, f.to_shot - 1
            if not (0 <= a < n and 0 <= b < n) or a == b:
                continue
            sa, sb = ctx.shots[a], ctx.shots[b]
            cands.append(Candidate(
                source=f"continuity_{focus}", category="continuity", subtype=f.subtype,
                t=ctx.safe_t(sb.start + 0.15, sb), description=f.description, severity=f.severity,
                confidence=f.confidence, shots=[a, b],
                evidence=[Evidence(ctx.safe_t(sa.end - 0.2, sa), label=f"shot {a + 1}"),
                          Evidence(ctx.safe_t(sb.start + 0.2, sb), label=f"shot {b + 1}")]))
    ctx.progress("continuity", f"Checked continuity across {n} shots")
    return cands


def dump_log(ctx: ReviewContext) -> str:
    return json.dumps(ctx.shot_log, indent=1)
