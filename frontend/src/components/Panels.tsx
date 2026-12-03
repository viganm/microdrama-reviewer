import { useMemo } from "react";
import { Link } from "react-router-dom";
import { api, type CarryStatus, type Issue, type PreviousCut, type Result } from "../api";
import { tc } from "../time";

type Seek = (t: number) => void;

export function ShotsPanel({ jobId, result, t, issues, onSeek }: { jobId: string; result: Result; t: number; issues: Issue[]; onSeek: Seek }) {
  const flagged = useMemo(() => new Set(issues.flatMap((i) => i.shots)), [issues]);
  const shots = result.analysis.shots;
  const durations = shots.map((s) => s.duration).sort((a, b) => a - b);
  const median = durations[Math.floor(durations.length / 2)] ?? 0;
  return (
    <div className="panel">
      <p className="panel-intro">
        {shots.length} shots detected from cuts in the picture, median {median.toFixed(1)}s each. A red mark means at
        least one note points at that shot.
      </p>
      <div className="shots-grid">
        {shots.map((s) => (
          <button
            key={s.index}
            className={`shot-cell${t >= s.start && t < s.end ? " cur" : ""}`}
            onClick={() => onSeek(s.start + Math.min(0.1, s.duration / 3))}
            title={s.summary ?? `Shot ${s.index + 1}`}
          >
            <img src={api.fileUrl(jobId, s.thumb)} alt={s.summary ?? `Shot ${s.index + 1}`} loading="lazy" />
            {flagged.has(s.index + 1) && <span className="flag" aria-label="Has notes" />}
            <span className="cap tnum">
              <b>#{s.index + 1}</b>
              <span>{tc(s.start)}</span>
            </span>
          </button>
        ))}
      </div>
    </div>
  );
}

export function CastPanel({ jobId, result, onSeek }: { jobId: string; result: Result; onSeek: Seek }) {
  const names = result.analysis.character_names ?? [];
  const nameFor = (id: string) => names.find((n) => n.groups.includes(id));
  const series = result.series;
  const shotStart = (n: number) => result.analysis.shots[n - 1]?.start ?? 0;
  const cast = result.analysis.characters.filter((c) => c.shots.length > 1 || c.screen_time > 1);
  return (
    <div className="panel">
      <p className="panel-intro">
        {series && (
          <>
            Recognised as <b>{series.name}</b> by matching faces against the series cast, so characters are named and
            checked against the series bible and earlier episodes.{" "}
          </>
        )}
        Every face is tracked and matched by identity across the episode. The lowest match shows how far a character drifts
        from their own average look: 1.00 means identical, and below 0.36 the recogniser would call it a different person.
      </p>
      <div className="cast">
        {cast.length === 0 && <div className="empty-state"><p>No recurring faces were found in this episode.</p></div>}
        {cast.map((c) => {
          const n = nameFor(c.id);
          return (
            <div className="plate" key={c.id}>
              <img src={api.fileUrl(jobId, c.face)} alt={n?.name ?? c.id} loading="lazy" />
              <div>
                <div className="nm">{c.name ?? n?.name ?? `Face group ${c.id}`}</div>
                {n?.reference_look && <div className="look">{n.reference_look}</div>}
                <div className="facts tnum">
                  <span>{c.shots.length} shots</span>
                  <span>{c.screen_time.toFixed(1)}s on screen</span>
                  {c.shots.length > 1 && <span>lowest match {c.min_similarity.toFixed(2)}</span>}
                </div>
                <div className="shots">
                  {c.shots.map((s) => (
                    <button key={s} className="tnum" onClick={() => onSeek(shotStart(s) + 0.1)} title={`Go to shot ${s}`}>
                      {s}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}

export function ScriptPanel({ result, t, onSeek }: { result: Result; t: number; onSeek: Seek }) {
  const story = result.summary.story;
  const lines = result.analysis.transcript;
  return (
    <div className="panel">
      {story && (
        <div className="story-box">
          <p><b>Episode.</b> {story.logline}</p>
          <p><b>Hook.</b> {story.hook}</p>
          <p><b>Ending.</b> {story.cliffhanger}</p>
        </div>
      )}
      <div className="dialogue">
        {lines.length === 0 && <div className="empty-state"><p>No speech was detected in this episode.</p></div>}
        {lines.map((l, k) => (
          <div
            key={k}
            className={`line${t >= l.start && t <= l.end ? " cur" : ""}`}
            onClick={() => onSeek(l.start)}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => e.key === "Enter" && onSeek(l.start)}
          >
            <span className="t tnum">{tc(l.start)}</span>
            <span>{l.text}</span>
            <span className="db tnum">{l.level_db.toFixed(0)} dB</span>
          </div>
        ))}
      </div>
    </div>
  );
}

const EVENT_LABEL: Record<string, string> = {
  bed_jump: "Background level jump on cut",
  hard_audio_cut: "Sound stops dead on cut",
  word_across_cut: "Word spoken across a cut",
  line_level: "Line level off the rest",
  line_jump: "Level jump between lines",
  audio_dropout: "Near-silence",
  clipping: "Clipping",
  abrupt_end: "Ends without a tail",
  no_audio: "No audio track",
  flash_frame: "Flash frame",
  black: "Black frames",
  freeze: "Frozen picture",
  intra_shot_jump: "Jump inside a shot",
  flicker: "Brightness flicker",
};

export function SoundPanel({ result, t, onSeek }: { result: Result; t: number; onSeek: Seek }) {
  const { loudness, integrated_db, events } = result.analysis;
  const dur = result.video.duration;
  const W = 600;
  const H = 150;
  const y = (db: number) => H - ((Math.max(-60, Math.min(0, db)) + 60) / 60) * H;
  const path = useMemo(() => {
    const v = loudness.values;
    if (!v.length) return "";
    const dx = W / v.length;
    return v.map((d, i) => `${i ? "L" : "M"}${(i * dx).toFixed(1)},${y(d).toFixed(1)}`).join(" ");
  }, [loudness]);
  return (
    <div className="panel">
      <div className="sound">
        <svg
          viewBox={`0 0 ${W} ${H}`}
          preserveAspectRatio="none"
          role="img"
          aria-label="Loudness over time"
          onClick={(e) => {
            const r = (e.currentTarget as SVGSVGElement).getBoundingClientRect();
            onSeek(((e.clientX - r.left) / r.width) * dur);
          }}
        >
          {[-12, -24, -36, -48].map((d) => (
            <line key={d} x1={0} x2={W} y1={y(d)} y2={y(d)} stroke="rgb(236 234 226 / 0.08)" />
          ))}
          {result.analysis.shots.slice(1).map((s) => (
            <line key={s.index} x1={(s.start / dur) * W} x2={(s.start / dur) * W} y1={0} y2={H} stroke="rgb(236 234 226 / 0.07)" />
          ))}
          <path d={path} fill="none" stroke="var(--cat-audio)" strokeWidth={1.2} vectorEffect="non-scaling-stroke" />
          <line x1={(t / dur) * W} x2={(t / dur) * W} y1={0} y2={H} stroke="var(--led)" strokeWidth={1.5} vectorEffect="non-scaling-stroke" />
        </svg>
        <dl className="kv tnum">
          <dt>Average level</dt>
          <dd>{integrated_db > -90 ? `${integrated_db.toFixed(1)} dBFS (phone target about −14 to −16)` : "no audio"}</dd>
          <dt>Speech language</dt>
          <dd>{result.analysis.language}</dd>
          <dt>Dialogue lines</dt>
          <dd>{result.analysis.transcript.length}</dd>
        </dl>
        <div>
          <div className="label" style={{ marginBottom: 6 }}>Measured events, before judgement</div>
          {events.length === 0 ? (
            <p className="faint" style={{ margin: 0, fontSize: 13 }}>None.</p>
          ) : (
            <table className="events">
              <tbody>
                {events.map((e, k) => (
                  <tr key={k} onClick={() => onSeek(e.t)}>
                    <td className="t tnum">{tc(e.t)}</td>
                    <td>
                      {EVENT_LABEL[e.kind] ?? e.kind}
                      <div className="faint">{e.detail}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>
    </div>
  );
}

const STAGE_LABEL: Record<string, string> = {
  ingest: "Read file",
  perceive: "Perceive",
  shot_log: "Shot log",
  inspect: "Inspect",
  verify: "Second look",
  edit: "Final edit",
  cuts: "Previous cut",
};

export function RunPanel({ result }: { result: Result }) {
  const tm = result.timings;
  const stages = Object.keys(STAGE_LABEL).filter((k) => tm[k] != null);
  const maxT = Math.max(1, ...stages.map((k) => tm[k]));
  const byStage = Object.entries(result.cost.by_stage).sort((a, b) => b[1].cost_usd - a[1].cost_usd);
  const maxC = Math.max(0.0001, ...byStage.map(([, v]) => v.cost_usd));
  return (
    <div className="panel">
      <div className="run">
        <dl className="kv tnum">
          <dt>Review time</dt>
          <dd>{tm.total?.toFixed(0)}s</dd>
          <dt>Model cost</dt>
          <dd>${result.cost.cost_usd.toFixed(3)}</dd>
          <dt>Model calls</dt>
          <dd>{result.cost.calls}</dd>
          <dt>Tokens in / out</dt>
          <dd>
            {(result.cost.input_tokens / 1000).toFixed(0)}k / {(result.cost.output_tokens / 1000).toFixed(0)}k
          </dd>
        </dl>
        <div>
          <div className="label" style={{ marginBottom: 8 }}>Time by stage</div>
          <div className="bars">
            {stages.map((k) => (
              <div className="b" key={k}>
                <span>{STAGE_LABEL[k]}</span>
                <span className="track"><span style={{ width: `${(tm[k] / maxT) * 100}%` }} /></span>
                <span className="v tnum">{tm[k].toFixed(0)}s</span>
              </div>
            ))}
          </div>
        </div>
        {byStage.length > 0 && (
          <div>
            <div className="label" style={{ marginBottom: 8 }}>Cost by check</div>
            <div className="bars">
              {byStage.map(([k, v]) => (
                <div className="b" key={k}>
                  <span>{k.replace(/_/g, " ")}</span>
                  <span className="track"><span style={{ width: `${(v.cost_usd / maxC) * 100}%` }} /></span>
                  <span className="v tnum">${v.cost_usd.toFixed(3)}</span>
                </div>
              ))}
            </div>
          </div>
        )}
        {result.errors.length > 0 && (
          <div>
            <div className="label" style={{ marginBottom: 6 }}>Warnings</div>
            {result.errors.map((e, k) => (
              <p key={k} className="muted" style={{ margin: "0 0 6px", fontSize: 13 }}>{e}</p>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

const STATUS: Record<CarryStatus, string> = {
  fixed: "Fixed",
  still_there: "Still there",
  removed: "Moment cut",
  unclear: "Check by ear",
};

export function CutPanel({ cut, t, onSeek }: { cut: PreviousCut; t: number; onSeek: Seek }) {
  const order: CarryStatus[] = ["still_there", "unclear", "fixed", "removed"];
  const notes = [...cut.notes].sort((a, b) => order.indexOf(a.status) - order.indexOf(b.status) || a.t - b.t);
  return (
    <div className="panel">
      <div className="panel-intro">
        Compared with the earlier cut{" "}
        <Link to={`/r/${cut.id}`}>{cut.filename}</Link>. Its {cut.notes.length} notes were mapped onto this cut by
        aligning the dialogue, then each moment was re-checked.
        <div className="cut-counts tnum">
          <span className="st still_there">{cut.counts.still_there} still there</span>
          <span className="st fixed">{cut.counts.fixed} fixed</span>
          <span className="st removed">{cut.counts.removed} cut</span>
          {cut.counts.unclear > 0 && <span className="st unclear">{cut.counts.unclear} to check by ear</span>}
        </div>
      </div>
      {notes.map((n) => (
        <div
          key={n.prev_id}
          className={`carry${Math.abs(t - n.t) < 0.6 ? " cur" : ""}`}
          role="button"
          tabIndex={0}
          onClick={() => n.status !== "removed" && onSeek(n.t)}
          onKeyDown={(e) => e.key === "Enter" && n.status !== "removed" && onSeek(n.t)}
        >
          <div className="carry-head">
            <span className={`st ${n.status}`}>{STATUS[n.status]}</span>
            <span className="tnum faint">
              was {tc(n.prev_t)}
              {n.status !== "removed" && <> → now {tc(n.t)}{n.anchored ? "" : " (approx.)"}</>}
            </span>
            <span className={`cat c-${n.category}`}>{n.category_label}</span>
          </div>
          <div className="carry-desc">{n.description}</div>
          {n.explanation && <div className="carry-why">{n.explanation}</div>}
        </div>
      ))}
    </div>
  );
}
