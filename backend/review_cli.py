"""Run a review from the command line: python review_cli.py path/to/episode.mp4 [out_dir]"""
import json
import sys
import time
from pathlib import Path

from app.pipeline.run import review


def main():
    src = Path(sys.argv[1])
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("../data/cli") / src.stem
    last = {"s": None}

    def prog(state):
        s = state["stage"]
        st = state["stages"][s]
        line = f"[{s}] {st['status']} {st.get('detail', '')}"
        if line != last["s"]:
            print(f"{time.strftime('%H:%M:%S')} {line}", flush=True)
            last["s"] = line

    res = review(src, out, prog, make_proxy="--proxy" in sys.argv)
    print(json.dumps({"timings": res["timings"], "cost": res["cost"], "errors": res["errors"]}, indent=1))
    for i in res["issues"]:
        print(f"{i['timecode']}  {i['severity']:8s} {i['category_label']:22s} {i['description']}")


if __name__ == "__main__":
    main()
