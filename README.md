# Slate: an AI first-pass reviewer for microdramas

Upload a vertical microdrama episode and get timecoded notes on what to fix, shown next to the video. Each note has a timecode, a category, a one-sentence description, a severity, and the frames that prove it. Click a note and the player jumps to that moment.

**Live:** _see the link in the submission email_ · **How it works and how accurate it is:** [WRITEUP.md](WRITEUP.md)

## Why it doesn't just send the video to a model

The usual approach is to hand a vision model the video and a prompt. That sees about one low-resolution frame per second, can't put shot 3 next to shot 17, and guesses timecodes. Slate turns the episode into evidence first, then asks Claude narrow questions about that evidence:

```
          ┌──────────── perceive (CPU, ~45 s, no model calls) ─────────────┐
 episode ─┤ cuts · flash/freeze frames · face tracks + identities · mouths │
          │ words with timing · pitch/pace/pauses/loudness of every line   │
          └───────────────┬─────────────────────────────────────────────────┘
                          ├── recognise the series from faces (optional library of series bibles)
                          ▼
              shot log (one per shot: who, wardrobe, props, light, on-screen text)
                          ▼
   director's pass ── shot by shot: clarity · necessity · length · framing · transitions ·
                      shows-what-the-line-says · performance · AI look
   specialists ────── character galleries · continuity · voice delivery · AI artifacts ·
                      lip-sync · text vs speech · audio · story (hook, pacing, cliffhanger)
                          ▼
   second look on high-res evidence → one note per shot → merge and grade severity
                          ▼
   previous cut (if any): earlier notes mapped by dialogue alignment → fixed / still there / cut
```

Timecodes come from frame indices, shot boundaries and word timings, never from the model.

### Series library and series memory

The upload is only a video. If the server's library holds the series bible (`series.json` and `cast/` images, the format the studio uses), Slate recognises the series from the faces alone. It then:

- names the characters,
- checks them against their reference images and against how they looked in earlier reviewed episodes,
- holds performances to the bible's "play / never play" direction and the series' rules.

Each review adds the characters' look to the series memory. An unknown series gets the plain video-only review.

```bash
cd backend && ../.venv/bin/python add_series.py "/path/to/Series folder"     # locally
curl -H "Authorization: Bearer $ADMIN_TOKEN" -F file=@series.zip https://<host>/api/admin/series   # on a server
```

Series material is studio-internal. It is never committed and lives only on the server's volume.

### Cuts

Upload a new cut and Slate matches it to the review of the earlier cut. It finds that review automatically among the reviews made in the same browser, or you pick it. Every earlier note is then mapped onto the new cut by aligning the dialogue and checked again: **fixed**, **still there**, or **moment cut**.

### Privacy

Reviews are listed only in the browser that made them. A review's link (64-bit random id) is the only way to open it.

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

## Test

```bash
cd backend && ../.venv/bin/python -m pytest -q tests     # detectors, pitch tracker, cut mapping, API safety
```

## Evaluate

```bash
# the studio's example episodes: every cut with notes becomes a scored ground-truth file (git-ignored)
.venv/bin/python eval/import_examples.py ~/Downloads/microdrama-review-examples
.venv/bin/python eval/run_bench.py --bench none --tag final        # our review + the one-prompt baseline, scored
.venv/bin/python eval/selection_analysis.py final                   # how note selection trades recall for volume

# plant known defects into an episode (writes the edited video + ground-truth notes)
.venv/bin/python eval/inject.py examples/public/ep2_duke.mp4 --donor examples/public/ep4_mafia_don.mp4

# run our reviewer and the one-prompt baseline on every benchmark episode and score both
LLM_CACHE_DIR=eval/cache .venv/bin/python eval/run_bench.py --tag v3

# score any result against real strategist notes
.venv/bin/python eval/score.py eval/ground_truth/episode1.json data/jobs/<id>/result.json
```

Strategist notes go in `eval/ground_truth/<name>.json` as `{"video": "...", "notes": [{"t", "category", "description", "severity"}]}`, and `run_bench.py` picks them up automatically.

## Results

The studio sent 12 example cuts with 143 strategist notes. Slate was tuned on 4 cuts and tested on held-out cuts it had never seen. On the 4 held-out cuts that carry most of the held-out notes, Slate finds **33% of the strategist notes (15/45)**. The one-prompt approach on the same model finds 9% (4/45). Slate writes about 64 notes per episode, and timecodes sit on exact frames. Method, cost, false positives and what it still misses are in [WRITEUP.md](WRITEUP.md).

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
| `MODEL_SCAN` | `claude-sonnet-5-5` | Visual second looks, lip-sync strips, cut comparison |
| `MODEL_FAST` | `claude-haiku-5-5` | Per-shot continuity log, artifact scan |
| `MODEL_DIRECTOR` | `claude-opus-5-5` | The shot-by-shot director's pass |
| `ADMIN_TOKEN` | (unset) | Enables `/api/admin/series` for loading series bibles |
| `WHISPER_MODEL` | `small` | faster-whisper model |
| `MAX_PARALLEL_REVIEWS` | `2` | Concurrent reviews per instance |
| `DATA_DIR` | `./data` | Uploads, stills, results |

All perception models are permissively licensed: YuNet (MIT), SFace (Apache-2.0), MediaPipe (Apache-2.0) and faster-whisper (MIT).
