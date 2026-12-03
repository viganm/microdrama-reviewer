import { AlertTriangle, ArrowRight, Upload } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, rememberReview, type Job } from "../api";
import { Stick, Strip } from "../components/Strip";
import { ago, duration } from "../time";

const ACCEPT = "video/mp4,video/quicktime,video/webm,video/x-matroska,.mp4,.mov,.m4v,.webm,.mkv";

const METHOD = [
  {
    k: "Perceive",
    b: "Decode every frame and every word",
    p: "Cuts and flash frames, every face tracked and matched to a character, mouth movement, words with timing, and the pitch, pace, pauses and loudness of every line. Measured locally before any model looks.",
  },
  {
    k: "Recognise",
    b: "Know the series and its characters",
    p: "When a series bible is in the library, its cast is recognised from faces alone, so characters are named and held to how the bible says they look and must be played.",
  },
  {
    k: "Direct",
    b: "Watch it shot by shot, like a strategist",
    p: "A director's pass asks of every shot: is it clear, needed, the right length and framing; does the cut land; does the picture show what the line says; does the performance fit.",
  },
  {
    k: "Inspect",
    b: "Then the specialists",
    p: "Character galleries across the episode, continuity, voice delivery from measured prosody, zoomed hands and faces for AI artifacts, lip-sync, hook and cliffhanger.",
  },
  {
    k: "Verify",
    b: "Keep what an editor would act on",
    p: "Visual findings get a second look on higher-resolution evidence; the rest is selected with a strategist's sense of proportion. Timecodes come from frames and word timings, never from a model's guess.",
  },
  {
    k: "Track",
    b: "Follow notes across cuts",
    p: "Upload a new cut and the earlier review's notes are mapped onto it by aligning the dialogue, then marked fixed, still there or cut.",
  },
];

export default function Home() {
  const nav = useNavigate();
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File | null>(null);
  const [dur, setDur] = useState<number | null>(null);
  const [over, setOver] = useState(false);
  const [progress, setProgress] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [llm, setLlm] = useState(true);
  const [previous, setPrevious] = useState("auto");

  useEffect(() => {
    api.list().then(setJobs).catch(() => setJobs([]));
    api.health().then((h) => setLlm(h.llm)).catch(() => undefined);
  }, []);

  const pick = useCallback((f: File | undefined) => {
    setError(null);
    setDur(null);
    if (!f) return;
    if (!/^video\//.test(f.type) && !/\.(mp4|mov|m4v|webm|mkv|avi)$/i.test(f.name)) {
      setError("That is not a video file. Choose an MP4, MOV or WebM episode.");
      return;
    }
    setFile(f);
    const url = URL.createObjectURL(f);
    const v = document.createElement("video");
    v.preload = "metadata";
    v.onloadedmetadata = () => {
      setDur(v.duration);
      URL.revokeObjectURL(url);
    };
    v.onerror = () => URL.revokeObjectURL(url);
    v.src = url;
  }, []);

  async function start() {
    if (!file) return;
    setError(null);
    setProgress(0);
    try {
      const { id } = await api.upload(file, setProgress, previous);
      rememberReview(id);
      nav(`/r/${id}`);
    } catch (e) {
      setProgress(null);
      setError((e as Error).message);
    }
  }

  const uploading = progress !== null;

  return (
    <div className="home">
      <Strip />
      <main className="home-main">
        <section>
          <h1>First-pass notes on every cut.</h1>
          <p className="lede">
            Upload a microdrama episode. Slate watches it shot by shot and returns timecoded notes on character drift,
            continuity, AI artifacts, audio and story, each with the frames that show the problem.
          </p>

          <div className="slate">
            <div className="clapper" aria-hidden="true" />
            <Stick />
            <div className="slate-fields">
              <div className="f">
                <div className="label">Episode</div>
                <div className={`v${file ? "" : " empty"}`} title={file?.name}>
                  {file ? file.name : "No file yet"}
                </div>
              </div>
              <div className="f">
                <div className="label">Duration</div>
                <div className={`v tnum${dur ? "" : " empty"}`}>{dur ? duration(dur) : "—"}</div>
              </div>
              <div className="f">
                <div className="label">Size</div>
                <div className={`v tnum${file ? "" : " empty"}`}>
                  {file ? `${(file.size / 1024 / 1024).toFixed(1)} MB` : "—"}
                </div>
              </div>
            </div>
            <div
              className={`drop${over ? " over" : ""}`}
              role="button"
              tabIndex={0}
              aria-label="Choose an episode video file"
              onClick={() => !uploading && input.current?.click()}
              onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && !uploading && input.current?.click()}
              onDragOver={(e) => {
                e.preventDefault();
                setOver(true);
              }}
              onDragLeave={() => setOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setOver(false);
                if (!uploading) pick(e.dataTransfer.files?.[0]);
              }}
            >
              <Upload className="ic" aria-hidden="true" />
              <div className="big">{file ? "Episode loaded. Ready to review." : "Drop an episode here"}</div>
              <div className="hint">
                {file ? "Click to choose a different file" : "or click to choose a file · MP4, MOV or WebM · up to 7 minutes"}
              </div>
              <input
                ref={input}
                type="file"
                accept={ACCEPT}
                hidden
                onChange={(e) => pick(e.target.files?.[0] ?? undefined)}
              />
            </div>
            {uploading && (
              <div className="upload-bar" aria-label="Upload progress">
                <span style={{ width: `${Math.round((progress ?? 0) * 100)}%` }} />
              </div>
            )}
            {error && (
              <div className="error-line" role="alert">
                <AlertTriangle aria-hidden="true" />
                <span>{error}</span>
              </div>
            )}
            {!llm && (
              <div className="error-line">
                <AlertTriangle aria-hidden="true" />
                <span>This server has no Claude API key configured, so only the technical checks will run.</span>
              </div>
            )}
            {!!jobs?.some((j) => j.status === "done") && (
              <label className="cut-of">
                <span className="label">New cut of</span>
                <select value={previous} onChange={(e) => setPrevious(e.target.value)} disabled={uploading}>
                  <option value="auto">Detect automatically from my reviews</option>
                  <option value="none">Not a new cut</option>
                  {jobs
                    .filter((j) => j.status === "done")
                    .map((j) => (
                      <option key={j.id} value={j.id}>
                        {j.filename} · {ago(j.created)}
                      </option>
                    ))}
                </select>
              </label>
            )}
            <div className="slate-foot">
              <span className="faint" style={{ fontSize: 13 }}>
                {uploading
                  ? `Uploading ${Math.round((progress ?? 0) * 100)}%`
                  : "A review takes about two to four minutes."}
              </span>
              <button className="btn primary" disabled={!file || uploading} onClick={start}>
                Review episode <ArrowRight aria-hidden="true" />
              </button>
            </div>
          </div>
        </section>

        <aside className="side">
          <div className="ruled">
            <h2>How it reviews</h2>
            <ol className="method">
              {METHOD.map((m, i) => (
                <li key={m.k}>
                  <span className="k tnum">{String(i + 1).padStart(2, "0")}</span>
                  <div>
                    <b>
                      {m.k}. {m.b}
                    </b>
                    <p>{m.p}</p>
                  </div>
                </li>
              ))}
            </ol>
          </div>

          <div className="ruled">
            <h2>Your recent reviews</h2>
            {jobs === null && <div className="skel" style={{ height: 120 }} />}
            {jobs?.length === 0 && (
              <p className="faint" style={{ margin: "4px 0 0", fontSize: 13 }}>
                Reviews you run in this browser appear here. They are private: only someone with a review's link can open it.
              </p>
            )}
            {!!jobs?.length && (
              <table className="recent">
                <tbody>
                  {jobs.slice(0, 8).map((j) => (
                    <tr key={j.id} onClick={() => nav(`/r/${j.id}`)}>
                      <td className="name" title={j.filename}>
                        <span className={`dot ${j.status === "done" ? "done" : j.status === "error" ? "error" : "running"}`} />
                        {j.filename}
                      </td>
                      <td className="num">
                        {j.status === "done" && j.summary
                          ? `${j.summary.total} notes · ${j.summary.critical} crit`
                          : j.status === "error"
                            ? "failed"
                            : "in progress"}
                      </td>
                      <td className="num">{ago(j.created)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </div>
        </aside>
      </main>
    </div>
  );
}
