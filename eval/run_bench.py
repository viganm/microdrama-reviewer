"""Run our reviewer and the one-prompt baseline on every benchmark episode and score both.

    python eval/run_bench.py [--only ours|baseline] [--tag v3] [names...]

Ground truth: eval/bench/*.inj.json (synthetic) and eval/ground_truth/*.json (real
strategist notes, when available: {"video": "...", "notes": [...]}).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "eval"))

from app.pipeline.run import review  # noqa: E402
import baseline  # noqa: E402
from score import score  # noqa: E402


def sets(bench: str = "bench") -> list[tuple[str, Path, Path]]:
    out = []
    for gt in sorted((ROOT / "eval" / bench).glob("*.inj.json")):
        meta = json.loads(gt.read_text())
        out.append((gt.stem, gt.parent / meta["video"], gt))
    for gt in sorted((ROOT / "eval" / "ground_truth").glob("*.json")):
        meta = json.loads(gt.read_text())
        out.append((gt.stem, (gt.parent / meta["video"]).resolve(), gt))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("names", nargs="*")
    ap.add_argument("--only", choices=["ours", "baseline"])
    ap.add_argument("--tag", default="dev")
    ap.add_argument("--tol", type=float, default=3.0)
    ap.add_argument("--rescore", action="store_true", help="only re-score existing results")
    ap.add_argument("--bench", default="bench", help="folder under eval/ with *.inj.json")
    a = ap.parse_args()
    runs = ROOT / "eval" / "runs" / a.tag
    summary = {}
    for name, video, gt in sets(a.bench):
        if a.names and name not in a.names:
            continue
        print(f"\n=== {name}", flush=True)
        for kind in ("ours", "baseline"):
            if a.only and kind != a.only:
                continue
            out = runs / name / kind
            res_path = out / "result.json"
            if not a.rescore or not res_path.exists():
                t0 = time.time()
                if kind == "ours":
                    review(video, out, None, make_proxy=False)
                else:
                    baseline.run(video, out)
                print(f"  {kind}: ran in {time.time() - t0:.0f}s", flush=True)
            s = score(gt, res_path, a.tol, verbose=False)
            summary.setdefault(name, {})[kind] = s
            print(f"  {kind}: recall {s['found']}/{s['gt']} · {s['predicted']} notes · "
                  f"tc err {s['timecode_error_mean_s']}s · ${s['cost_usd']} · {s['seconds']}s · {s['by_category']}",
                  flush=True)
    runs.mkdir(parents=True, exist_ok=True)
    (runs / "summary.json").write_text(json.dumps(summary, indent=1))
    tot = {}
    for name, kinds in summary.items():
        for kind, s in kinds.items():
            t = tot.setdefault(kind, {"gt": 0, "found": 0, "notes": 0, "cost": 0.0, "secs": 0.0, "n": 0})
            t["gt"] += s["gt"]
            t["found"] += s["found"]
            t["notes"] += s["predicted"]
            t["cost"] += s["cost_usd"] or 0
            t["secs"] += s["seconds"] or 0
            t["n"] += 1
    print("\n=== total")
    for kind, t in tot.items():
        print(f"  {kind}: recall {t['found']}/{t['gt']} = {t['found'] / max(1, t['gt']):.0%} · "
              f"{t['notes'] / t['n']:.1f} notes/episode · ${t['cost'] / t['n']:.2f}/episode · "
              f"{t['secs'] / t['n']:.0f}s/episode")


if __name__ == "__main__":
    main()
