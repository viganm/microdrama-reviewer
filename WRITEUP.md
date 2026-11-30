# Approach and accuracy

## How it examines the video

The standard approach shows a model about one low-resolution frame per second. It can't compare shot 3 with shot 17, and it guesses timecodes. **Slate first turns the episode into evidence, then asks Claude narrow questions about that evidence:**

1. **Perceive** (local CPU, about 45 s, no model calls).
   - Every frame: cuts, A-B-A flash frames, pixel-exact freezes and black frames.
   - Faces at 10 fps: tracked (YuNet), clustered into identities (SFace), with mouth opening from MediaPipe.
   - Words with timings from faster-whisper. A second pass re-listens to every stretch that has sound but no words.
   - A loudness envelope: level jumps on cuts, drop-outs, lines mixed off the rest.
   - Each shot's colour cast.
2. **Log every shot** like a script supervisor (wardrobe, hair, props, light, on-screen text). VLMs are poor at spot-the-difference but good at describing one image, so cross-shot checks compare descriptions, then look.
3. **Inspect, one narrow question at a time.** Per-error-type queries find more ([Spotlight](https://arxiv.org/abs/2511.18102)).
   - Character galleries: one face crop and one torso crop per appearance of each identity.
   - Continuity: two passes, props/blocking and light/time-of-day, plus a shot-level colour outlier detector.
   - Artifact scan: a filmstrip per shot plus zoomed crops of every hand and face. VLMs count fingers from priors unless the hand is cropped tight.
   - Lip-sync strips: mouth crops with the spoken word under each.
   - Subtitles compared with speech.
   - An audio judge over the measurements.
   - Story: hook, pacing and cliffhanger against explicit craft rules.
4. **Second look and edit.** Each visual candidate is re-checked on higher-resolution evidence (the zoom, neighbouring frames, or both shots) and kept only if the problem is visible there. Measured facts skip this step: silence mid-sentence, an exact freeze, an A-B-A flash. A final pass merges duplicates. **Timecodes come from frames, cuts and word timings, never from the model.**

## What did not work

- **"Do these two shots differ?"** produced confident false changes, and compared two different soldiers as one character. Fixed by describing shots separately, plus an identity rule: same costume, role and scene with a different face *is* the error.
- **Trusting the transcript.** VAD dropped a child's lines under music, which produced critical false "missing voice" notes. Gap re-listening and a re-listen check before any such note removed them.
- **Lip-sync by audio/mouth cross-correlation.** On AI faces over music the lag estimate was noise, so I removed it. "Lips not moving" is down-weighted because voice-over looks identical.
- **Verifying from 5 fps stills.** It rejected real 2-frame flashes; short events now use exact frames.
- **Unbudgeted threads** (Whisper, OpenCV and ffmpeg each taking every core) made perception 4× slower.

## Accuracy

The studio's example episodes had not arrived, so I couldn't measure the share of *their* notes found. To measure as I went, I built a **defect-injection benchmark**: 4 real AI-made vertical episodes, each with 8 planted problems at known timecodes, 32 in total. The baseline is the standard approach on the same model (1 fps frames plus the transcript, one prompt). A strict matcher scores within ±3 s.

| Planted (4 of each) | Slate | Baseline |
|---|---|---|
| Face transplant | 3 | 2 |
| 2-frame flash | 4 | 1 |
| 1 s freeze | 4 | 0 |
| Volume jump | 4 | 0 |
| Drop-out mid-line | 3 | 1 |
| Mirrored shot | 1 | 3 |
| Lighting jump | 1 | 1 |
| Lip-sync offset (0.4 s) | 0 | 0 |
| **Found** | **20/32 (62%)** | **8/32 (25%)** |
| Mean timecode error | 0.3 s | 1.1 s |

Slate scores 20–21 of 32 across runs. The baseline lands near the studio's ~20%.

**Precision**, checked by eye on an untouched episode: all 10 notes hold up, 3 of them judgement calls on story. The first version wrote 27 notes there, several false.

**Cost and speed:** about $1.50 and 2 minutes per 2-minute episode (measured: $1.55, 111 s). Haiku writes the shot log, Sonnet scans for artifacts, and Opus makes only the judgement calls.

## What it still misses

- Lip-sync offsets under about 0.5 s.
- Wrong voice: there is no speaker-embedding check yet.
- Mirrored shots.
- Small props in wide shots.
- Story notes, which depend on taste. This is where the strategists' notes would calibrate it most.

`eval/run_bench.py` scores against real notes as soon as they exist.
