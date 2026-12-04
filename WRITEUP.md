# Slate: approach and results

## Approach

Slate does not send the video to a model. It measures the episode first, then asks Claude narrow questions about that evidence. **Timecodes come from frames, shot cuts and word timings, never from the model.**

1. **Perceive** on CPU, with no model calls: shot cuts, flash frames and freezes; face identities and mouth opening; every word with its timing; each line's pitch, pace, pauses and level against the music.
2. **Recognise the series** from its faces against a library of series bibles and cast images (4 of 4 examples). This gives names, the intended look and playing, and earlier episodes' looks.
3. **Director's pass**, the main source of recall. Strategists rarely write about glitches. They ask whether a shot is clear, needed, the right length and framed for the emotion, and whether the line lands. Opus reads the episode six shots at a time, with stills, a shot log, the transcript and the series brief, and writes notes in that voice.
4. **Specialist checks**: characters against reference images, continuity, AI artifacts on zoomed hands and faces, delivery from measured prosody, subtitles against speech, audio, story arc, lip-sync.
5. **Second look and edit.** Visual claims are checked again on high-resolution frames. Slate keeps one note per shot, merges duplicates and grades severity.
6. **Cuts.** A new cut is matched to its earlier review by dialogue; earlier notes are marked fixed, still there, or cut.

## What didn't work

- **Building for glitches first.** On defects I had planted, the first version found 62%, against 25% for one prompt. On the strategists' notes it found 7%, so I rebuilt it around the director's pass.
- **Thinning the notes.** Prompting for fewer notes still left 65–105 per episode. A severity threshold kept 40% recall on development cuts but 18% on held-out ones. One note per shot holds on both.
- **Signal detectors on edited cuts.** Short freezes, dips to black and room-tone jumps are usually deliberate there, so Slate drops them.
- **Sonnet as director.** It is about $0.70 cheaper per review, but it found 6 strategist notes where Opus found 8 on the same cuts.

## Results on the studio's examples

12 cuts, 143 strategist notes. I tuned on 4 cuts and held out 8. A note counts as found when an LLM matcher judges one of Slate's to be the same problem within ±3 s. The shipped version was measured on the 4 held-out cuts that carry 45 of the 55 held-out notes.

| Strategist notes found | Development, 4 cuts | Held-out, 8 cuts | Held-out, 4 largest |
|---|---|---|---|
| One prompt over frames and transcript | 3% | 7% | 9% (4/45) |
| Director's pass, before one-per-shot | 38% | 33% | 36% (16/45), 81 notes/episode |
| **Slate as shipped** | | | **33% (15/45), 64 notes/episode** |

**Timecodes.** Every note sits on an exact frame or the start of a shot. For matched notes, the median gap to the strategist's mark is 2.1 s.

**False positives.** Slate writes about 64 notes per episode, 29 of them critical, where the strategists wrote 7–16. An unmatched note isn't necessarily false, because strategists also skip things between cuts. I checked 6 random unmatched notes against their frames, and all 6 describe what is on screen. One shows garbled text on an insert, another a costume detail that contradicts the bible. Whether each is worth fixing is taste. **Note volume is the main weakness.** The Critical filter gives the short list.

**Cost and speed.** A fresh review of a 2:46 episode on the live server cost $2.73 and took 3 min 12 s. Across the examples, a review costs $1.60–4 depending on the number of shots. Haiku writes the shot log, Sonnet checks single frames, and Opus is used only for judgement calls.

## What it still misses

Of the 30 strategist notes missed on these cuts, 6 are about clarity at moments Slate didn't flag. 5 rewrite a line: Slate flags unclear lines but rarely writes the new one. 4 are about the emotion in a reading, and prosody measures pace and pitch, not intent. 4 compare with earlier episodes, and series memory keeps looks, not performances. 2 ask for a shot that isn't there. The other 9 are kinds Slate catches elsewhere, such as an unnecessary shot, a lighting jump or a logic slip.
