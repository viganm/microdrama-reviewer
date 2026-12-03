"""Which notes should the review keep? Score every candidate once, then simulate selection rules.

    python eval/selection_analysis.py real-v9-dev real-v9-held
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
sys.path.insert(0, str(ROOT / "eval"))
from app.pipeline import llm  # noqa: E402
from score import match  # noqa: E402


def load(tag):
    runs = ROOT / "eval" / "runs" / tag
    for d in sorted(runs.iterdir()):
        res = d / "ours" / "result.json"
        gt = ROOT / "eval" / "ground_truth" / f"{d.name}.json"
        if res.exists() and gt.exists():
            yield d.name, json.loads(res.read_text()), json.loads(gt.read_text())["notes"]


def main():
    rows = []
    for tag in sys.argv[1:]:
        for name, r, gt in load(tag):
            cache = ROOT / "eval" / "runs" / tag / name / "candidate_matches.json"
            others = [i for i in r["issues"] if i["source"] != "director"]
            director = [c for c in r["candidates"] if c["source"] == "director"]
            preds = [{"id": f"o{k}", "t": i["t"], "end": i.get("end"), "category": i["category"],
                      "description": i["description"], "kind": "other", "severity": i["severity"], "source": i["source"],
                      "confidence": i["confidence"], "shot": (i.get("shots") or [0])[0]} for k, i in enumerate(others)]
            preds += [{"id": f"d{k}", "t": c["t"], "end": c.get("end"), "category": c["category"],
                       "description": c["description"], "kind": "director", "severity": c["severity"], "source": "director",
                       "confidence": c["confidence"], "shot": (c.get("shots") or [0])[0]} for k, c in enumerate(director)]
            if cache.exists():
                m = json.loads(cache.read_text())
            else:
                m = match(gt, preds, 3.0, llm.Ledger())
                cache.write_text(json.dumps(m))
            hit_ids = {v for v in m.values() if v}
            rows.append((name, r["video"]["duration"], len(gt), preds, hit_ids))

    def evaluate(label, pick):
        found = notes = gts = 0
        for name, dur, ngt, preds, hits in rows:
            keep = pick(preds, dur)
            found += len({p["id"] for p in keep} & hits)
            notes += len(keep)
            gts += ngt
        print(f"{label:46s} recall {found:3d}/{gts} = {found / gts:5.1%}   notes/episode {notes / len(rows):5.1f}")

    others = lambda ps: [p for p in ps if p["kind"] == "other"]  # noqa: E731
    rank = lambda p: (p["severity"] != "critical", -p["confidence"])  # noqa: E731

    def per_window(k):
        def f(ps, dur):
            d = [p for p in ps if p["kind"] == "director"]
            by = {}
            for p in d:
                by.setdefault(p["shot"] // 6, []).append(p)
            return others(ps) + [p for w in by.values() for p in sorted(w, key=rank)[:k]]
        return f

    def global_budget(div):
        def f(ps, dur):
            d = sorted([p for p in ps if p["kind"] == "director"], key=rank)
            return others(ps) + d[:max(8, round(dur / div))]
        return f

    evaluate("all candidates", lambda ps, dur: ps)
    evaluate("non-director only", lambda ps, dur: others(ps))
    for k in (1, 2, 3):
        evaluate(f"director top-{k} per 6-shot window", per_window(k))
    for div in (8, 6, 5, 4):
        evaluate(f"director global budget dur/{div}", global_budget(div))
    evaluate("director confidence >= 0.7", lambda ps, dur: others(ps) + [p for p in ps if p["kind"] == "director" and p["confidence"] >= 0.7])
    evaluate("director critical only", lambda ps, dur: others(ps) + [p for p in ps if p["kind"] == "director" and p["severity"] == "critical"])

    def lean_others(ps, cap=5):
        keep = [p for p in ps if p["kind"] == "other" and p["source"] in ("story", "delivery", "lipsync")]
        tech = sorted([p for p in ps if p["kind"] == "other" and p["source"] not in ("story", "delivery", "lipsync")
                       and p["severity"] == "critical" and p["confidence"] >= 0.7], key=lambda p: -p["confidence"])
        return keep + tech[:cap]

    def combo(minor_per_window, cap=5, div=None):
        def f(ps, dur):
            crit = [p for p in ps if p["kind"] == "director" and p["severity"] == "critical"]
            minor = [p for p in ps if p["kind"] == "director" and p["severity"] != "critical"]
            by = {}
            for p in minor:
                by.setdefault(p["shot"] // 6, []).append(p)
            extra = [p for w in by.values() for p in sorted(w, key=lambda p: -p["confidence"])[:minor_per_window]]
            out = lean_others(ps, cap) + crit + extra
            return out
        return f

    def shipped(ps, dur):
        rank = lambda p: (p["severity"] != "critical", -p["confidence"])  # noqa: E731
        best = {}
        for p in sorted([p for p in ps if p["kind"] == "director"], key=rank):
            best.setdefault(p["shot"], p)
        crit = [p for p in best.values() if p["severity"] == "critical"]
        win = {}
        for p in best.values():
            if p["severity"] != "critical" and p["confidence"] >= 0.7:
                win.setdefault(p["shot"] // 6, []).append(p)
        return lean_others(ps) + crit + [sorted(w, key=rank)[0] for w in win.values()]

    evaluate("SHIPPED RULE (judge.select)", shipped)

    def one_per_shot(others_fn):
        def f(ps, dur):
            rank = lambda p: (p["severity"] != "critical", -p["confidence"])  # noqa: E731
            best = {}
            for p in sorted([p for p in ps if p["kind"] == "director"], key=rank):
                best.setdefault(p["shot"], p)
            return others_fn(ps) + list(best.values())
        return f

    evaluate("ONE PER SHOT + lean others", one_per_shot(lean_others))
    evaluate("ONE PER SHOT + all others", one_per_shot(lambda ps: [p for p in ps if p["kind"] == "other"]))

    def one_per_shot_conf(minconf):
        def f(ps, dur):
            rank = lambda p: (p["severity"] != "critical", -p["confidence"])  # noqa: E731
            best = {}
            for p in sorted([p for p in ps if p["kind"] == "director"], key=rank):
                best.setdefault(p["shot"], p)
            keep = [p for p in best.values() if p["severity"] == "critical" or p["confidence"] >= minconf]
            return lean_others(ps) + keep
        return f

    for mc in (0.6, 0.65, 0.7):
        evaluate(f"ONE PER SHOT, minors conf>={mc} + lean", one_per_shot_conf(mc))
    evaluate("lean others only", lambda ps, dur: lean_others(ps))
    evaluate("lean others + director critical", combo(0))
    evaluate("lean others + dir critical + 1 minor/window", combo(1))
    evaluate("lean others(cap 3) + dir critical", combo(0, 3))
    evaluate("lean others(cap 8) + dir crit + 1 minor/win", combo(1, 8))


if __name__ == "__main__":
    main()
