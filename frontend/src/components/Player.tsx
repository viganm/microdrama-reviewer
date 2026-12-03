import { ChevronLeft, ChevronRight, Pause, Play, SkipBack, SkipForward, Volume2, VolumeX } from "lucide-react";
import type { RefObject } from "react";
import type { Issue } from "../api";
import { tc } from "../time";

interface Props {
  src: string;
  videoRef: RefObject<HTMLVideoElement | null>;
  aspect: number;
  fps: number;
  t: number;
  dur: number;
  playing: boolean;
  muted: boolean;
  rate: number;
  selected: Issue | null;
  onToggle: () => void;
  onStep: (frames: number) => void;
  onPrev: () => void;
  onNext: () => void;
  onMute: () => void;
  onRate: () => void;
}

export default function Player(p: Props) {
  const box = p.selected?.box;
  const showBox = !!box && Math.abs(p.t - (p.selected?.t ?? 0)) < 0.7;
  return (
    <div className="picture">
      <div className={`viewport${p.aspect > 1 ? " landscape" : ""}`} style={{ ["--ar" as string]: `${p.aspect}` }}>
        <video
          ref={p.videoRef}
          src={p.src}
          preload="auto"
          playsInline
          muted={p.muted}
          onClick={p.onToggle}
          aria-label="Episode video"
        />
        {box && (
          <div
            className="frame-box"
            style={{
              left: `${box[0] * 100}%`,
              top: `${box[1] * 100}%`,
              width: `${box[2] * 100}%`,
              height: `${box[3] * 100}%`,
              opacity: showBox ? 1 : 0,
            }}
            aria-hidden="true"
          >
            <span className="reg tl" />
            <span className="reg tr" />
            <span className="reg bl" />
            <span className="reg br" />
            <span className="tag">{tc(p.selected?.t ?? 0)}</span>
          </div>
        )}
      </div>
      <div className="transport">
        <button className="btn icon ghost" onClick={p.onPrev} aria-label="Previous note" title="Previous note (↑)">
          <SkipBack aria-hidden="true" />
        </button>
        <button className="btn icon" onClick={p.onToggle} aria-label={p.playing ? "Pause" : "Play"} title="Play / pause (Space)">
          {p.playing ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
        </button>
        <button className="btn icon ghost" onClick={p.onNext} aria-label="Next note" title="Next note (↓)">
          <SkipForward aria-hidden="true" />
        </button>
        <span className="readout tnum" aria-label="Current timecode">
          {tc(p.t)}
        </span>
        <span className="total tnum">
          / {tc(p.dur)}
          <span className="ff">F{String(Math.floor((p.t % 1) * p.fps)).padStart(2, "0")}</span>
        </span>
        <span className="spacer" />
        <button className="btn icon ghost" onClick={() => p.onStep(-1)} aria-label="Back one frame" title="Back one frame (←)">
          <ChevronLeft aria-hidden="true" />
        </button>
        <button className="btn icon ghost" onClick={() => p.onStep(1)} aria-label="Forward one frame" title="Forward one frame (→)">
          <ChevronRight aria-hidden="true" />
        </button>
        <button className="btn ghost speed tnum" onClick={p.onRate} aria-label="Playback speed" title="Playback speed">
          {p.rate}×
        </button>
        <button className="btn icon ghost" onClick={p.onMute} aria-label={p.muted ? "Unmute" : "Mute"} title="Mute (M)">
          {p.muted ? <VolumeX aria-hidden="true" /> : <Volume2 aria-hidden="true" />}
        </button>
      </div>
    </div>
  );
}
