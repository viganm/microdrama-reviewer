"""ffmpeg/ffprobe helpers: probing, browser proxy, audio track, raw frame streams."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

import cv2
import numpy as np

from .. import config

_T = ["-threads", str(config.FFMPEG_THREADS)]


@dataclass
class VideoInfo:
    duration: float
    width: int
    height: int
    fps: float
    nb_frames: int
    has_audio: bool
    codec: str

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def _run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, check=True, capture_output=True, **kw)


def probe(path: Path) -> VideoInfo:
    out = _run([
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_streams", "-show_format", str(path),
    ]).stdout
    meta = json.loads(out)
    v = next((s for s in meta["streams"] if s["codec_type"] == "video"), None)
    if v is None:
        raise ValueError("No video stream found in the uploaded file.")
    num, den = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").split("/")
    fps = float(num) / float(den) if float(den) else 30.0
    if fps <= 0 or fps > 240:
        fps = 30.0
    duration = float(meta["format"].get("duration") or v.get("duration") or 0)
    # Honour rotation metadata so phone footage is analysed upright.
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    if abs(rot) in (90, 270):
        w, h = h, w
    return VideoInfo(
        duration=duration,
        width=w,
        height=h,
        fps=fps,
        nb_frames=int(v.get("nb_frames") or round(duration * fps)),
        has_audio=any(s["codec_type"] == "audio" for s in meta["streams"]),
        codec=v.get("codec_name", "?"),
    )


def make_proxy(src: Path, dst: Path, info: VideoInfo) -> None:
    """H.264/AAC faststart copy for reliable, seekable playback in every browser. 720p is plenty for the
    player (analysis always reads the original), and keeps the server's disk small."""
    vf = "scale='min(720,iw)':-2" if info.width <= info.height else "scale=-2:'min(720,ih)'"
    cmd = [
        "ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", vf,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "25", "-pix_fmt", "yuv420p", *_T,
        "-g", "15",  # dense keyframes -> frame-accurate seeking from the issue list
        "-movflags", "+faststart",
    ]
    cmd += ["-c:a", "aac", "-b:a", "96k"] if info.has_audio else ["-an"]
    _run(cmd + [str(dst)])


def extract_audio(src: Path, dst: Path, sr: int = 16000) -> bool:
    try:
        _run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vn", "-ac", "1", "-ar", str(sr),
              "-c:a", "pcm_s16le", str(dst)])
        return True
    except subprocess.CalledProcessError:
        return False


def frame_stream(src: Path, fps: float | None, width: int, info: VideoInfo,
                 gray: bool = False) -> Iterator[tuple[int, np.ndarray]]:
    """Yield (index, frame) decoded by ffmpeg at a fixed rate and width (RGB or gray)."""
    height = int(round(info.height * width / info.width / 2) * 2)
    pix = "gray" if gray else "rgb24"
    ch = 1 if gray else 3
    vf = f"scale={width}:{height}:flags=area"
    if fps:
        vf = f"fps={fps}," + vf
    cmd = ["ffmpeg", "-v", "error", *_T, "-i", str(src), "-vf", vf, "-an", "-f", "rawvideo",
           "-pix_fmt", pix, *_T, "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=10**7)
    size = width * height * ch
    i = 0
    try:
        while True:
            buf = proc.stdout.read(size)
            if len(buf) < size:
                break
            arr = np.frombuffer(buf, np.uint8)
            yield i, (arr.reshape(height, width) if gray else arr.reshape(height, width, 3))
            i += 1
    finally:
        proc.stdout.close()
        proc.wait()


def extract_keyframes(src: Path, out_dir: Path, fps: float) -> list[Path]:
    """Full-resolution JPEG stills at a fixed rate. File k is at t = (k + 0.5) / fps."""
    out_dir.mkdir(parents=True, exist_ok=True)
    _run(["ffmpeg", "-y", "-v", "error", "-i", str(src), "-vf", f"fps={fps}", "-q:v", "3",
          str(out_dir / "%05d.jpg")])
    return sorted(out_dir.glob("*.jpg"))


def grab_frame(src: Path, t: float) -> np.ndarray | None:
    """Exact frame at time t (RGB, full resolution)."""
    try:
        out = _run(["ffmpeg", "-v", "error", "-ss", f"{max(t, 0):.3f}", "-i", str(src),
                    "-frames:v", "1", "-f", "image2pipe", "-vcodec", "png", "-"]).stdout
    except subprocess.CalledProcessError:
        return None
    img = cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_COLOR)
    return None if img is None else cv2.cvtColor(img, cv2.COLOR_BGR2RGB)


def grab_frames(src: Path, times: list[float]) -> dict[float, np.ndarray]:
    return {t: f for t in times if (f := grab_frame(src, t)) is not None}
