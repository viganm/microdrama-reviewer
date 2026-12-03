import { Fragment, useEffect, useRef } from "react";
import { api, CATEGORIES, type Category, type Issue, type Severity } from "../api";
import { tc } from "../time";

interface Props {
  jobId: string;
  issues: Issue[];
  all: Issue[];
  t: number;
  selectedId: string | null;
  cats: Set<Category>;
  sev: Severity | "all";
  onCats: (c: Set<Category>) => void;
  onSev: (s: Severity | "all") => void;
  onSelect: (i: Issue) => void;
  onSeek: (t: number) => void;
}

const SOURCE_LABEL: Record<string, string> = {
  director: "director's pass",
  delivery: "delivery (measured prosody)",
  continuity_all: "continuity",
  colour: "colour continuity",
  shot_log: "shot log",
  characters: "character gallery",
  continuity_objects: "continuity (props, set)",
  continuity_light: "continuity (light, time)",
  artifacts: "artifact scan",
  lipsync: "lip-sync",
  audio: "audio measurements",
  text_xcheck: "text vs speech",
  story: "story read",
  signals: "signal analysis",
};

export default function Notes(p: Props) {
  const listRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!p.selectedId) return;
    const el = listRef.current?.querySelector<HTMLElement>(`[data-id="${p.selectedId}"]`);
    el?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [p.selectedId]);

  const counts = (c: Category) => p.all.filter((i) => i.category === c).length;
  const critical = p.all.filter((i) => i.severity === "critical").length;
  // index of the first note after the playhead, for the travelling position line
  const nowIdx = p.issues.findIndex((i) => i.t > p.t + 0.05);

  return (
    <>
      <div className="filters" role="toolbar" aria-label="Filter notes">
        <button className="chip" aria-pressed={p.sev === "all"} onClick={() => p.onSev("all")}>
          All <span className="n tnum">{p.all.length}</span>
        </button>
        <button className="chip" aria-pressed={p.sev === "critical"} onClick={() => p.onSev(p.sev === "critical" ? "all" : "critical")}>
          Critical <span className="n tnum">{critical}</span>
        </button>
        <span className="sep" aria-hidden="true" />
        {CATEGORIES.map((c) => {
          const on = p.cats.has(c.key);
          return (
            <button
              key={c.key}
              className={`chip c-${c.key}`}
              aria-pressed={on}
              title={c.label}
              onClick={() => {
                const next = new Set(p.cats);
                if (on && next.size === CATEGORIES.length) {
                  next.clear();
                  next.add(c.key);
                } else if (on) next.delete(c.key);
                else next.add(c.key);
                p.onCats(next.size ? next : new Set(CATEGORIES.map((x) => x.key)));
              }}
            >
              <span className="sw" aria-hidden="true" />
              {c.short} <span className="n tnum">{counts(c.key)}</span>
            </button>
          );
        })}
      </div>

      <div className="notes" ref={listRef}>
        {p.all.length === 0 && (
          <div className="empty-state">
            <h3>No notes for this episode</h3>
            <p>Nothing passed the second look. The Shots, Cast and Sound tabs show everything the review examined.</p>
          </div>
        )}
        {p.all.length > 0 && p.issues.length === 0 && (
          <div className="empty-state">
            <h3>No notes match these filters</h3>
            <p>Turn a category back on, or switch severity to All.</p>
          </div>
        )}
        {p.issues.map((i, k) => (
          <Fragment key={i.id}>
            {k === nowIdx && <NowLine t={p.t} />}
            <NoteCard jobId={p.jobId} issue={i} selected={i.id === p.selectedId} onSelect={p.onSelect} onSeek={p.onSeek} />
          </Fragment>
        ))}
        {p.issues.length > 0 && nowIdx === -1 && <NowLine t={p.t} />}
      </div>
    </>
  );
}

function NowLine({ t }: { t: number }) {
  return (
    <div className="now-line" aria-hidden="true">
      <span className="tnum">{tc(t)}</span>
    </div>
  );
}

function NoteCard({ jobId, issue: i, selected, onSelect, onSeek }: {
  jobId: string;
  issue: Issue;
  selected: boolean;
  onSelect: (i: Issue) => void;
  onSeek: (t: number) => void;
}) {
  return (
    <article
      className={`note${selected ? " sel" : ""}`}
      data-id={i.id}
      onClick={() => onSelect(i)}
      tabIndex={0}
      onKeyDown={(e) => e.key === "Enter" && onSelect(i)}
      aria-current={selected || undefined}
      aria-label={`${tc(i.t)}, ${i.severity}, ${i.category_label}: ${i.description}`}
    >
      <div className="row1">
        <span className="tcv tnum">{tc(i.t)}</span>
        <span className="sevcell">
          <span className={`sev ${i.severity}`}>{i.severity === "critical" ? "Critical" : "Minor"}</span>
        </span>
        <span className={`cat c-${i.category}`}>{i.category_label}</span>
        <span className="shotv tnum">{i.shots.length ? `Shot ${i.shots.join(" → ")}` : ""}</span>
      </div>
      <div className="desc">{i.description}</div>
      {selected && (
        <div className="more">
          {i.evidence.length > 0 && (
            <div className="evid">
              {i.evidence.map((e, k) => (
                <figure
                  key={k}
                  className={e.zoom ? "zoom" : ""}
                  onClick={(ev) => {
                    ev.stopPropagation();
                    onSeek(e.t);
                  }}
                  title={`Go to ${tc(e.t)}`}
                >
                  <img src={api.fileUrl(jobId, e.src)} alt={`Evidence at ${tc(e.t)}`} loading="lazy" />
                  {e.zoom && (
                    <>
                      <span className="reg tl" />
                      <span className="reg tr" />
                      <span className="reg bl" />
                      <span className="reg br" />
                    </>
                  )}
                  <figcaption className="tnum">
                    {tc(e.t)}
                    {e.zoom ? " · zoom" : ""}
                    {e.label && !/^[FHP]\d+$/.test(e.label) ? ` · ${e.label}` : ""}
                  </figcaption>
                </figure>
              ))}
            </div>
          )}
          {i.reason && (
            <div className="why">
              <span className="label">Checked</span>
              {i.reason}
            </div>
          )}
          <div className="meta">
            <span>Found by {i.sources.map((s) => SOURCE_LABEL[s] ?? s).join(", ")}</span>
            <span className="tnum">Confidence {Math.round(i.confidence * 100)}%</span>
            {i.end != null && <span className="tnum">Until {tc(i.end)}</span>}
          </div>
        </div>
      )}
    </article>
  );
}
