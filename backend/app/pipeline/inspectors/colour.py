"""Shot-level colour continuity (deterministic candidate generator).

AI shots are generated one by one, so a shot can come out with a different white balance,
exposure or time-of-day look than the coverage around it. We measure each shot's colour cast
(mean CIELAB of its middle frame) and flag a shot that departs sharply from BOTH neighbours
while those neighbours agree with each other: an A-B-A pattern at shot level, which is what a
lighting jump inside a scene looks like. The verifier then looks at the three shots and decides
whether it is one scene and a real mismatch (a deliberate cut to night is not).
"""
from __future__ import annotations

import cv2
import numpy as np

from ..frames import resize_long
from ..schema import Candidate, Evidence, ReviewContext


def _lab(img: np.ndarray) -> np.ndarray:
    small = resize_long(img, 160)
    lab = cv2.cvtColor(small, cv2.COLOR_RGB2LAB).reshape(-1, 3).astype(np.float32)
    lab[:, 0] *= 100 / 255
    lab[:, 1:] -= 128
    return np.median(lab, axis=0)


def run(ctx: ReviewContext) -> list[Candidate]:
    shots = [s for s in ctx.shots if s.duration >= 0.6]
    if len(shots) < 3:
        return []
    labs = []
    for s in shots:
        f = ctx.frames.get(ctx.safe_t(s.mid, s))
        labs.append(_lab(f) if f is not None else None)
    out = []
    for k in range(1, len(shots) - 1):
        a, b, c = labs[k - 1], labs[k], labs[k + 1]
        if a is None or b is None or c is None:
            continue
        d_ac = float(np.linalg.norm(a - c))
        d_ab = float(np.linalg.norm(a - b))
        d_bc = float(np.linalg.norm(b - c))
        cast = float(np.linalg.norm((b - (a + c) / 2)[1:]))     # chroma departure (a*, b*)
        light = abs(float(b[0] - (a[0] + c[0]) / 2))             # lightness departure
        if d_ac < 10 and min(d_ab, d_bc) > 18 and (cast > 10 or light > 22):
            s, p, n = shots[k], shots[k - 1], shots[k + 1]
            tone = "colder/bluer" if b[2] < (a[2] + c[2]) / 2 - 6 else "warmer" if b[2] > (a[2] + c[2]) / 2 + 6 else \
                "darker" if b[0] < (a[0] + c[0]) / 2 else "brighter"
            out.append(Candidate(
                source="colour", category="continuity", subtype="lighting_jump", t=ctx.safe_t(s.start + 0.15, s),
                description=f"Shot {s.index + 1} is graded noticeably {tone} than the shots either side of it, so the "
                            f"lighting jumps within the scene.",
                severity="minor", confidence=min(0.75, 0.4 + (min(d_ab, d_bc) - 18) / 40),
                shots=[p.index, s.index, n.index],
                evidence=[Evidence(ctx.safe_t(p.mid, p), label=f"shot {p.index + 1}"),
                          Evidence(ctx.safe_t(s.mid, s), label=f"shot {s.index + 1}"),
                          Evidence(ctx.safe_t(n.mid, n), label=f"shot {n.index + 1}")],
                data={"delta_e": round(min(d_ab, d_bc), 1), "neighbours_delta_e": round(d_ac, 1)}))
    return out
