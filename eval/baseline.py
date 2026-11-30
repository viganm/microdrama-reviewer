"""The "standard approach", for comparison: hand the model the whole episode in one prompt
(frames sampled at 1 fps, like a video LLM's default, plus the transcript so it can 'hear')
and ask for the strategist's notes. Same model, same rubric, same output format as ours.

    python eval/baseline.py episode.mp4 out_dir
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import config  # noqa: E402
from app.pipeline import audio, llm, media  # noqa: E402
from app.pipeline.frames import resize_long  # noqa: E402
from app.pipeline.prompts import STRATEGIST  # noqa: E402


class Note(BaseModel):
    t: float
    category: Literal["character", "continuity", "visual", "audio", "story"]
    description: str
    severity: Literal["critical", "minor"]


class Review(BaseModel):
    notes: list[Note]


def run(src: Path, out_dir: Path) -> dict:
    t0 = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    info = media.probe(src)
    wav = out_dir / "audio.wav"
    media.extract_audio(src, wav)
    aud = audio.analyze(wav, info.duration)
    content = [llm.text_block(f"Episode, {info.duration:.1f}s. Transcript:\n{aud.transcript_text() or '(none)'}\n\n"
                              "Frames, one per second:")]
    t = 0.5
    while t < info.duration:
        f = media.grab_frame(src, t)
        if f is not None:
            content += llm.labelled(f"{t:.1f}s", resize_long(f, 512), 512)
        t += 1.0
    ledger = llm.Ledger()
    out = llm.call_structured(stage="baseline", model=config.MODEL_JUDGE, system=STRATEGIST +
                              "\n\nReview this episode and write your timecoded notes.", content=content,
                              schema=Review, ledger=ledger, effort="high", max_tokens=16000)
    issues = [{"id": f"b{k}", "t": n.t, "end": None, "category": n.category, "description": n.description,
               "severity": n.severity} for k, n in enumerate(sorted(out.notes if out else [], key=lambda n: n.t))]
    res = {"issues": issues, "cost": ledger.to_dict(), "timings": {"total": round(time.time() - t0, 1)}}
    (out_dir / "result.json").write_text(json.dumps(res, indent=1))
    return res


if __name__ == "__main__":
    r = run(Path(sys.argv[1]), Path(sys.argv[2]))
    print(json.dumps({"notes": len(r["issues"]), "cost": r["cost"]["cost_usd"], "seconds": r["timings"]["total"]}))
    for i in r["issues"]:
        print(f"{i['t']:6.1f}s {i['severity']:8s} {i['category']:11s} {i['description']}")
