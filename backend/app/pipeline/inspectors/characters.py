"""Character consistency: per-character galleries built from face-recognition clusters.

Face embeddings group every appearance of a person across the episode. For each
character we lay out one face crop and one head-and-torso crop per shot, side by side,
with the scene each shot belongs to. The judge then answers a narrow question per
character: which appearances do not match the rest (face, hair, outfit, age, marks)?
Appearances that the recogniser could not place (identity drift so strong the face no
longer matches) are shown too, because "the recogniser thinks this is someone else
while the story says it is her" is the strongest drift signal there is.
"""
from __future__ import annotations

from typing import Literal

import cv2
import numpy as np
from pydantic import BaseModel, Field

from ... import config
from .. import llm
from ..frames import crop, resize_long, upper_body_box
from ..prompts import STRATEGIST
from ..schema import Candidate, Evidence, ReviewContext

MAX_PER_CHAR = 12
MAX_CHARS = 8
MAX_LOOSE = 10


class CharacterDef(BaseModel):
    name: str = Field(description="Short role name, e.g. 'Girl in red hood', 'Dragon king'.")
    groups: list[str] = Field(description="Group ids (C# and/or U#) that are this same character.")
    reference_look: str = Field(description="The character's established look: face, hair, outfit, marks.")


class CharFinding(BaseModel):
    ref: str = Field(description="Appearance id that deviates, exactly as labelled (e.g. C0-s15).")
    reference: str = Field(description="Appearance id that shows the established look for comparison.")
    character: str
    subtype: Literal["face_change", "hair_change", "outfit_change", "age_change", "accessory_change",
                     "makeup_change", "body_change", "wrong_person"]
    description: str
    severity: Literal["critical", "minor"]
    confidence: float = Field(ge=0, le=1)


class CharacterReview(BaseModel):
    characters: list[CharacterDef]
    findings: list[CharFinding]


SYSTEM = STRATEGIST + """

Your task now is CHARACTER CONSISTENCY only. Face recognition has grouped appearances of people across the \
episode (groups C0, C1...; U# are faces it could not place). For each appearance you get a face crop and a \
head-and-torso crop from the same moment, labelled with an appearance id like C0-s15 (group C0, shot 15), plus \
the scene it belongs to.

1. Decide which groups are the same character. The recogniser can split one character into several groups when \
the face drifts, and it can merge different people who look alike. Decide identity from costume, hair, build, \
role and scene: if those say it is the same character but the face is different, that is a face change to report \
(the recogniser putting it in another group is evidence of it), not a different person. Only treat appearances \
as different people when costume and role clearly differ (several soldiers, a crowd of courtiers).
2. For each character, establish the look shown in most appearances, then go through EVERY appearance and \
compare it attribute by attribute: face shape and features, eye colour, hair colour/length/style/parting, \
outfit garments and colours, accessories and distinctive marks (jewellery, horns, scars), apparent age, makeup.
3. Report each appearance that departs from the established look in a way the story does not explain. \
If a character legitimately changes (new scene after a time skip, takes off a hood), do not report it.

Ignore differences caused only by angle, expression, lighting, motion blur or crop size. Be specific about what \
changed ("her hair goes from loose waves to a tight braid"). One finding per deviating appearance."""


def _appearances(ctx: ReviewContext):
    """Pick the best track per (cluster, shot) and order clusters by screen time."""
    rep = ctx.faces
    by_cluster: dict[int, dict[int, object]] = {}
    for tr in rep.tracks:
        if tr.size < 0.06:
            continue
        cur = by_cluster.setdefault(tr.cluster, {}).get(tr.shot)
        if cur is None or tr.size * len(tr.obs) > cur.size * len(cur.obs):
            by_cluster[tr.cluster][tr.shot] = tr
    screen = {c: sum(t.end - t.start + 0.1 for t in d.values()) for c, d in by_cluster.items()}
    main = [c for c in sorted(screen, key=lambda c: -screen[c])
            if len(by_cluster[c]) >= 2 or screen[c] >= 1.5][:MAX_CHARS]
    loose = [t for c, d in by_cluster.items() if c not in main for t in d.values() if t.size >= 0.10]
    loose = sorted(loose, key=lambda t: -t.size * len(t.obs))[:MAX_LOOSE]
    groups = []
    for c in main:
        trs = sorted(by_cluster[c].values(), key=lambda t: t.start)
        if len(trs) > MAX_PER_CHAR:
            keep = set(np.linspace(0, len(trs) - 1, MAX_PER_CHAR - 3).round().astype(int))
            keep |= set(np.argsort([t.sim_to_cluster for t in trs])[:3])  # always show the outliers
            trs = [t for i, t in enumerate(trs) if i in keep]
        groups.append((f"C{c}", trs))
    for i, t in enumerate(sorted(loose, key=lambda t: t.start)):
        groups.append((f"U{i}", [t]))
    return groups


def run(ctx: ReviewContext) -> list[Candidate]:
    groups = _appearances(ctx)
    if not groups:
        return []
    content: list[dict] = []
    index: dict[str, tuple] = {}
    ser = ctx.series
    for gid, trs in groups:
        cid = int(gid[1:]) if gid.startswith("C") else None
        name = ser.names.get(cid) if ser is not None and cid is not None else None
        content.append(llm.text_block(f"=== Group {gid}" + (f" = {name} (recognised from the series cast)" if name else "")
                                      + f" ({len(trs)} appearance{'s' if len(trs) > 1 else ''}) ==="))
        if name:
            ref = ser.references.get(name)
            img = cv2.imread(str(ref)) if ref else None
            if img is not None:
                content += llm.labelled(f"{name}: series reference image (the canonical look)",
                                        resize_long(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), 640), 640)
            for k, mp in enumerate(ser.memory.get(name, [])[:2]):
                m = cv2.imread(str(mp))
                if m is not None:
                    content += llm.labelled(f"{name} in an earlier episode", cv2.cvtColor(m, cv2.COLOR_BGR2RGB), 384)
        for tr in trs:
            ob = tr.best()
            frame = ctx.frames.get(ob.t)
            if frame is None:
                continue
            ref = f"{gid}-s{tr.shot + 1}"
            log = ctx.shot_log.get(tr.shot, {})
            scene = f"{log.get('location', '?')}, {log.get('time_of_day', '?')}" if log else "?"
            face = crop(frame, ob.box, pad=0.35, out=320)
            body = crop(frame, upper_body_box(ob.box), pad=0.0, square=False, out=480)
            content.append(llm.text_block(f"{ref} | shot {tr.shot + 1} at {ob.t:.1f}s | scene: {scene}"))
            content.append(llm.image_block(face, 320))
            content.append(llm.image_block(body, 480))
            index[ref] = (tr, ob)
    shots_txt = "\n".join(
        f"shot {i + 1}: {l.get('location', '?')} / {l.get('time_of_day', '?')} / {l.get('summary', '')}"
        for i, l in sorted(ctx.shot_log.items()))
    intro = f"Episode shot list for context:\n{shots_txt}\n\nAppearances follow."
    if ser is not None:
        intro = (ser.brief() + "\n\nCompare each recognised character with their series reference image and earlier "
                 "episodes too: a look that drifts from the series canon (face, hair, outfit, age, signature "
                 "features) is a consistency note even if it is consistent within this episode.\n\n" + intro)
    content.insert(0, llm.text_block(intro))
    out = llm.call_structured(stage="characters", model=config.MODEL_JUDGE, system=SYSTEM, content=content,
                              schema=CharacterReview, ledger=ctx.ledger, effort="high", max_tokens=24000)
    if out is None:
        return []
    ctx.characters = {"characters": [c.model_dump() for c in out.characters],
                      "appearances": {k: {"shot": v[0].shot, "t": v[1].t, "box": v[1].box}
                                      for k, v in index.items()}}
    cands = []
    for f in out.findings:
        if f.ref not in index:
            continue
        tr, ob = index[f.ref]
        ev = [Evidence(ob.t, "crop", ob.box, f.ref)]
        shots = [tr.shot]
        if f.reference in index:
            rtr, rob = index[f.reference]
            ev.append(Evidence(rob.t, "crop", rob.box, f.reference))
            shots.append(rtr.shot)
        shot = ctx.shots[tr.shot]
        cands.append(Candidate(
            source="characters", category="character", subtype=f.subtype,
            t=max(shot.start, min(ob.t, shot.start + 0.4)),
            description=f.description, severity=f.severity, confidence=f.confidence, evidence=ev, shots=shots,
            data={"character": f.character, "sim_to_cluster": round(tr.sim_to_cluster, 3)}))
    ctx.progress("characters", f"Compared {len(index)} appearances of {len(out.characters)} characters")
    return cands
