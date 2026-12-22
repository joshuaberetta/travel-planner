import { useId } from "react";

/** The mark: a route from one place to the next, as in static/img/icon.svg. */
export function Logo() {
  // Its own id: a page can hold two, and a fill borrowed from a hidden one doesn't paint.
  const fill = useId();
  return (
    <svg className="logo" viewBox="0 0 64 64" aria-hidden="true">
      <defs><linearGradient id={fill} x1="0" y1="0" x2="1" y2="1"><stop offset="0" stopColor="#4a7fe0" /><stop offset="1" stopColor="#2a55ae" /></linearGradient></defs>
      <rect width="64" height="64" rx="15" fill={`url(#${fill})`} />
      <path d="M15 45C17 23 34 14 49 19" fill="none" stroke="#fff" strokeWidth="5" strokeLinecap="round" strokeDasharray="0.1 9.6" opacity=".55" />
      <path d="M15 45C17 23 34 14 49 19" fill="none" stroke="#fff" strokeWidth="5" strokeLinecap="round" strokeDasharray="26 100" />
      <circle cx="15" cy="45" r="6.5" fill="#fff" />
      <circle cx="49" cy="19" r="6.5" fill="#f6b8d0" stroke="#fff" strokeWidth="3" />
    </svg>
  );
}
