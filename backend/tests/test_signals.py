from app.pipeline import media, signals

from .conftest import textured, write_video


def test_cuts_and_aba_flash(tmp):
    fps = 30
    frames = [textured((180, 60, 40), seed=1, t=i) for i in range(45)]        # shot A, 1.5 s
    frames += [textured((30, 70, 200), seed=2, t=i) for i in range(2)]         # 2-frame flash B
    frames += [textured((180, 60, 40), seed=1, t=47 + i) for i in range(45)]   # back to A
    frames += [textured((40, 170, 60), seed=3, t=i) for i in range(45)]        # hard cut to C
    p = write_video(tmp / "v.mp4", frames, fps)
    info = media.probe(p)
    rep = signals.analyze(p, info)
    flashes = [e for e in rep.events if e["kind"] == "flash_frame" and e.get("aba")]
    assert len(flashes) == 1 and abs(flashes[0]["t"] - 45 / fps) < 0.05
    # the flash is absorbed: only the real cut to C remains, so two shots
    assert len(rep.shots) == 2
    assert abs(rep.shots[1].start - 92 / fps) < 0.05


def test_freeze_inside_motion(tmp):
    fps = 30
    moving = [textured((120, 120, 120), seed=4, t=i) for i in range(30)]
    held = [moving[-1]] * 50
    p = write_video(tmp / "f.mp4", moving + held + [textured((120, 120, 120), seed=4, t=80 + i) for i in range(30)], fps)
    rep = signals.analyze(p, media.probe(p))
    fz = [e for e in rep.events if e["kind"] == "freeze"]
    assert fz and fz[0]["inside_motion"] and 1.4 < fz[0]["end"] - fz[0]["t"] < 1.9


def test_probe_rejects_non_video(tmp):
    bad = tmp / "notes.mp4"
    bad.write_text("not a video")
    try:
        media.probe(bad)
    except Exception:
        return
    raise AssertionError("probe accepted a non-video file")
