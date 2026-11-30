# Slate: an AI first-pass reviewer for microdramas

Upload a vertical microdrama episode and get timecoded notes on what to fix, shown next to the video. Each note has a timecode, a category, a one-sentence description, a severity, and the frames that prove it. Click a note and the player jumps to that moment.

**Live:** _see the link in the submission email_ · **How it works and how accurate it is:** [WRITEUP.md](WRITEUP.md)

## Why it doesn't just send the video to a model

The usual approach is to hand a vision model the video and a prompt. That finds about 20% of what strategists flag, for three reasons:

- The model sees roughly one low-resolution frame per second.
- It can't compare shot 3 with shot 17 side by side.
- It guesses timecodes.

Slate turns the episode into evidence first, and only then asks Claude narrow questions about that evidence:

```
             ┌──────────────── perceive (CPU, ~35 s, no model calls) ─────────────────┐
 episode ──► │ cuts · flash/freeze/black frames · face tracks + identity clusters ·   │
             │ mouth opening per frame · speech with word timings · loudness · stills │
             └───────────────────────────────┬────────────────────────────────────────┘
                                             ▼
             shot log (one per shot: wardrobe, hair, props, light, on-screen text)
                                             ▼
   ┌──────────────┬──────────────┬─────────────────┬─────────────┬────────────┬─────────┬──────────┐
   │ character    │ continuity   │ artifact scan   │ lip-sync    │ text vs    │ audio   │ story    │
   │ galleries    │ props · light│ zoomed hands &  │ mouth strip │ speech     │ judge   │ hook ·   │
   │ per identity │ + colour A-B-A│ faces, filmstrip│ + measures  │ (subtitles)│ (DSP)   │ pacing   │
   └──────────────┴──────────────┴─────────────────┴─────────────┴────────────┴─────────┴──────────┘
                                             ▼
         second look: every candidate re-checked on high-res evidence → final edit
```

Timecodes come from frame indices, shot boundaries and word timings, never from the model.

## Run it locally

Requirements: Python 3.12, Node 20+, ffmpeg, and an Anthropic API key.

```bash
cp .env.example .env            # then set ANTHROPIC_API_KEY
python3.12 -m venv .venv && .venv/bin/pip install -r backend/requirements.txt
sh backend/models/download.sh   # YuNet, SFace, MediaPipe face/hand models (~50 MB)
(cd frontend && npm ci && npm run build)
cd backend && ../.venv/bin/uvicorn app.main:app --port 8000
```

Open http://localhost:8000 and drop in an episode. For frontend work, run `npm run dev` in `frontend/`; it proxies `/api` to port 8000.

Command line, without the UI:

```bash
cd backend && ../.venv/bin/python review_cli.py path/to/episode.mp4
```

With Docker:

```bash
docker build -t slate . && docker run -p 8000:8000 -e ANTHROPIC_API_KEY=sk-ant-... slate
```

## Evaluate

```bash
# plant known defects into an episode (writes the edited video + ground-truth notes)
.venv/bin/python eval/inject.py examples/public/ep2_duke.mp4 --donor examples/public/ep4_mafia_don.mp4

# run our reviewer and the one-prompt baseline on every benchmark episode and score both
LLM_CACHE_DIR=eval/cache .venv/bin/python eval/run_bench.py --tag v3

# score any result against real strategist notes
.venv/bin/python eval/score.py eval/ground_truth/episode1.json data/jobs/<id>/result.json
```

Strategist notes go in `eval/ground_truth/<name>.json` as `{"video": "...", "notes": [{"t", "category", "description", "severity"}]}`, and `run_bench.py` picks them up automatically.

## Results so far

On the defect-injection benchmark (4 episodes, 32 planted problems), Slate found 20/32 (62%) and the one-prompt baseline found 8/32 (25%). Mean timecode error was 0.3 s against 1.1 s. Cost and time are about $1.50 and 2 minutes per episode. Raw scores are in `eval/results-*.json`, and the details are in [WRITEUP.md](WRITEUP.md).

## Layout

```
backend/app/pipeline/
  media.py, signals.py     ffmpeg I/O; cuts, flash frames, freezes, flicker (full frame rate)
  faces.py, hands.py       YuNet + SFace identities, MediaPipe mouth landmarks, hand boxes
  audio.py                 faster-whisper words (with gap re-listening), loudness, edit-point events
  inspectors/*.py          one narrow Claude check each
  judge.py                 grouping, second look on evidence, final edit
  run.py                   orchestration, progress, result.json
backend/app/main.py        API (upload, status, result, video, evidence) + static frontend
frontend/src               React review workspace
eval/                      defect injection, baseline, scorer
```

## Configuration

| Variable | Default | |
|---|---|---|
| `ANTHROPIC_API_KEY` | (required) | |
| `MODEL_JUDGE` | `claude-opus-5-5` | Judgement calls: verification, characters, continuity, story |
| `MODEL_SCAN` | `claude-sonnet-5-5` | Per-shot artifact scan, lip-sync strips |
| `MODEL_FAST` | `claude-haiku-5-5` | Per-shot continuity log |
| `WHISPER_MODEL` | `small` | faster-whisper model |
| `MAX_PARALLEL_REVIEWS` | `2` | Concurrent reviews per instance |
| `DATA_DIR` | `./data` | Uploads, stills, results |

All perception models are permissively licensed: YuNet (MIT), SFace (Apache-2.0), MediaPipe (Apache-2.0) and faster-whisper (MIT).
