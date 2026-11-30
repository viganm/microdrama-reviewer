# Research notes

Condensed from the literature and product research done before building. These shaped the design choices in the pipeline.

## Why "upload the video + prompt" misses things

- Video LLMs sample around 1 fps at roughly 70–280 tokens per frame. A hand in a 9:16 medium shot is a few dozen pixels in that view, and a 3-frame glitch falls between samples.
- Temporal grounding is weak. Charades-STA mIoU is about 0.3–0.47 for frontier models, so model-produced timestamps are off by seconds. **We compute every timecode ourselves** from frame indices, shot boundaries and word timings.
- VLMs count from priors. "VLMs are Biased" (arXiv 2505.23941) measured 17% accuracy counting on altered images, and removing the background roughly doubled it. **Hands and faces are inspected as tight, upscaled crops.**
- VLMs are poor at spot-the-difference. VLM-SubtleBench (arXiv 2603.07888) and DiffSpot report 40–78% accuracy, and stitching two images into one hurt accuracy in 9 of 10 domains. **Continuity is done by describing each shot separately and comparing the descriptions, then re-checking with separate images.**
- One question per error type beats one catch-all prompt. Spotlight (arXiv 2511.18102) found 1.7× more errors that way. **Every category has its own specialist inspector.**

## Perception stack (all CPU, permissive licences)

| Need | Tool | Licence |
|---|---|---|
| Cuts, flash frames, freezes, flicker | Own adaptive detector on a full-fps thumbnail pass (same idea as PySceneDetect AdaptiveDetector) | — |
| Faces + identity | OpenCV Zoo YuNet + SFace (same-person cosine ≥ 0.363) | MIT / Apache-2.0 |
| Mouth motion | MediaPipe FaceLandmarker (inner-lip gap, `jawOpen`) | Apache-2.0 |
| Hands | MediaPipe HandLandmarker | Apache-2.0 |
| Speech + word timing | faster-whisper (CTranslate2 int8) | MIT |

Avoided on licence grounds:
- InsightFace model packs (non-commercial)
- Ultralytics YOLO (AGPL)
- Essentia (AGPL)

## Lip-sync proxy (THEval, arXiv 2511.04520)

- Mouth openness against the speech envelope is a usable lip-sync proxy: ρ = 0.40 with human ratings.
- "Silent lip stability", meaning the mouth moving during silences of 300 ms or more, scores ρ = 0.48.
- SyncNet's LSE metrics correlate poorly with human ratings (ρ = −0.16 to −0.27), so it was not used.
- ITU-R BT.1359 detectability: about 45 ms when audio leads, about 125 ms when it lags.

## Strategist craft rules (trade press: Emmy, Definition, InkTip, StudioBinder, Kapwing)

- Episodes run 60–120 s.
- **Hook:** a face, a line or a visible conflict in the first 3 s; the viewer knows who is involved and what is wrong by about 5 s.
- **Pacing:** a cut every 4–5 s; "if a shot changes nothing, trim it"; dead air of 1.5–2 s with no reaction or sound design drags.
- **Cliffhanger:** the last 3–5 s open a new question that has not already been answered, ending on a hard out rather than a trail-off.
- **Severity:** Prime Video's "Critical" breaks the viewing experience, against "Minor", which barely affects it. Netflix's "Blocker" makes content inconsumable, against "FYI", which needs no action.
  - We map this to **critical** (a viewer notices immediately, or it breaks story or immersion) and **minor** (an attentive viewer notices).

## Review UI patterns (Frame.io V4, Wipster, SyncSketch, Colorfront QC Player, Vidchecker)

- The player sits beside a list of notes sorted by timecode. Clicking a note seeks there.
- Timeline markers show severity by colour **and** shape.
- Each note shows its evidence frames, including A/B frames for continuity.
- Keyboard: J/K for previous/next note, Space to play.
- Avoid: reports without playback, and 9:16 video shown tiny in a 16:9 stage.
