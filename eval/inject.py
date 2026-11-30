"""Defect-injection benchmark.

Takes a real AI-generated episode and plants known problems at known timecodes, writing
the edited episode plus a ground-truth notes file. This gives an objective recall
measurement for the categories that can be manufactured faithfully, while we wait for
real strategist notes.

    python eval/inject.py examples/public/ep2_duke.mp4 --donor examples/public/ep4_mafia_don.mp4

Injected (each at a different, randomly chosen but reproducible shot):
  face_swap      character: one close-up replaced by a different actor's close-up
  volume_jump    audio: +11 dB on one dialogue shot
  dropout        audio: 1.1 s of silence in the middle of a spoken line
  lipsync        visual (lip-sync): one dialogue shot's audio delayed by 0.4 s
  flash          visual: 2 frames of an unrelated shot spliced mid-shot
  mirror         continuity: one shot horizontally flipped inside its scene
  grade          continuity: one shot graded to cold night light inside a day scene
  freeze         visual: picture frozen for 1 s mid-shot
"""
from __future__ import annotations

import argparse
import json
import random
import subprocess
import sys
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.pipeline import audio, faces, media, signals  # noqa: E402

W, H = 720, 1280  # benchmark renders at 720p to keep it quick


def pick_shots(shots, lines, rng, n_dialogue=3, n_any=4, min_gap=6.0):
    def has_speech(s):
        return any(l.start < s.end - 0.3 and l.end > s.start + 0.3 for l in lines)

    usable = [s for s in shots[1:-1] if s.duration >= 1.6]
    dlg = [s for s in usable if has_speech(s)]
    rng.shuffle(dlg)
    rng.shuffle(usable)
    chosen: list = []

    def ok(s):
        return all(abs(s.mid - c.mid) >= min_gap for c in chosen)

    picked_d = []
    for s in dlg:
        if len(picked_d) < n_dialogue and ok(s):
            picked_d.append(s)
            chosen.append(s)
    picked_a = []
    for s in usable:
        if len(picked_a) < n_any and ok(s) and s not in chosen:
            picked_a.append(s)
            chosen.append(s)
    return picked_d, picked_a


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("--donor", required=True)
    ap.add_argument("--out", default=str(ROOT / "eval" / "bench"))
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args()
    src, donor = Path(a.src), Path(a.donor)
    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(a.seed)

    info = media.probe(src)
    sig = signals.analyze(src, info)
    wav = out_dir / f"{src.stem}.src.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "2", "-ar", "48000", str(wav)], check=True)
    aud = audio.analyze(wav, info.duration)
    lines = aud.lines

    (v_jump, dropout_s, lip_s), (swap_s, flash_s, mirror_s, freeze_s) = pick_shots(sig.shots, lines, rng)

    # Face swap target: a clear, frontal close-up of the episode's main character.
    sfaces = faces.analyze(src, info, sig.shots)
    main_c = max(sfaces.clusters, key=lambda c: sum(len(sfaces.tracks[i].obs) for i in sfaces.clusters[c]))
    taken = {x.index for x in (v_jump, dropout_s, lip_s, flash_s, mirror_s, freeze_s)}
    cands = [t for t in sfaces.tracks if t.cluster == main_c and t.size > 0.18 and t.end - t.start >= 1.0
             and t.shot not in taken and 0 < t.shot < len(sig.shots) - 1
             and all(abs(sig.shots[t.shot].mid - sig.shots[k].mid) >= 5 for k in taken)]
    if cands:
        swap_s = sig.shots[max(cands, key=lambda t: t.size * (0.5 + np.mean([o.frontal for o in t.obs]))).shot]
    # Donor face: the biggest frontal face in the donor episode (a different actor).
    dinfo = media.probe(donor)
    dsig = signals.analyze(donor, dinfo)
    dfaces = faces.analyze(donor, dinfo, dsig.shots)
    best = max(dfaces.tracks, key=lambda t: t.size * (0.5 + np.mean([o.frontal for o in t.obs])))
    flash_src = dsig.shots[len(dsig.shots) // 2]
    import cv2
    det = cv2.FaceDetectorYN.create(str(ROOT / "backend/models/face_detection_yunet_2023mar.onnx"), "", (W, H), 0.6)
    dframe = media.grab_frame(donor, best.best().t)
    dframe = cv2.resize(dframe, (W, H))
    _, df = det.detect(cv2.cvtColor(dframe, cv2.COLOR_RGB2BGR))
    drow = max(df, key=lambda r: r[2] * r[3])
    dpts = drow[4:14].reshape(5, 2).astype(np.float32)
    dmask = np.zeros((H, W), np.uint8)
    cx, cy = drow[0] + drow[2] / 2, drow[1] + drow[3] * 0.55
    cv2.ellipse(dmask, (int(cx), int(cy)), (int(drow[2] * 0.40), int(drow[3] * 0.48)), 0, 0, 360, 255, -1)
    swap_state = {"M": None}

    def face_swap(frame):
        _, ff = det.detect(cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
        if ff is not None and len(ff):
            row = max(ff, key=lambda r: r[2] * r[3])
            M, _ = cv2.estimateAffinePartial2D(dpts, row[4:14].reshape(5, 2).astype(np.float32))
            if M is not None:
                swap_state["M"] = M
        M = swap_state["M"]
        if M is None:
            return frame
        warped = cv2.warpAffine(dframe, M, (W, H), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REFLECT)
        mask = cv2.warpAffine(dmask, M, (W, H))
        ys, xs = np.nonzero(mask)
        if len(xs) < 50:
            return frame
        center = (int((xs.min() + xs.max()) / 2), int((ys.min() + ys.max()) / 2))
        try:
            return cv2.seamlessClone(warped, frame, mask, center, cv2.NORMAL_CLONE)
        except cv2.error:
            return frame

    # Grade: pick a shot adjacent to the mirror shot's scene (any other usable shot).
    grade_s = next(s for s in sig.shots[2:-2] if s.duration >= 1.6 and all(
        abs(s.mid - x.mid) >= 6 for x in (v_jump, dropout_s, lip_s, swap_s, flash_s, mirror_s, freeze_s)))

    fps = info.fps
    gt = []

    def note(t, cat, sub, desc, sev):
        gt.append({"t": round(t, 2), "category": cat, "subtype": sub, "description": desc, "severity": sev})

    note(swap_s.start, "character", "face_swap",
         "The main character's face changes to a different person's face in this shot (same costume and hair).",
         "critical")
    flash_t = flash_s.start + flash_s.duration / 2
    note(flash_t, "visual", "flash_frame", "Two frames of an unrelated shot flash on screen mid-shot.", "minor")
    note(mirror_s.start, "continuity", "mirrored_shot",
         "The shot is mirrored: positions and screen direction flip against the surrounding shots.", "minor")
    note(grade_s.start, "continuity", "lighting_jump",
         "The lighting jumps to a cold night-time look for one shot inside the scene.", "critical")
    freeze_t = freeze_s.start + freeze_s.duration * 0.4
    note(freeze_t, "visual", "frozen_frame", "The picture freezes for about a second mid-shot.", "minor")
    note(v_jump.start, "audio", "volume_jump", "The audio level jumps up sharply for this shot.", "minor")
    words = [w for l in lines for w in l.words if dropout_s.start + 0.2 < w.start < dropout_s.end - 0.9]
    drop_t = words[0].start if words else dropout_s.start + 0.4
    note(drop_t, "audio", "dropout", "The dialogue cuts out for about a second mid-line.", "critical")
    note(lip_s.start, "visual", "lipsync", "Dialogue is out of sync with the lips in this shot (audio late).", "critical")

    # ---------------------------------------------------------------- audio
    y, sr = sf.read(str(wav), dtype="float32", always_2d=True)
    s = lambda t: int(round(t * sr))  # noqa: E731
    y[s(v_jump.start):s(v_jump.end)] *= 10 ** (11 / 20)
    y[s(drop_t):s(drop_t + 1.1)] = 0.0
    seg = y[s(lip_s.start - 0.4):s(lip_s.end - 0.4)].copy()
    y[s(lip_s.start):s(lip_s.start) + len(seg)] = seg
    y = np.clip(y, -1, 1)
    out_wav = out_dir / f"{src.stem}.inj.wav"
    sf.write(str(out_wav), y, sr)

    # ---------------------------------------------------------------- video
    def fr(t):
        return int(round(t * fps))

    swap_rng = range(fr(swap_s.start), fr(swap_s.end))
    flash_rng = range(fr(flash_t), fr(flash_t) + 2)
    mirror_rng = range(fr(mirror_s.start), fr(mirror_s.end))
    grade_rng = range(fr(grade_s.start), fr(grade_s.end))
    freeze_rng = range(fr(freeze_t), fr(freeze_t + 1.0))

    def donor_stream(start, dur):
        cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.3f}", "-t", f"{dur:.3f}", "-i", str(donor),
               "-vf", f"fps={fps},scale={W}:{H}", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"]
        p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        last = None
        while True:
            b = p.stdout.read(W * H * 3)
            if len(b) < W * H * 3:
                break
            last = np.frombuffer(b, np.uint8).reshape(H, W, 3)
            yield last
        while True:  # hold the last frame if the donor shot is shorter
            yield last

    flash_frames = donor_stream(flash_src.start + 0.2, 0.5)
    out_mp4 = out_dir / f"{src.stem}.inj.mp4"
    enc = subprocess.Popen(
        ["ffmpeg", "-y", "-v", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", f"{fps}",
         "-i", "-", "-i", str(out_wav), "-map", "0:v", "-map", "1:a", "-c:v", "libx264", "-preset", "veryfast",
         "-crf", "20", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-shortest", str(out_mp4)],
        stdin=subprocess.PIPE)
    frozen = None
    for i, f in media.frame_stream(src, None, W, info):
        f = f.copy() if f.shape[:2] == (H, W) else np.ascontiguousarray(
            __import__("cv2").resize(f, (W, H)))
        if i in swap_rng:
            f = face_swap(np.ascontiguousarray(f))
        if i in flash_rng:
            f = next(flash_frames).copy()
        if i in mirror_rng:
            f = f[:, ::-1].copy()
        if i in grade_rng:
            g = f.astype(np.float32)
            g = g * np.array([0.45, 0.62, 1.05]) * 0.75 + np.array([0, 4, 18])
            f = np.clip(g, 0, 255).astype(np.uint8)
        if i in freeze_rng:
            if frozen is None:
                frozen = f.copy()
            f = frozen
        enc.stdin.write(f.tobytes())
    enc.stdin.close()
    enc.wait()
    out_wav.unlink(missing_ok=True)
    wav.unlink(missing_ok=True)

    gt.sort(key=lambda g: g["t"])
    gt_path = out_dir / f"{src.stem}.inj.json"
    gt_path.write_text(json.dumps({"video": out_mp4.name, "source": src.name, "donor": donor.name,
                                   "notes": gt}, indent=1))
    print(f"wrote {out_mp4} and {gt_path}")
    for g in gt:
        print(f"  {g['t']:6.2f}s  {g['category']:11s} {g['subtype']:14s} {g['description']}")


if __name__ == "__main__":
    main()
