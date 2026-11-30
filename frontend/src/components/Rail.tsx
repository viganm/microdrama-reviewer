import { useEffect, useRef, useState } from "react";
import { CATEGORIES, type Issue, type Shot } from "../api";
import { tc } from "../time";

interface Props {
  dur: number;
  t: number;
  shots: Shot[];
  issues: Issue[];
  visible: Set<string>;
  selectedId: string | null;
  horizontal: boolean;
  onSeek: (t: number) => void;
  onSelect: (issue: Issue) => void;
}

/** The episode as one vertical geometry: ruler, five category lanes, a detent at every cut. */
export default function Rail({ dur, t, shots, issues, visible, selectedId, horizontal, onSeek, onSelect }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  const [len, setLen] = useState(0);
  const [hover, setHover] = useState<number | null>(null);
  const dragging = useRef(false);

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setLen(horizontal ? el.clientWidth : el.clientHeight));
    ro.observe(el);
    return () => ro.disconnect();
  }, [horizontal]);

  const pad = horizontal ? 8 : 10;
  const span = Math.max(1, len - pad * 2);
  const pos = (x: number) => pad + (Math.min(Math.max(x, 0), dur) / dur) * span;
  const at = (e: React.PointerEvent) => {
    const r = ref.current!.getBoundingClientRect();
    const v = horizontal ? e.clientX - r.left : e.clientY - r.top;
    return Math.min(Math.max(((v - pad) / span) * dur, 0), dur);
  };
  const place = (v: number) => (horizontal ? { left: v } : { top: v });

  const step = dur > 150 ? 10 : 5;
  const ticks: number[] = [];
  for (let s = 0; s <= dur; s += step) ticks.push(s);

  return (
    <div
      className="rail"
      ref={ref}
      role="slider"
      aria-label="Episode timeline"
      aria-valuemin={0}
      aria-valuemax={Math.round(dur)}
      aria-valuenow={Math.round(t)}
      aria-valuetext={tc(t)}
      aria-orientation={horizontal ? "horizontal" : "vertical"}
      tabIndex={-1}
      onPointerDown={(e) => {
        if ((e.target as HTMLElement).closest(".mk")) return;
        dragging.current = true;
        ref.current?.setPointerCapture(e.pointerId);
        onSeek(at(e));
      }}
      onPointerMove={(e) => {
        const v = at(e);
        setHover(v);
        if (dragging.current) onSeek(v);
      }}
      onPointerUp={() => (dragging.current = false)}
      onPointerLeave={() => setHover(null)}
    >
      {!horizontal && (
        <>
          <span className="ends" style={{ top: -14 }}>0:00</span>
        </>
      )}
      <div className="ruler" aria-hidden="true">
        {ticks.map((s) => (
          <div key={s} className={`tick${s % (step * 2) === 0 ? " major" : ""}`} style={place(pos(s))}>
            {s % (step * 2) === 0 && <span className="tnum">{`${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`}</span>}
          </div>
        ))}
      </div>
      <div className="lanes">
        {CATEGORIES.map((c) => (
          <div key={c.key} className={`lane c-${c.key}`} title={c.label}>
            {issues
              .filter((i) => i.category === c.key)
              .map((i) => (
                <button
                  key={i.id}
                  className={`mk c-${c.key} ${i.severity}${i.id === selectedId ? " sel" : ""}${visible.has(i.id) ? "" : " dim"}`}
                  style={horizontal ? { left: pos(i.t) - 8 } : { top: pos(i.t) }}
                  onClick={(e) => {
                    e.stopPropagation();
                    onSelect(i);
                  }}
                  aria-label={`${i.timecode} ${i.category_label}: ${i.description}`}
                  title={`${i.timecode} · ${i.description}`}
                />
              ))}
          </div>
        ))}
      </div>
      {shots.slice(1).map((s) => (
        <div key={s.index} className="cut" style={place(pos(s.start))} aria-hidden="true" />
      ))}
      <div className="head" style={place(pos(t))} aria-hidden="true" />
      {hover !== null && !horizontal && (
        <div className="hover-t tnum" style={{ top: pos(hover) }}>
          {tc(hover)}
        </div>
      )}
      {!horizontal && (
        <span className="ends tnum" style={{ bottom: -14 }}>
          {tc(dur)}
        </span>
      )}
    </div>
  );
}
