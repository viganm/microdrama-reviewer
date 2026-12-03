export type Category = "character" | "continuity" | "visual" | "audio" | "story";
export type Severity = "critical" | "minor";

export interface EvidenceImage {
  src: string;
  t: number;
  label: string;
  zoom: boolean;
}

export interface Issue {
  id: string;
  t: number;
  end: number | null;
  timecode: string;
  category: Category;
  category_label: string;
  subtype: string;
  description: string;
  severity: Severity;
  confidence: number;
  source: string;
  sources: string[];
  reason: string | null;
  shots: number[];
  evidence: EvidenceImage[];
  box: [number, number, number, number] | null;
}

export interface Shot {
  index: number;
  start: number;
  end: number;
  duration: number;
  thumb: string;
  summary: string | null;
  location: string | null;
  shot_type: string | null;
}

export interface CastMember {
  id: string;
  name?: string | null;
  face: string;
  shots: number[];
  screen_time: number;
  min_similarity: number;
}

export interface Result {
  video: { duration: number; width: number; height: number; fps: number; has_audio: boolean };
  issues: Issue[];
  summary: {
    total: number;
    critical: number;
    by_category: Record<Category, number>;
    story: { logline: string; hook: string; cliffhanger: string } | null;
  };
  analysis: {
    shots: Shot[];
    characters: CastMember[];
    character_names: { name: string; groups: string[]; reference_look: string }[];
    transcript: { start: number; end: number; text: string; level_db: number }[];
    loudness: { step_s: number; values: number[] };
    integrated_db: number;
    language: string;
    events: { kind: string; t: number; end?: number; detail: string }[];
  };
  cost: {
    calls: number;
    input_tokens: number;
    output_tokens: number;
    cost_usd: number;
    failures: number;
    by_stage: Record<string, { calls: number; cost_usd: number }>;
  };
  timings: Record<string, number>;
  errors: string[];
  previous_cut?: PreviousCut | null;
  series?: { name: string; characters: { cluster: string; name: string; similarity: number }[] } | null;
}

export type CarryStatus = "fixed" | "still_there" | "removed" | "unclear";

export interface PreviousCut {
  id: string;
  filename: string;
  similarity: number;
  counts: Record<CarryStatus, number>;
  notes: {
    prev_id: string;
    prev_t: number;
    t: number;
    anchored: boolean;
    category: Category;
    category_label: string;
    severity: Severity;
    description: string;
    status: CarryStatus;
    explanation: string;
  }[];
}

export interface StageState {
  label: string;
  status: "pending" | "running" | "done";
  detail: string;
  seconds?: number;
}

export interface Job {
  id: string;
  filename: string;
  status: "uploading" | "queued" | "running" | "done" | "error";
  created: number;
  started?: number;
  finished?: number;
  error?: string;
  progress?: {
    stage: string;
    stages: Record<string, StageState>;
    log: { t: number; stage: string; msg: string }[];
  };
  result?: Result;
  summary?: Result["summary"];
  duration?: number;
  cost_usd?: number;
  seconds?: number;
}

async function json<T>(r: Response): Promise<T> {
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`;
    try {
      const body = await r.json();
      if (body?.detail) msg = typeof body.detail === "string" ? body.detail : JSON.stringify(body.detail);
    } catch {
      /* keep status text */
    }
    throw new Error(msg);
  }
  return r.json() as Promise<T>;
}

export const api = {
  health: () => fetch("/api/health").then((r) => json<{ ok: boolean; llm: boolean }>(r)),
  list: () => {
    const ids = myReviews();
    return ids.length
      ? fetch(`/api/reviews?ids=${encodeURIComponent(ids.join(","))}`).then((r) => json<Job[]>(r))
      : Promise.resolve([] as Job[]);
  },
  get: (id: string) => fetch(`/api/reviews/${id}`, { cache: "no-store" }).then((r) => json<Job>(r)),
  videoUrl: (id: string) => `/api/reviews/${id}/video`,
  fileUrl: (id: string, rel: string) => `/api/reviews/${id}/files/${rel}`,
  upload(file: File, onProgress: (fraction: number) => void, previous = "auto"): Promise<{ id: string }> {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const form = new FormData();
      form.append("file", file);
      if (previous === "auto") form.append("candidates", myReviews().join(","));
      else if (previous !== "none") form.append("previous", previous);
      xhr.open("POST", "/api/reviews");
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      xhr.onload = () => {
        try {
          const body = JSON.parse(xhr.responseText || "{}");
          if (xhr.status >= 200 && xhr.status < 300) resolve(body);
          else reject(new Error(body.detail || `Upload failed (${xhr.status})`));
        } catch {
          reject(new Error(`Upload failed (${xhr.status})`));
        }
      };
      xhr.onerror = () => reject(new Error("The upload was interrupted. Check your connection and try again."));
      xhr.send(form);
    });
  },
};

/** Reviews are private to the browser that made or opened them; ids live only in localStorage. */
const KEY = "slate.reviews";
export function myReviews(): string[] {
  try {
    const v = JSON.parse(localStorage.getItem(KEY) || "[]");
    return Array.isArray(v) ? v.filter((x) => typeof x === "string") : [];
  } catch {
    return [];
  }
}
export function rememberReview(id: string): void {
  try {
    const ids = [id, ...myReviews().filter((x) => x !== id)].slice(0, 30);
    localStorage.setItem(KEY, JSON.stringify(ids));
  } catch {
    /* private mode: the list just stays empty */
  }
}

export const CATEGORIES: { key: Category; label: string; short: string }[] = [
  { key: "character", label: "Character consistency", short: "Character" },
  { key: "continuity", label: "Continuity", short: "Continuity" },
  { key: "visual", label: "Visual defect", short: "Visual" },
  { key: "audio", label: "Audio", short: "Audio" },
  { key: "story", label: "Story", short: "Story" },
];
