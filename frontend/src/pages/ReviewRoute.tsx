import { AlertTriangle, ArrowLeft } from "lucide-react";
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { api, rememberReview, type Job } from "../api";
import { Cell, Strip } from "../components/Strip";
import Board from "./Board";
import Review from "./Review";

export default function ReviewRoute() {
  const { id = "" } = useParams();
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let alive = true;
    let timer: number | undefined;
    const tick = async () => {
      try {
        const j = await api.get(id);
        if (!alive) return;
        rememberReview(id);
        setJob(j);
        setError(null);
        if (j.status !== "done" && j.status !== "error") timer = window.setTimeout(tick, 1000);
      } catch (e) {
        if (!alive) return;
        setError((e as Error).message);
        timer = window.setTimeout(tick, 3000);
      }
    };
    tick();
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [id]);

  if (job?.status === "done" && job.result) return <Review job={job} result={job.result} />;

  if (job?.status === "error") {
    return (
      <div className="home">
        <Strip>
          <Cell label="Episode" grow>{job.filename}</Cell>
        </Strip>
        <div className="board-wrap">
          <div className="board-head">
            <div>
              <h1>This review did not finish</h1>
              <p>{job.error}</p>
            </div>
          </div>
          <Link to="/" className="btn primary">
            <ArrowLeft aria-hidden="true" /> Start a new review
          </Link>
        </div>
      </div>
    );
  }

  if (!job) {
    return (
      <div className="home">
        <Strip />
        <div className="board-wrap">
          {error ? (
            <div className="error-line" role="alert">
              <AlertTriangle aria-hidden="true" />
              <span>{error}</span>
            </div>
          ) : (
            <div className="skel" style={{ height: 320 }} />
          )}
        </div>
      </div>
    );
  }
  return <Board job={job} />;
}
