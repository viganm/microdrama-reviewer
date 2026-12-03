"""Turn the studio's example folder into ground-truth files for eval/run_bench.py.

    python eval/import_examples.py ~/Downloads/microdrama-review-examples

Writes eval/ground_truth/<series>__<episode>__v<N>.json for every cut that has notes.
The examples are internal material: eval/ground_truth/ is git-ignored on purpose.
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def slug(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def main(src: Path) -> None:
    out = ROOT / "eval" / "ground_truth"
    out.mkdir(parents=True, exist_ok=True)
    total = 0
    for notes_path in sorted(src.glob("*/*/notes.json")):
        data = json.loads(notes_path.read_text())
        for v in data["versions"]:
            if not v.get("notes"):
                continue
            name = f"{slug(data['series'])}__{slug(data['episode'])}__v{v['version']}"
            notes = []
            for n in v["notes"]:
                text = n["text"].strip()
                for r in n.get("replies", []) or []:
                    text += f" (reply: {r.get('text', r) if isinstance(r, dict) else r})"
                notes.append({"t": n["time"], "timecode": n["timecode"], "category": "strategist",
                              "description": " ".join(text.split())})
            (out / f"{name}.json").write_text(json.dumps({
                "video": str((notes_path.parent / v["video"]).resolve()),
                "series": data["series"], "episode": data["episode"], "version": v["version"],
                "series_dir": str(notes_path.parent.parent.resolve()),
                "notes": notes}, indent=1))
            total += len(notes)
            print(f"{name:55s} {len(notes):3d} notes")
    print("total", total)


if __name__ == "__main__":
    main(Path(sys.argv[1]).expanduser())
