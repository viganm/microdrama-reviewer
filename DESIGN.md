---
name: Slate
description: First-pass review notes for vertical microdramas, laid out as a smart timecode slate.
colors:
  ground: "#101113"
  panel: "#15161a"
  raised: "#1b1d21"
  raised-2: "#22252a"
  rule: "rgb(236 234 226 / 0.11)"
  rule-strong: "rgb(236 234 226 / 0.22)"
  ink: "#eceae2"
  ink-2: "#b6b3aa"
  ink-3: "#8f8c84"
  led: "#ff4a3d"
  led-ink: "#ff6b5f"
  led-dim: "rgb(255 74 61 / 0.14)"
  amber: "#e3973a"
  led-window: "#0a0a0b"
  cat-character: "#d27ab6"
  cat-continuity: "#52b4c6"
  cat-visual: "#d6c152"
  cat-audio: "#79bd70"
  cat-story: "#8197e6"
typography:
  display:
    fontFamily: "Archivo Variable, Archivo, ui-sans-serif, system-ui, sans-serif"
    fontSize: "40px"
    fontWeight: 700
    lineHeight: 1.05
    letterSpacing: "-0.02em"
    fontVariation: "'wdth' 78"
  headline:
    fontFamily: "Archivo Variable, Archivo, ui-sans-serif, system-ui, sans-serif"
    fontSize: "28px"
    fontWeight: 700
    letterSpacing: "-0.01em"
    fontVariation: "'wdth' 80"
  title:
    fontFamily: "Archivo Variable, Archivo, ui-sans-serif, system-ui, sans-serif"
    fontSize: "17px"
    fontWeight: 700
    letterSpacing: "0.01em"
    fontFeature: "'tnum'"
    fontVariation: "'wdth' 82"
  body:
    fontFamily: "Archivo Variable, Archivo, ui-sans-serif, system-ui, sans-serif"
    fontSize: "14px"
    fontWeight: 400
    lineHeight: 1.45
    fontFeature: "'tnum'"
    fontVariation: "'wdth' 100"
  label:
    fontFamily: "Archivo Variable, Archivo, ui-sans-serif, system-ui, sans-serif"
    fontSize: "10.5px"
    fontWeight: 600
    letterSpacing: "0.09em"
    fontVariation: "'wdth' 72"
  led:
    fontFamily: "DSEG7, ui-monospace, monospace"
    fontSize: "19px"
    fontWeight: 700
    letterSpacing: "0.03em"
rounded:
  none: "0px"
  xs: "1px"
  sm: "2px"
spacing:
  xs: "6px"
  sm: "10px"
  md: "14px"
  lg: "24px"
  xl: "48px"
components:
  button:
    backgroundColor: "transparent"
    textColor: "{colors.ink}"
    rounded: "{rounded.sm}"
    padding: "0 14px"
    height: "36px"
  button-hover:
    backgroundColor: "{colors.raised-2}"
  button-primary:
    backgroundColor: "{colors.ink}"
    textColor: "{colors.ground}"
    rounded: "{rounded.sm}"
    padding: "0 14px"
    height: "36px"
  button-icon:
    width: "36px"
    height: "36px"
    rounded: "{rounded.sm}"
  chip:
    backgroundColor: "transparent"
    textColor: "{colors.ink-2}"
    rounded: "{rounded.xs}"
    padding: "0 9px"
    height: "26px"
  chip-pressed:
    backgroundColor: "{colors.raised-2}"
    textColor: "{colors.ink}"
  severity-critical:
    backgroundColor: "{colors.led}"
    textColor: "#160604"
    rounded: "{rounded.xs}"
    padding: "0 7px"
    height: "20px"
  severity-minor:
    backgroundColor: "transparent"
    textColor: "{colors.amber}"
    rounded: "{rounded.xs}"
    padding: "0 7px"
    height: "20px"
  tab:
    textColor: "{colors.ink-3}"
    typography: "{typography.label}"
    padding: "0 14px"
    height: "40px"
  tab-selected:
    backgroundColor: "{colors.raised}"
    textColor: "{colors.ink}"
  led-readout:
    backgroundColor: "{colors.led-window}"
    textColor: "{colors.led-ink}"
    typography: "{typography.led}"
    padding: "6px 9px 4px"
---

# Design System: Slate

## Overview

**Creative North Star: "The Smart Slate"**

The app is a timecode slate: matte black acrylic, chalk-white ink, ruled into cells by 1px hairlines, with a red LED counter. Every review note is a filled-in slate row (TC, severity, category, shot, then the note), and the timecode is the hero because the system computes it. Density is high and calm: small condensed field labels over larger values, tabular figures everywhere, no ornament that is not a slate, clapper, or registration device.

Depth is drawn with rules, never with shadow or glow. Colour is rationed into two separate vocabularies: the LED (red, with amber) speaks severity and "now"; the clapper stick's five muted chart colours speak category. The two never trade jobs.

**Key Characteristics:**
- Matte near-black ground, never pure black outside the video and LED windows.
- 1px hairline rules (11% and 22% chalk) form every cell, row and column.
- Archivo variable, with the width axis doing the hierarchy work.
- DSEG7 seven-segment digits only for running clocks.
- Radius 0 to 2px. No shadows, no glow, no gradients except the clapper stripe and skeleton shimmer.

## Colors

A dark, warm-neutral slate with one red LED voice, one amber, and five muted chart colours held strictly for category.

### Primary
- **Slate LED Red** (`led`): critical severity fill, playhead, registration marks, selected-marker and current-shot outline, the selected note's 1px left rule, the "now" line, upload progress, error dots, the LED mark strokes. `led-ink` is its lighter text form for timecodes and LED values on dark; `led-dim` is the 14% wash behind error lines and banners.

### Secondary
- **Tally Amber** (`amber`): minor severity (1px outline + amber text), running state (blinking dot, filled split-flap). Nothing else.

### Tertiary (category chart)
- **Character** (`cat-character`), **Continuity** (`cat-continuity`), **Visual** (`cat-visual`), **Audio** (`cat-audio`), **Story** (`cat-story`): only as 8 to 9px square swatches (chips, note category, flap), rail marker strokes, and 13% lane tints (`color-mix` with transparent). Never as text colour, never as a fill larger than a swatch.

### Neutral
- **Acrylic Ground** (`ground`): page and picture field.
- **Panel** (`panel`): header strip, notes column, slates, board.
- **Raised / Raised-2** (`raised`, `raised-2`): hover, then selected/pressed. Tonal steps replace elevation.
- **Rule / Rule-strong** (`rule`, `rule-strong`): inner cell hairlines vs outer frame and column edges.
- **Chalk Ink / Ink-2 / Ink-3** (`ink`, `ink-2`, `ink-3`): values and note text; secondary copy; labels, counts, captions.
- **LED Window** (`led-window`): the near-black backing of DSEG7 readouts. Video and image wells are `#000`.

### Named Rules
**The Two Vocabularies Rule.** Severity is LED red (critical) and amber (minor); category is the five chart colours. A category hue never signals severity and red never signals a category. On the rail, category sets a marker's stroke; severity sets only whether it is filled (critical) or hollow (minor).

**The Rationed LED Rule.** Red marks the critical, the selected and the current moment. If it appears as decoration, it is wrong.

## Typography

**Display / Body / Label Font:** Archivo Variable (fallback Archivo, ui-sans-serif, system-ui), width axis 62 to 100 via `@fontsource-variable/archivo/wdth.css`.
**LED Font:** DSEG7 Classic Bold (fallback ui-monospace).

**Character:** One grotesk, many widths: condensed caps print the slate's field labels, normal width carries reading text, and seven-segment digits glow on the clock.

### Hierarchy
- **Display** (700, 40px, 1.05, wdth 78; 32px under 900px): home headline only, balanced wrap.
- **Headline** (700, 28px, wdth 80): status-board title.
- **Value** (560 to 640, 15 to 22px, wdth 85 to 100): header strip cell values (15px/560), slate field values (18px/600), drop-zone line (22px/640, wdth 85).
- **Title / Note timecode** (700, 17px, wdth 82, `led-ink`, tabular): the hero of each note row.
- **Body** (400, 14px, 1.45, wdth 100; note description 14.5px): reading text; lede 16px at 54ch, empty states 44ch.
- **Small** (12.5 to 13.5px): secondary copy, tables, evidence reason; 11.5px for meta and shot refs.
- **Label** (600, 10.5px, 0.09em, uppercase, wdth 72, `ink-3`): slate field labels, table headers, "Checked". Section headings (13px/700/0.1em, wdth 72), tabs and severity tags (10.5 to 11px/700) share this condensed-caps form.

### Named Rules
**The Width Axis Rule.** Hierarchy moves along `wdth`, not just size: 100 for reading, 78 to 85 for headlines and values, 70 to 74 for caps labels, tags, chips, ticks and captions. Uppercase text is always condensed and tracked (0.06 to 0.14em).

**The LED Digits Rule.** DSEG7 is used only for a clock that runs: the transport readout (19px) and the board's elapsed clock (30px). Each sits in a `led-window` box with a 1px rule and an unlit ghost (`88:88` / `88:88.8` at 7% LED red) behind the digits. Static timecodes (note rows, rail, "now" line, evidence captions, script and sound tables) stay in Archivo, tabular, in `led-ink`.

**The Tabular Rule.** `font-variant-numeric: tabular-nums` is on at the body; every number aligns.

## Layout

- **Header strip:** 60px (`--header-h`), a row of ruled cells (label over value, 16px side padding); the episode cell grows (min 120px), values truncate at 34ch.
- **Review workspace:** full viewport height, grid `auto 76px minmax(420px, 560px)`, centred. The picture is a 9:16 (or source aspect) viewport at full available height, max `min(46vw, 620px)`, with a 58px transport under it; the 76px vertical rail; the notes column framed by `rule-strong` on both sides.
- **Home:** max 1180px, `1.25fr / 1fr` grid, 48px gap, 48/24/72px padding; single column under 1100px.
- **Status board:** max 1000px, 40/24/64px padding.
- **Rhythm:** 14px is the panel inset (rows, filters, panels); 6 to 12px inside cells; 24 to 48px between page regions. The notes list carries 40vh bottom padding so the last note can scroll to the playhead.
- **Under 900px:** the review stacks (picture 62vh, transport on `panel`, horizontal rail, notes column min 70vh). Strip cells wrap to a second row; tabs become a 3-column grid; slate fields drop to two; the keyboard legend hides. The JS breakpoint (`matchMedia (max-width: 900px)`) and CSS share the same value.

### The Rail
- Vertical: 26px ruler at left (minor ticks from 14px, major ticks from 6px at 40% chalk, labels 10.5px wdth 70), five 1fr category lanes from 30px to 8px from the right with 2px gaps, 10px end padding.
- A 1px 13% chalk detent crosses the lanes at every cut. Tick step is 5s, or 10s for episodes over 150s; every second tick is major and labelled.
- Markers: 9px squares, 1.5px category stroke on `ground` (minor) or category fill (critical); hover scale 1.35; selected gets a 2px LED outline at 2px offset and scale 1.25; filtered-out markers drop to 25%.
- Playhead: 1.5px LED line with a 7px LED triangle at its start. Hover shows a timecode flag on `raised-2`.
- Horizontal (under 900px): 64px tall, ruler along the bottom (16px), lanes become five rows, playhead vertical with a downward triangle, hover flag and end labels hidden.

## Elevation & Depth

Flat. There are no box-shadows and no glow anywhere. Depth is conveyed by tonal steps (`ground` < `panel` < `raised` < `raised-2`) and by rule weight (`rule` inside, `rule-strong` at frames). The only bevel is `kbd`, with a 2px bottom border.

**The Ruled Not Raised Rule.** Separate things with a hairline or a tonal step; never lift them.

## Shapes

Square and printed. Buttons and slates are 2px; chips and severity tags 1px; everything else (cells, panels, video, thumbnails, markers, swatches, scrollbar thumbs) 0. Recurring geometry from the slate world: the clapper's -55deg chalk/black stripe (14px bands), the ten-cell colour-chart stick (four greys, five categories, LED red), and L-shaped registration marks (14px, 2px LED; 10px on zoom thumbnails) at the corners of a located region.

## Components

### Buttons
- **Shape:** 2px corners, 36px tall, 14px side padding, 13px/600, 0.02em tracking, 16px icons with 8px gap.
- **Default:** transparent with `rule-strong` border; hover `raised-2` with a 36% chalk border; active `raised`; disabled 45% opacity.
- **Primary:** chalk fill, near-black text; hover pure white. One per view (start review).
- **Ghost:** borderless until hover. **Icon:** 36px square. Transport controls are ghost icons around one bordered play button.
- **Focus:** global 2px `ink` outline at 2px offset.

### Chips (filters)
- 26px, 1px corners, `rule` border, condensed caps 11px/600 wdth 74, count in `ink-3`.
- Pressed: `raised-2` fill, `rule-strong` border, `ink` text. Unpressed: `ink-3` text and the swatch at 35%. Severity chips (All, Critical) and category chips are split by a 1px separator.

### Severity tags
- 20px, 1px corners, 10.5px/700 caps, 0.1em, wdth 72. Critical: LED fill with dark text. Minor: 1px amber outline with amber text.

### Category label
- 9px square swatch in the category colour + condensed caps 11px/600 in `ink-2`. The text never takes the category colour.

### Ruled slate note (signature)
- Row 1 is a ruled cell strip, grid `104px auto 1fr auto` (96px first column under 900px), each cell 8px/12px with a 1px right rule: timecode (17px/700 `led-ink`) | severity tag | category label | shot reference (11.5px `ink-3`, right-aligned, "Shot 3 → 4").
- Below: the description at 14.5px/1.45 in `ink`, 10/14/12px padding.
- Selected: background `raised-2`, a 1px LED rule on the left edge, and the expansion: evidence frames 132px tall (zooms 132px square with registration marks), each captioned with its timecode and clicking to seek; a "Checked" label with the verification reason; meta (sources, confidence, end time) in 11.5px `ink-3`.
- Hover `raised`; 160ms background transition. A "now" line (1px LED at 70%, timecode tag in `led-ink`) sits between the notes either side of the playhead.

### Header strip
- Mark (clapper glyph in chalk with two LED lines + "SLATE" at 15px/760, 0.14em, wdth 70) in its own ruled cell, then field cells, then actions. The Critical count value takes `led-ink`.

### Tabs
- 40px, condensed caps 11px/700, `ink-3`, divided by `rule`; hover `ink-2` on `raised`; selected `ink` on `raised` with a 2px chalk underline.

### Status board
- Ruled table on `panel` with a `raised` header row of labels. State is a split-flap cell (82px min, `#0b0b0c`, condensed caps 11px/700 at 0.12em) that flips in 260ms on change: queued `ink-3`, running amber fill, done `ink`. An elapsed DSEG7 clock sits top right; a ruled ticker logs the last eight events.

### Drop slate (home)
- Clapper stripe, colour-chart stick, three ruled fields (Episode, Duration, Size; empty values in `ink-3`), a 280px drop area (hover/drag-over `raised`, drag-over adds a 1px dashed `ink-2` outline inset 12px), a 2px LED upload bar, a ruled footer holding the primary button. Errors are an LED-dim line with an icon.

### States
- **Loading:** skeleton blocks shimmer `raised` to `raised-2` over 1.4s linear.
- **Running:** amber 7px dot blinking in two steps over 1.2s; done dot `ink-3`; error dot LED.
- **Empty:** left-aligned, 16px `ink` heading over `ink-2` copy at 44ch, saying what to do next.
- **Partial failure:** LED-dim banner with an icon at the top of the notes.

### Motion
- Ease `cubic-bezier(0.22, 1, 0.36, 1)` (`--ease-out`). Hover and state colour: 140 to 160ms; drop zone and frame-box fade: 200ms; flap flip: 260ms; upload bar: 120ms linear. Selected notes scroll into view smoothly. `prefers-reduced-motion` collapses all animation and transition to 0.01ms.

## Do's and Don'ts

### Do:
- **Do** build every container from ruled cells: `rule` inside, `rule-strong` at the frame.
- **Do** put field labels in 10.5px condensed caps (wdth 72) above larger values.
- **Do** keep severity in LED red and amber and category in the five chart colours, as swatches only.
- **Do** reserve DSEG7 for running clocks, always in an LED window with an unlit `88` ghost.
- **Do** show static timecodes in Archivo tabular `led-ink`, and make each one seek the player.
- **Do** mark a located region with LED registration corners rather than a box.

### Don't:
- **Don't** add shadows, glows or blurs; depth is tone and rule.
- **Don't** exceed 2px radius.
- **Don't** colour text with a category hue or use red for anything that is not critical, selected or now.
- **Don't** use pure black for surfaces; `#000` is only for video and image wells.
- **Don't** set uppercase text at full width; condense and track it.
