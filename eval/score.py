"""Score a review against ground-truth notes.

    python eval/score.py GT.json RESULT.json [--tol 3]

A ground-truth note counts as found when a predicted note within ±tol seconds describes
the same problem. "Same problem" is decided by Claude (a strict matcher prompt), since
wording never matches literally; each prediction can satisfy at most one ground-truth note.

GT.json:     {"notes": [{"t": 12.3, "category": "...", "description": "...", "severity": "..."}]}
RESULT.json: the pipeline's result.json (uses "issues")
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import config  # noqa: E402,F401  (loads .env)
from app.pipeline import llm  # noqa: E402


class Match(BaseModel):
    gt: str
    pred: str | None = Field(description="Id of the predicted note that reports the same problem, or null.")
    why: str


class Matching(BaseModel):
    matches: list[Match]


SYSTEM = """You compare an AI reviewer's notes on a video episode with a human strategist's notes. For each \
strategist note, find the AI note (among the listed candidates near the same time) that reports the SAME \
underlying problem: same thing wrong, same subject, even if worded differently or filed under another \
category. A note about a different problem at a nearby time is not a match. A vague AI note that would lead an \
editor to the same fix counts. Each AI note may match at most one strategist note. Return one entry per \
strategist note, with pred null when none matches."""


def match(gt: list[dict], pred: list[dict], tol: float, ledger: llm.Ledger) -> dict[str, str | None]:
    lines = []
    for k, g in enumerate(gt):
        near = [p for p in pred if abs(p["t"] - g["t"]) <= tol or
                (p.get("end") and p["t"] - tol <= g["t"] <= p["end"] + tol)]
        cands = "\n".join(f"    {p['id']} @ {p['t']:.1f}s [{p['category']}] {p['description']}" for p in near) or "    (none)"
        lines.append(f"G{k} @ {g['t']:.1f}s [{g['category']}] {g['description']}\n  candidates:\n{cands}")
    out = llm.call_structured(stage="score", model=config.MODEL_JUDGE, system=SYSTEM,
                              content=[llm.text_block("\n\n".join(lines))], schema=Matching, ledger=ledger,
                              effort="medium", max_tokens=8000)
    res: dict[str, str | None] = {f"G{k}": None for k in range(len(gt))}
    used = set()
    ids = {p["id"] for p in pred}
    for m in (out.matches if out else []):
        if m.gt in res and m.pred in ids and m.pred not in used:
            res[m.gt] = m.pred
            used.add(m.pred)
    return res


def score(gt_path: Path, result_path: Path, tol: float = 3.0, verbose: bool = True) -> dict:
    gt = json.loads(gt_path.read_text())["notes"]
    res = json.loads(result_path.read_text())
    pred = res.get("issues", [])
    ledger = llm.Ledger()
    m = match(gt, pred, tol, ledger)
    by_id = {p["id"]: p for p in pred}
    found = [k for k, v in m.items() if v]
    errs = [abs(by_id[m[k]]["t"] - gt[int(k[1:])]["t"]) for k in found]
    cats: dict[str, list[int]] = {}
    for k, g in enumerate(gt):
        c = cats.setdefault(g["category"], [0, 0])
        c[1] += 1
        if m[f"G{k}"]:
            c[0] += 1
    out = {
        "gt": len(gt), "found": len(found), "recall": round(len(found) / max(1, len(gt)), 3),
        "predicted": len(pred), "unmatched_predictions": len(pred) - len(found),
        "timecode_error_mean_s": round(sum(errs) / len(errs), 2) if errs else None,
        "within_1s": sum(e <= 1.0 for e in errs), "within_2s": sum(e <= 2.0 for e in errs),
        "by_category": {c: f"{v[0]}/{v[1]}" for c, v in cats.items()},
        "cost_usd": res.get("cost", {}).get("cost_usd"), "seconds": res.get("timings", {}).get("total"),
        "matches": {f"{gt[int(k[1:])]['t']:.1f}s {gt[int(k[1:])].get('subtype', gt[int(k[1:])]['category'])}":
                    (f"{by_id[v]['t']:.1f}s {by_id[v]['description']}" if v else None) for k, v in m.items()},
    }
    if verbose:
        print(json.dumps(out, indent=1))
    return out


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("gt")
    ap.add_argument("result")
    ap.add_argument("--tol", type=float, default=3.0)
    a = ap.parse_args()
    score(Path(a.gt), Path(a.result), a.tol)
