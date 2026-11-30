"""Audio perception: transcript with word timing, loudness envelope, edit-point discontinuities.

Claude cannot hear, so everything audible is turned into numbers and text here:
  * faster-whisper (CTranslate2, int8 on CPU) -> words with start/end and confidence
  * 50 ms RMS envelope -> dialogue level per line, level jumps across cuts,
    drop-outs, clipped peaks, sound that stops dead on an edit
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import soundfile as sf

from .. import config
from .signals import Shot

_whisper_lock = threading.Lock()
_whisper = None

HOP = 0.05  # seconds per envelope bin


def _model():
    global _whisper
    with _whisper_lock:
        if _whisper is None:
            from faster_whisper import WhisperModel
            _whisper = WhisperModel(config.WHISPER_MODEL, device="cpu", compute_type="int8",
                                    cpu_threads=config.WHISPER_THREADS)
    return _whisper


@dataclass
class Word:
    start: float
    end: float
    text: str
    prob: float
    level_db: float = -99.0


@dataclass
class Line:
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)
    level_db: float = -99.0
    no_speech_prob: float = 0.0

    def to_dict(self) -> dict:
        return {"start": round(self.start, 2), "end": round(self.end, 2), "text": self.text.strip(),
                "level_db": round(self.level_db, 1)}


@dataclass
class AudioReport:
    present: bool
    duration: float
    env_db: np.ndarray                      # RMS dBFS per HOP
    lines: list[Line] = field(default_factory=list)
    language: str = "en"
    integrated_db: float = -99.0
    peak_dbfs: float = -99.0
    events: list[dict] = field(default_factory=list)

    def words(self) -> list[Word]:
        return [w for ln in self.lines for w in ln.words]

    def speech_mask(self, fps: float, n: int) -> np.ndarray:
        m = np.zeros(n, bool)
        for w in self.words():
            a, b = int(w.start * fps), int(np.ceil(w.end * fps))
            m[max(0, a):min(n, b)] = True
        return m

    def level(self, t0: float, t1: float, pct: float = 90) -> float:
        a, b = int(max(0, t0) / HOP), int(max(0, t1) / HOP)
        seg = self.env_db[a:max(a + 1, b)]
        return float(np.percentile(seg, pct)) if len(seg) else -99.0

    def transcript_text(self) -> str:
        return "\n".join(f"[{_tc(ln.start)}–{_tc(ln.end)}] {ln.text.strip()}" for ln in self.lines)


def _tc(t: float) -> str:
    return f"{int(t // 60)}:{t % 60:05.2f}"


def load(wav: Path) -> tuple[np.ndarray, int]:
    y, sr = sf.read(str(wav), dtype="float32", always_2d=False)
    if y.ndim > 1:
        y = y.mean(axis=1)
    return y, sr


def _resample(y: np.ndarray, sr: int, target: int) -> np.ndarray:
    from scipy.signal import resample_poly
    g = np.gcd(sr, target)
    return resample_poly(y, target // g, sr // g).astype(np.float32)


def envelope(y: np.ndarray, sr: int) -> np.ndarray:
    hop = int(sr * HOP)
    n = len(y) // hop
    if n == 0:
        return np.full(1, -99.0)
    frames = y[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
    return 20 * np.log10(rms + 1e-9)


def transcribe(y16k: np.ndarray) -> tuple[list[Line], str]:
    model = _model()
    segments, info = model.transcribe(
        y16k.astype(np.float32), word_timestamps=True, vad_filter=True, beam_size=3,
        vad_parameters={"min_silence_duration_ms": 300},
        condition_on_previous_text=False)
    lines: list[Line] = []
    for s in segments:
        words = [Word(w.start, w.end, w.word.strip(), w.probability) for w in (s.words or [])]
        if not words:
            continue
        lines.append(Line(start=words[0].start, end=words[-1].end, text=s.text, words=words,
                          no_speech_prob=s.no_speech_prob))
    return lines, info.language


def analyze(wav: Path | None, duration: float) -> AudioReport:
    """Transcript + envelope. Edit-point events need the shot list and are added by add_events()."""
    if wav is None or not wav.exists():
        return AudioReport(present=False, duration=duration, env_db=np.full(1, -99.0),
                           events=[{"kind": "no_audio", "t": 0.0, "end": duration,
                                    "detail": "the file has no audio track"}])
    y, sr = load(wav)
    env = envelope(y, sr)
    rep = AudioReport(present=True, duration=duration, env_db=env)
    rep.peak_dbfs = float(20 * np.log10(np.max(np.abs(y)) + 1e-9))
    active = env[env > -50]
    rep.integrated_db = float(10 * np.log10(np.mean(10 ** (active / 10)))) if len(active) else -99.0
    y16 = y if sr == 16000 else _resample(y, sr, 16000)
    rep.lines, rep.language = transcribe(y16)
    rep.lines = _gap_fill(rep, y16, rep.lines, rep.language)
    rep.y16 = y16
    for ln in rep.lines:
        for w in ln.words:
            w.level_db = rep.level(w.start, w.end, 90)
        lv = [w.level_db for w in ln.words if w.end - w.start > 0.08]
        ln.level_db = float(np.median(lv)) if lv else rep.level(ln.start, ln.end)
    rep._y, rep._sr = y, sr  # kept for add_events
    return rep


def _gap_fill(rep: AudioReport, y16: np.ndarray, lines: list[Line], language: str | None = None) -> list[Line]:
    """Whisper's VAD drops quiet voices under music (a child's line, a whisper). Re-listen to
    every stretch that has sound but no words, without the VAD. All gaps are stitched into one
    clip (separated by silence) and transcribed in a single pass, then mapped back in time."""
    words = sorted((w for ln in lines for w in ln.words), key=lambda w: w.start)
    gaps, prev = [], 0.0
    for w in words + [Word(rep.duration, rep.duration, "", 1.0)]:
        if w.start - prev >= 1.0 and rep.level(prev, w.start, 50) >= -42:
            gaps.append((max(0.0, prev - 0.1), min(rep.duration, w.start + 0.1)))
        prev = max(prev, w.end)
    if not gaps:
        return lines
    sil = np.zeros(int(16000 * 0.8), np.float32)
    pieces, table, cur = [], [], 0.0
    for a, b in gaps:
        seg = y16[int(a * 16000):int(b * 16000)].astype(np.float32)
        table.append((cur, cur + len(seg) / 16000, a))
        pieces += [seg, sil]
        cur += (len(seg) + len(sil)) / 16000
    clip = np.concatenate(pieces)

    def to_orig(c: float) -> float | None:
        for c0, c1, a in table:
            if c0 - 0.05 <= c <= c1 + 0.05:
                return a + max(0.0, c - c0)
        return None

    segs, _ = _model().transcribe(clip, word_timestamps=True, vad_filter=False, beam_size=3,
                                  condition_on_previous_text=False, language=language)
    added: list[Line] = []
    for s_ in segs:
        if s_.no_speech_prob > 0.7 or s_.avg_logprob < -1.1 or s_.compression_ratio > 2.4:
            continue
        ws = []
        for w in s_.words or []:
            t0, t1 = to_orig(w.start), to_orig(w.end)
            if t0 is None or t1 is None or w.probability < 0.45:
                continue
            ws.append(Word(t0, max(t0 + 0.05, t1), w.word.strip(), w.probability))
        if not ws or sum(c.isalpha() for c in "".join(w.text for w in ws)) < 2:
            continue
        # split back into lines wherever the words jump across stitched gaps
        run = [ws[0]]
        for w in ws[1:] + [None]:
            if w is not None and w.start - run[-1].end < 0.8:
                run.append(w)
                continue
            added.append(Line(start=run[0].start, end=run[-1].end, text=" ".join(x.text for x in run), words=run,
                              no_speech_prob=s_.no_speech_prob))
            if w is not None:
                run = [w]
    return sorted(lines + added, key=lambda l: l.start)


def heard_text(rep: AudioReport, t0: float, t1: float) -> str:
    """Targeted re-listen (no VAD) to confirm or refute 'nobody speaks here'."""
    y16 = getattr(rep, "y16", None)
    if y16 is None:
        return ""
    seg = y16[int(max(0.0, t0) * 16000):int(min(rep.duration, t1) * 16000)]
    if len(seg) < 8000:
        return ""
    segs, _ = _model().transcribe(seg.astype(np.float32), vad_filter=False, beam_size=3,
                                  condition_on_previous_text=False, language=rep.language or None)
    return " ".join(s.text.strip() for s in segs if s.no_speech_prob < 0.7 and s.avg_logprob > -1.2)


def add_events(rep: AudioReport, shots: list[Shot]) -> None:
    if not rep.present:
        return
    rep.events = _events(rep, rep._y, rep._sr, shots)
    del rep._y


def _events(rep: AudioReport, y: np.ndarray, sr: int, shots: list[Shot]) -> list[dict]:
    ev: list[dict] = []
    env = rep.env_db
    dur = rep.duration

    # 1. Digital silence / drop-outs in the middle of the episode.
    silent = env < -60
    i = 0
    while i < len(silent):
        if silent[i]:
            j = i
            while j < len(silent) and silent[j]:
                j += 1
            t0, t1 = i * HOP, j * HOP
            if t1 - t0 >= 0.45 and t0 > 0.5 and t1 < dur - 0.5:
                ev.append({"kind": "audio_dropout", "t": t0, "end": t1,
                           "detail": f"{t1 - t0:.1f}s of near-silence (below -60 dBFS)"})
            i = j
        else:
            i += 1

    # 2. Clipping.
    clip = np.abs(y) > 0.995
    if clip.sum() > sr * 0.01:
        idx = np.flatnonzero(clip)
        ev.append({"kind": "clipping", "t": idx[0] / sr, "end": idx[-1] / sr,
                   "detail": f"{clip.sum()} clipped samples (peak {rep.peak_dbfs:.1f} dBFS)"})

    # 3. Level jumps across cuts: compare the bed (20th pct) and the foreground (90th pct)
    #    in the half-second either side of each edit.
    words = rep.words()
    for s in shots[1:]:
        c = s.start
        pre_bed, post_bed = rep.level(c - 0.5, c - 0.03, 20), rep.level(c + 0.03, c + 0.5, 20)
        pre_fg, post_fg = rep.level(c - 0.5, c - 0.03, 90), rep.level(c + 0.03, c + 0.5, 90)
        if max(pre_bed, post_bed) > -55 and abs(post_bed - pre_bed) >= 12:
            ev.append({"kind": "bed_jump", "t": c, "end": c, "delta_db": round(post_bed - pre_bed, 1),
                       "detail": f"background level changes {post_bed - pre_bed:+.0f} dB exactly on the cut"})
        # Sound stops dead on the edit (energy high just before, ~nothing just after).
        a = int(c / HOP)
        if 2 <= a < len(env) - 2:
            before, after = env[a - 2:a].mean(), env[a:a + 2].mean()
            if before > -30 and before - after > 25:
                ev.append({"kind": "hard_audio_cut", "t": c, "end": c, "delta_db": round(after - before, 1),
                           "detail": f"audio drops {before - after:.0f} dB in 100 ms on the cut"})
        # A word straddling the cut gets clipped by the edit.
        for w in words:
            if w.start < c - 0.06 and w.end > c + 0.06 and w.end - w.start < 1.2:
                ev.append({"kind": "word_across_cut", "t": c, "end": c, "word": w.text,
                           "detail": f"the word '{w.text}' is spoken across the edit"})
                break
        _ = pre_fg, post_fg

    # 4. Dialogue level consistency: lines far from the episode's typical dialogue level.
    levels = np.array([ln.level_db for ln in rep.lines if len(ln.words) >= 2])
    if len(levels) >= 4:
        med = float(np.median(levels))
        for k, ln in enumerate(rep.lines):
            if len(ln.words) < 2:
                continue
            d = ln.level_db - med
            if abs(d) >= 8:
                ev.append({"kind": "line_level", "t": ln.start, "end": ln.end, "delta_db": round(d, 1),
                           "detail": f"line is {abs(d):.0f} dB {'louder' if d > 0 else 'quieter'} than the rest of the dialogue",
                           "text": ln.text.strip()})
        # Consecutive lines with a big jump (same exchange, different mix).
        for a, b in zip(rep.lines, rep.lines[1:]):
            if b.start - a.end < 1.5 and len(a.words) >= 2 and len(b.words) >= 2:
                d = b.level_db - a.level_db
                if abs(d) >= 7:
                    ev.append({"kind": "line_jump", "t": b.start, "end": b.end, "delta_db": round(d, 1),
                               "detail": f"dialogue level jumps {d:+.0f} dB from the previous line",
                               "text": b.text.strip()})

    # 5. Ending: does the soundtrack stop dead on the last frame?
    tail = env[-4:] if len(env) >= 4 else env
    if len(tail) and tail.mean() > -28:
        ev.append({"kind": "abrupt_end", "t": max(0.0, dur - 0.5), "end": dur,
                   "detail": "the soundtrack is still loud on the final frame (no tail or fade)"})
    return ev
