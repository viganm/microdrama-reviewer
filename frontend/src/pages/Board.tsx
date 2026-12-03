import { useEffect, useState } from "react";
import type { Job, StageState } from "../api";
import { Cell, Strip } from "../components/Strip";

const ORDER = ["ingest", "perceive", "shot_log", "inspect", "verify", "edit", "cuts"];
const FALLBACK: Record<string, string> = {
  ingest: "Reading the file",
  perceive: "Shots, faces, mouths, speech and loudness",
  shot_log: "Logging every shot like a script supervisor",
  inspect: "Director's pass, characters, continuity, artifacts, delivery, audio, story",
  verify: "Second look at every suspected problem",
  edit: "Final edit",
  cuts: "Checking notes from the previous cut",
};

function Flap({ status }: { status: StageState["status"] | "queued" }) {
  const text = status === "running" ? "Running" : status === "done" ? "Done" : "Queued";
  // key forces the flip animation each time the state changes
  return (
    <span key={text} className={`flap ${status}`}>
      {text}
    </span>
  );
}

export default function Board({ job }: { job: Job }) {
  const [now, setNow] = useState(Date.now() / 1000);
  useEffect(() => {
    const t = window.setInterval(() => setNow(Date.now() / 1000), 250);
    return () => window.clearInterval(t);
  }, []);
  const since = job.started ?? job.created;
  const elapsed = Math.max(0, now - since);
  const mm = String(Math.floor(elapsed / 60)).padStart(2, "0");
  const ss = String(Math.floor(elapsed % 60)).padStart(2, "0");
  const stages = job.progress?.stages ?? {};
  const log = (job.progress?.log ?? []).slice(-8).reverse();

  return (
    <div className="home">
      <Strip>
        <Cell label="Episode" grow>{job.filename}</Cell>
        <Cell label="Status">{job.status === "queued" ? "In queue" : "Reviewing"}</Cell>
      </Strip>
      <div className="board-wrap">
        <div className="board-head">
          <div>
            <h1>Reviewing {job.filename}</h1>
            <p>Keep this tab open. The notes open here when the review is done, usually in two to four minutes.</p>
          </div>
          <div className="led-clock tnum" aria-label={`Elapsed ${mm} minutes ${ss} seconds`}>
            {mm}:{ss}
          </div>
        </div>
        <table className="board">
          <thead>
            <tr>
              <th className="label">Stage</th>
              <th className="label">Status</th>
              <th className="label">Detail</th>
              <th className="label" style={{ textAlign: "right" }}>Time</th>
            </tr>
          </thead>
          <tbody>
            {ORDER.map((k) => {
              const s = stages[k];
              return (
                <tr key={k}>
                  <td className="stage">{s?.label ?? FALLBACK[k]}</td>
                  <td className="state">
                    <Flap status={s?.status === "pending" || !s ? "queued" : s.status} />
                  </td>
                  <td className="detail">{s?.detail || ""}</td>
                  <td className="secs tnum">{s?.seconds != null ? `${s.seconds.toFixed(0)}s` : ""}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
        {log.length > 0 && (
          <div className="ticker" aria-live="polite">
            {log.map((l, i) => (
              <div key={`${l.t}-${i}`}>
                <span className="tnum">{l.t.toFixed(0)}s</span>
                <span>{l.msg}</span>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}
