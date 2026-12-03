"""Offline: how much recall survives different note-selection strategies (no pipeline re-run)."""
import json, sys
from pathlib import Path
sys.path.insert(0, "backend")
from app import config  # noqa
from app.pipeline import llm
from app.pipeline.judge import EditorialDecision, EDIT_SYSTEM
from app.pipeline.schema import CATEGORY_LABEL

DROP = {("signals", "frozen_frame"), ("signals", "black_frames"), ("audio", "room_tone_jump"), ("audio", "abrupt_ending")}

def select(issues, duration, system, budget_div):
    issues = [i for i in issues if (i["source"], i["subtype"]) not in DROP and not (i["source"] == "signals" and i["subtype"] == "flash_frame" and "frame flash of an unrelated" in i["description"] and "1-frame" in i["description"])]
    n = max(10, round(duration / budget_div))
    rows = "\n".join(f"{i['id']} | {i['t']:.1f}s | {CATEGORY_LABEL[i['category']]} | {i['severity']} | {i['description']}" for i in issues)
    out = llm.call_structured(stage="edit", model=config.MODEL_JUDGE, system=system, content=[llm.text_block(
        f"Episode length {duration:.0f}s. Keep at most {n} notes.\nVerified notes:\n" + rows)], schema=EditorialDecision,
        ledger=llm.Ledger(), effort="medium", max_tokens=8000)
    keep = set(out.keep) if out else {i["id"] for i in issues}
    return [i for i in issues if i["id"] in keep], n

tag = sys.argv[1] if len(sys.argv) > 1 else "real-v8"
div = float(sys.argv[2]) if len(sys.argv) > 2 else 5
s = json.load(open(f"eval/runs/{tag}/summary.json"))
SYSTEM = EDIT_SYSTEM.replace("Strategists on these episodes", "Strategists on these episodes") + """

Priorities when you must choose (this is what strategists act on most): 1. the viewer cannot tell who/where/what \
is happening, or a beat does not land; 2. performance or emotion wrong for the moment, characters out of \
character; 3. shots that are unnecessary, too long or too short, weak framing, rough transitions; 4. voice \
delivery (robotic, rushed, too quiet, wrong emotion); 5. the picture not showing what the line says; 6. character \
and continuity breaks; 7. obvious AI-looking shots and garbled text; 8. technical audio/picture glitches."""
tot_hit = tot_keep_hit = tot_n = tot_keep = 0
for name, k in s.items():
    r = json.load(open(f"eval/runs/{tag}/{name}/ours/result.json"))
    matched = {v.split(" ", 1)[1] for v in k["ours"]["matches"].values() if v}
    kept, n = select(r["issues"], r["video"]["duration"], SYSTEM, div)
    hits = sum(i["description"] in matched for i in r["issues"])
    khits = sum(i["description"] in matched for i in kept)
    print(f"{name:48s} budget {n:3d} kept {len(kept):3d}/{len(r['issues']):3d}  matched kept {khits}/{hits} (gt {k['ours']['gt']})")
    tot_hit += hits; tot_keep_hit += khits; tot_n += len(r["issues"]); tot_keep += len(kept)
print(f"TOTAL kept {tot_keep}/{tot_n} notes, matched kept {tot_keep_hit}/{tot_hit}")
