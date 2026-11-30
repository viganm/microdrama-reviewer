import type { ReactNode } from "react";
import { Link } from "react-router-dom";

export function Mark() {
  return (
    <svg width="22" height="20" viewBox="0 0 22 20" aria-hidden="true">
      <path d="M1 7h20v12H1z" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M1 7 2 1.5l19.5 3.2-.6 2.3" fill="none" stroke="currentColor" strokeWidth="1.5" />
      <path d="M6 2.3 4.6 7M11 3.1 9.6 7M16 4 14.6 7" stroke="currentColor" strokeWidth="1.5" />
      <path d="M4 11h6M4 14.5h10" stroke="#ff4a3d" strokeWidth="1.5" />
    </svg>
  );
}

export function Strip({ children, actions }: { children?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="strip">
      <Link to="/" className="mark" aria-label="Slate, new review">
        <Mark />
        <b>SLATE</b>
      </Link>
      <div className="cells">{children}</div>
      {actions && <div className="actions">{actions}</div>}
    </header>
  );
}

export function Cell({ label, children, grow, led }: { label: string; children: ReactNode; grow?: boolean; led?: boolean }) {
  return (
    <div className={`cell${grow ? " grow" : ""}`}>
      <span className="label">{label}</span>
      <span className={`value${led ? " led" : ""}`}>{children}</span>
    </div>
  );
}

export function Stick() {
  return (
    <div className="stick" aria-hidden="true">
      {Array.from({ length: 10 }, (_, i) => (
        <i key={i} />
      ))}
    </div>
  );
}
