"""Prosody per dialogue line, so a model that cannot hear can still judge delivery.

Strategists write notes like "speaks like AI, no pauses", "voice too positive", "too fast,
not clear what she is saying", "VO needs to be louder". Those are audible properties we can
measure: pitch movement (YIN pitch tracker, de Cheveigné & Kawahara 2002, implemented here
in numpy), speaking rate, pauses, and level relative to the rest of the episode.
"""
from __future__ import annotations

import re

import numpy as np

from .audio import AudioReport

SR = 16000
WIN = 640          # 40 ms
HOP = 160          # 10 ms
FMIN, FMAX = 70.0, 450.0


def yin(y: np.ndarray, threshold: float = 0.15) -> np.ndarray:
    """F0 per 10 ms frame (0 = unvoiced)."""
    tau_min, tau_max = int(SR / FMAX), int(SR / FMIN)
    n = 1 + max(0, (len(y) - WIN - tau_max) // HOP)
    if n <= 0:
        return np.zeros(0)
    idx = np.arange(WIN + tau_max)[None, :] + HOP * np.arange(n)[:, None]
    frames = y[idx].astype(np.float64)
    energy = np.sqrt(np.mean(frames[:, :WIN] ** 2, axis=1))
    # difference function via FFT autocorrelation: d(t) = r0(0) + rt(0) - 2 r(t)
    size = 1 << int(np.ceil(np.log2(WIN + tau_max)))
    F = np.fft.rfft(frames, size, axis=1)
    W_ = np.fft.rfft(frames[:, :WIN], size, axis=1)
    r = np.fft.irfft(F * np.conj(W_), size, axis=1)[:, :tau_max + 1]
    sq = np.cumsum(frames ** 2, axis=1)
    e0 = sq[:, WIN - 1][:, None]
    taus = np.arange(tau_max + 1)
    et = sq[:, WIN - 1 + taus] - np.concatenate([np.zeros((n, 1)), sq[:, taus[1:] - 1]], axis=1)
    d = e0 + et - 2 * r
    d[:, 0] = 0
    cmnd = np.ones_like(d)
    cs = np.cumsum(d[:, 1:], axis=1)
    cmnd[:, 1:] = d[:, 1:] * np.arange(1, tau_max + 1)[None, :] / np.maximum(cs, 1e-9)
    f0 = np.zeros(n)
    loud = energy > max(1e-4, np.percentile(energy, 30) * 0.5)
    for i in np.flatnonzero(loud):
        c = cmnd[i, tau_min:]
        below = np.flatnonzero(c < threshold)
        if not len(below):
            continue
        t = below[0]
        while t + 1 < len(c) and c[t + 1] < c[t]:
            t += 1
        tt = t + tau_min
        if 1 <= tt < tau_max:  # parabolic interpolation
            a, b, cc = cmnd[i, tt - 1], cmnd[i, tt], cmnd[i, tt + 1]
            den = a - 2 * b + cc
            tt = tt + 0.5 * (a - cc) / den if abs(den) > 1e-9 else tt
        f0[i] = SR / tt
    return f0


def _syllables(text: str) -> int:
    n = 0
    for w in re.findall(r"[a-zA-Z']+", text.lower()):
        n += max(1, len(re.findall(r"[aeiouy]+", w)) - (1 if w.endswith("e") and len(w) > 2 else 0))
    return n


def lines(rep: AudioReport) -> list[dict]:
    y = getattr(rep, "y16", None)
    if y is None or not rep.lines:
        return []
    out = []
    levels = np.array([ln.level_db for ln in rep.lines])
    med_level = float(np.median(levels))
    for k, ln in enumerate(rep.lines):
        a, b = int(ln.start * SR), int(ln.end * SR) + WIN
        seg = y[a:b]
        f0 = yin(seg) if len(seg) > WIN * 3 else np.zeros(0)
        v = f0[f0 > 0]
        st = 12 * np.log2(v / np.median(v)) if len(v) > 5 else np.zeros(0)
        dur = max(0.1, ln.end - ln.start)
        gaps = [w2.start - w1.end for w1, w2 in zip(ln.words, ln.words[1:])]
        pauses = sum(g > 0.25 for g in gaps)
        wd = np.array([w.end - w.start for w in ln.words]) if ln.words else np.zeros(0)
        bed = rep.level(ln.start, ln.end, 15)
        out.append({
            "line": k, "start": round(ln.start, 2), "end": round(ln.end, 2), "text": ln.text.strip(),
            "f0_hz": round(float(np.median(v)), 0) if len(v) else None,
            "pitch_range_st": round(float(np.percentile(st, 90) - np.percentile(st, 10)), 1) if len(st) else None,
            "pitch_sd_st": round(float(np.std(st)), 2) if len(st) else None,
            "syll_per_s": round(_syllables(ln.text) / dur, 1),
            "pauses": int(pauses),
            "rhythm_cv": round(float(np.std(wd) / (np.mean(wd) + 1e-9)), 2) if len(wd) > 2 else None,
            "level_vs_median_db": round(ln.level_db - med_level, 1),
            "speech_over_bed_db": round(ln.level_db - bed, 1),
        })
    return out
