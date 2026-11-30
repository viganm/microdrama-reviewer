# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Stack

React + Vite + TypeScript frontend, built to static files and served by the same FastAPI (Python) server that runs the video-analysis pipeline. Single Docker container deployed on Railway. Confirmed by the user.

## Users

Content strategists at a studio that produces AI-generated vertical microdramas (1–2 minute episodes, 9:16, built from AI-generated shots). Before an episode is released, a strategist watches the cut and writes timecoded notes on what needs to change. This tool gives them the first pass of those notes. Secondary audience: the studio's hiring team, who will upload unseen episodes and compare the output with their own strategist's notes.

## Product Purpose

Upload an episode (video file only), have the AI review it, and inspect the result: a list of issues, each with a timecode, a category, a one-sentence description and a severity (critical or minor), shown next to the video. Selecting an issue seeks the player to that moment. Success means the notes match what an experienced strategist would write: high recall, few false positives, accurate timecodes, at low cost and latency.

## Positioning

The tool does not "send the video to a vision model with a prompt" (the studio's current approach, which finds about 20% of the issues). It turns the episode into evidence first, then uses specialist Claude inspectors on that evidence, and gives every suspected problem a second look before it becomes a note. The evidence is shot boundaries, face-identity clusters per character, mouth-motion and speech timing, loudness, zoomed hand and face crops, and a script-supervisor log of every shot. The interface can show what the system perceived and the evidence behind each note.

## Operating Context

- Strategists review many episodes. They scan notes, jump the player to each one, confirm by eye and pass notes to editors.
- Episodes are short (60–120 s) and vertical. Notes reference timecodes and shots.
- Categories come from the brief: character consistency, continuity, visual defects (including lip-sync and garbled text), audio, story.
- User accounts, versioning and note editing are out of scope.

## Capabilities and Constraints

- Upload: one video file; nothing else is provided with it.
- Review runs asynchronously, takes about 2–4 minutes and shows live stage progress.
- Inspect: the issue list sits next to the player; clicking an issue seeks to its timecode; timeline markers; evidence frames per issue.
- Interface polish is not scored by the studio, but the application must work reliably when they open the link.
- Models: Anthropic Claude only (no video/audio-native model available). Audio is perceived through local DSP and Whisper.

## Evidence on Hand

- Five public AI-made vertical drama excerpts for local testing (`examples/public/`, not committed).
- No real strategist notes yet. The studio's three example episodes have not been received; accuracy figures must not be invented.

## Product Principles

1. Accuracy over volume: every note must be worth an editor's time; false positives cost trust.
2. Show the evidence: each note carries the frames or measurements that justify it.
3. Timecodes are computed, not guessed.
4. Fast to scan, fast to verify: keyboard and click-to-seek first.
