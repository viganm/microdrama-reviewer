import { AlertTriangle, Plus } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Link } from "react-router-dom";
import { api, CATEGORIES, type Category, type Issue, type Job, type Result, type Severity } from "../api";
import Notes from "../components/Notes";
import { CastPanel, CutPanel, RunPanel, ScriptPanel, ShotsPanel, SoundPanel } from "../components/Panels";
import Player from "../components/Player";
import Rail from "../components/Rail";
import { Cell, Strip } from "../components/Strip";
import { duration } from "../time";

type Tab = "notes" | "cut" | "shots" | "cast" | "script" | "sound" | "run";
const RATES = [1, 0.5, 0.25];

function useNarrow() {
  const q = "(max-width: 900px)";
  const [narrow, setNarrow] = useState(() => window.matchMedia(q).matches);
  useEffect(() => {
    const m = window.matchMedia(q);
    const f = () => setNarrow(m.matches);
    m.addEventListener("change", f);
    return () => m.removeEventListener("change", f);
  }, []);
  return narrow;
}

export default function Review({ job, result }: { job: Job; result: Result }) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [t, setT] = useState(0);
  const [playing, setPlaying] = useState(false);
  const [muted, setMuted] = useState(false);
  const [rate, setRate] = useState(1);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [cats, setCats] = useState<Set<Category>>(() => new Set(CATEGORIES.map((c) => c.key)));
  const [sev, setSev] = useState<Severity | "all">("all");
  const [tab, setTab] = useState<Tab>("notes");
  const narrow = useNarrow();

  const all = result.issues;
  const fps = result.video.fps || 30;
  const dur = result.video.duration;
  const aspect = result.video.width / result.video.height || 9 / 16;
  const issues = useMemo(
    () => all.filter((i) => cats.has(i.category) && (sev === "all" || i.severity === sev)),
    [all, cats, sev],
  );
  const visible = useMemo(() => new Set(issues.map((i) => i.id)), [issues]);
  const selected = all.find((i) => i.id === selectedId) ?? null;

  // Smooth playhead: rAF while playing, events otherwise.
  useEffect(() => {
    const v = videoRef.current;
    if (!v) return;
    let raf = 0;
    const loop = () => {
      setT(v.currentTime);
      raf = requestAnimationFrame(loop);
    };
    const onPlay = () => {
      setPlaying(true);
      raf = requestAnimationFrame(loop);
    };
    const onPause = () => {
      setPlaying(false);
      cancelAnimationFrame(raf);
      setT(v.currentTime);
    };
    const onSeeked = () => setT(v.currentTime);
    v.addEventListener("play", onPlay);
    v.addEventListener("pause", onPause);
    v.addEventListener("seeked", onSeeked);
    v.addEventListener("timeupdate", onSeeked);
    return () => {
      cancelAnimationFrame(raf);
      v.removeEventListener("play", onPlay);
      v.removeEventListener("pause", onPause);
      v.removeEventListener("seeked", onSeeked);
      v.removeEventListener("timeupdate", onSeeked);
    };
  }, []);

  const seek = useCallback((time: number) => {
    const v = videoRef.current;
    if (!v) return;
    v.currentTime = Math.min(Math.max(time, 0), Math.max(0, dur - 0.04));
    setT(v.currentTime);
  }, [dur]);

  const select = useCallback((i: Issue) => {
    setSelectedId(i.id);
    videoRef.current?.pause();
    seek(i.t);
    setTab("notes");
  }, [seek]);

  const toggle = useCallback(() => {
    const v = videoRef.current;
    if (!v) return;
    if (v.paused) v.play().catch(() => undefined);
    else v.pause();
  }, []);

  const step = useCallback((frames: number) => {
    videoRef.current?.pause();
    seek((videoRef.current?.currentTime ?? 0) + frames / fps);
  }, [seek, fps]);

  const neighbour = useCallback((dir: 1 | -1) => {
    if (!issues.length) return;
    const cur = issues.findIndex((i) => i.id === selectedId);
    let next: Issue | undefined;
    if (cur >= 0) next = issues[cur + dir];
    else next = dir === 1 ? issues.find((i) => i.t > t + 0.05) : [...issues].reverse().find((i) => i.t < t - 0.05);
    if (next) select(next);
  }, [issues, selectedId, select, t]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || e.metaKey || e.ctrlKey || e.altKey) return;
      if (e.key === " " || e.key === "k") {
        e.preventDefault();
        toggle();
      } else if (e.key === "ArrowDown" || e.key === "]") {
        e.preventDefault();
        neighbour(1);
      } else if (e.key === "ArrowUp" || e.key === "[") {
        e.preventDefault();
        neighbour(-1);
      } else if (e.key === "ArrowRight") {
        e.preventDefault();
        step(e.shiftKey ? Math.round(fps) : 1);
      } else if (e.key === "ArrowLeft") {
        e.preventDefault();
        step(e.shiftKey ? -Math.round(fps) : -1);
      } else if (e.key === "m") {
        setMuted((m) => !m);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle, neighbour, step, fps]);

  useEffect(() => {
    if (videoRef.current) videoRef.current.playbackRate = rate;
  }, [rate]);

  const s = result.summary;
  const tabs: { k: Tab; label: string; n?: number }[] = [
    { k: "notes", label: "Notes", n: all.length },
    ...(result.previous_cut ? [{ k: "cut" as Tab, label: "Previous cut", n: result.previous_cut.notes.length }] : []),
    { k: "shots", label: "Shots", n: result.analysis.shots.length },
    { k: "cast", label: "Cast" },
    { k: "script", label: "Script" },
    { k: "sound", label: "Sound" },
    { k: "run", label: "Run" },
  ];

  return (
    <div className="review">
      <Strip
        actions={
          <Link to="/" className="btn">
            <Plus aria-hidden="true" /> New review
          </Link>
        }
      >
        <Cell label="Episode" grow>{job.filename}</Cell>
        {result.series && <Cell label="Series">{result.series.name}</Cell>}
        <Cell label="Length">{duration(dur)}</Cell>
        <Cell label="Shots">{result.analysis.shots.length}</Cell>
        <Cell label="Notes">{s.total}</Cell>
        <Cell label="Critical" led>{s.critical}</Cell>
        <Cell label="Review">{result.timings.total?.toFixed(0)}s · ${result.cost.cost_usd.toFixed(2)}</Cell>
      </Strip>

      <div className="workspace">
        <Player
          src={api.videoUrl(job.id)}
          videoRef={videoRef}
          aspect={aspect}
          fps={fps}
          t={t}
          dur={dur}
          playing={playing}
          muted={muted}
          rate={rate}
          selected={selected}
          onToggle={toggle}
          onStep={step}
          onPrev={() => neighbour(-1)}
          onNext={() => neighbour(1)}
          onMute={() => setMuted((m) => !m)}
          onRate={() => setRate((r) => RATES[(RATES.indexOf(r) + 1) % RATES.length])}
        />
        <Rail
          dur={dur}
          t={t}
          shots={result.analysis.shots}
          issues={all}
          visible={visible}
          selectedId={selectedId}
          horizontal={narrow}
          onSeek={(x) => {
            seek(x);
          }}
          onSelect={select}
        />
        <section className="side-col" aria-label="Review notes and analysis">
          <div className="tabs" role="tablist">
            {tabs.map((x) => (
              <button key={x.k} role="tab" aria-selected={tab === x.k} onClick={() => setTab(x.k)}>
                {x.label}
                {x.n != null && <span className="count tnum">{x.n}</span>}
              </button>
            ))}
          </div>
          {result.errors.length > 0 && tab === "notes" && (
            <div className="banner">
              <AlertTriangle aria-hidden="true" />
              <span>Part of this review did not complete: {result.errors[0]}</span>
            </div>
          )}
          {tab === "notes" && (
            <Notes
              jobId={job.id}
              issues={issues}
              all={all}
              t={t}
              selectedId={selectedId}
              cats={cats}
              sev={sev}
              onCats={setCats}
              onSev={setSev}
              onSelect={select}
              onSeek={seek}
            />
          )}
          {tab === "cut" && result.previous_cut && <CutPanel cut={result.previous_cut} t={t} onSeek={seek} />}
          {tab === "shots" && <ShotsPanel jobId={job.id} result={result} t={t} issues={all} onSeek={seek} />}
          {tab === "cast" && <CastPanel jobId={job.id} result={result} onSeek={seek} />}
          {tab === "script" && <ScriptPanel result={result} t={t} onSeek={seek} />}
          {tab === "sound" && <SoundPanel result={result} t={t} onSeek={seek} />}
          {tab === "run" && <RunPanel result={result} />}
          <div className="keys">
            <span><kbd>Space</kbd>play</span>
            <span><kbd>↑</kbd><kbd>↓</kbd>previous / next note</span>
            <span><kbd>←</kbd><kbd>→</kbd>frame</span>
            <span><kbd>M</kbd>mute</span>
          </div>
        </section>
      </div>
    </div>
  );
}
