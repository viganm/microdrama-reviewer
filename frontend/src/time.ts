/** mm:ss.d (notes and lists) */
export function tc(t: number): string {
  const s = Math.max(0, t);
  const m = Math.floor(s / 60);
  const rest = s - m * 60;
  return `${String(m).padStart(2, "0")}:${rest.toFixed(1).padStart(4, "0")}`;
}

/** mm:ss:ff (transport readout, smart-slate style) */
export function tcFrames(t: number, fps = 30): string {
  const s = Math.max(0, t);
  const m = Math.floor(s / 60);
  const sec = Math.floor(s - m * 60);
  const f = Math.min(Math.floor((s - Math.floor(s)) * fps), Math.round(fps) - 1);
  return `${String(m).padStart(2, "0")}:${String(sec).padStart(2, "0")}:${String(f).padStart(2, "0")}`;
}

export function duration(t: number): string {
  const m = Math.floor(t / 60);
  const s = Math.round(t - m * 60);
  return m ? `${m}m ${String(s).padStart(2, "0")}s` : `${s}s`;
}

export function ago(epochSeconds: number): string {
  const d = Date.now() / 1000 - epochSeconds;
  if (d < 60) return "just now";
  if (d < 3600) return `${Math.floor(d / 60)} min ago`;
  if (d < 86400) return `${Math.floor(d / 3600)} h ago`;
  return new Date(epochSeconds * 1000).toLocaleDateString(undefined, { month: "short", day: "numeric" });
}
