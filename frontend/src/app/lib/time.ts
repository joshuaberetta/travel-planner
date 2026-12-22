/* Dates on a line: used by the timeline and the lines view. Whole days, in
   UTC, so a summer-time change can't shift a bar by an hour. */
export const DAY = 86_400_000;
export const utc = (iso: string) => Date.UTC(+iso.slice(0, 4), +iso.slice(5, 7) - 1, +iso.slice(8, 10));
export const iso = (ms: number) => new Date(ms).toISOString().slice(0, 10);
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export interface View { start: number; end: number }
export interface Tick { at: number; label: string }

export const MIN_SPAN = 7 * DAY;
export const MAX_SPAN = 3 * 366 * DAY;

export function clampView(v: View): View {
  const span = Math.min(MAX_SPAN, Math.max(MIN_SPAN, v.end - v.start));
  const mid = (v.start + v.end) / 2;
  return { start: mid - span / 2, end: mid + span / 2 };
}

/** Zoom by `factor` (below 1 zooms in), keeping the date under `at` (0 to 1 across) where it is. */
export function zoomView(v: View, factor: number, at = 0.5): View {
  const span = Math.min(MAX_SPAN, Math.max(MIN_SPAN, (v.end - v.start) * factor));
  const anchor = v.start + (v.end - v.start) * at;
  return { start: anchor - span * at, end: anchor + span * (1 - at) };
}

export const panView = (v: View, ms: number): View => ({ start: v.start + ms, end: v.end + ms });

function months(v: View, step: number): number[] {
  const d = new Date(v.start);
  let y = d.getUTCFullYear(), m = Math.floor(d.getUTCMonth() / step) * step;
  const out: number[] = [];
  for (;;) {
    const at = Date.UTC(y, m, 1);
    if (at > v.end) break;
    out.push(at);
    m += step;
    if (m > 11) { m -= 12; y += 1; }
  }
  return out;
}

function days(v: View, step: number): number[] {
  // Weeks start on a Monday; 1 Jan 1970 was a Thursday.
  const first = step === 7
    ? Math.floor((v.start - 4 * DAY) / (7 * DAY)) * 7 * DAY + 4 * DAY
    : Math.floor(v.start / DAY) * DAY;
  const out: number[] = [];
  for (let at = first; at <= v.end; at += step * DAY) out.push(at);
  return out;
}

/** Two rows of ticks that suit how far in the view is zoomed: years over
    months, months over weeks, or months over days. */
export function axis(v: View, width: number): { major: Tick[]; minor: Tick[]; unit: "day" | "week" | "month" | "quarter" } {
  const perDay = width / ((v.end - v.start) / DAY);
  const month = (at: number) => MONTHS[new Date(at).getUTCMonth()];
  const year = (at: number) => String(new Date(at).getUTCFullYear());
  const dayOf = (at: number) => String(new Date(at).getUTCDate());
  if (perDay >= 22) {
    return { unit: "day", major: months(v, 1).map((at) => ({ at, label: `${month(at)} ${year(at)}` })), minor: days(v, 1).map((at) => ({ at, label: dayOf(at) })) };
  }
  if (perDay >= 4.5) {
    return { unit: "week", major: months(v, 1).map((at) => ({ at, label: `${month(at)} ${year(at)}` })), minor: days(v, 7).map((at) => ({ at, label: dayOf(at) })) };
  }
  if (perDay >= 0.75) {
    return { unit: "month", major: months(v, 12).map((at) => ({ at, label: year(at) })), minor: months(v, 1).map((at) => ({ at, label: month(at) })) };
  }
  return { unit: "quarter", major: months(v, 12).map((at) => ({ at, label: year(at) })), minor: months(v, 3).map((at) => ({ at, label: month(at) })) };
}

/** Put spans into as few rows as it takes for none to touch. Returns each span's row. */
export function lanes<T>(items: T[], start: (t: T) => number, end: (t: T) => number, gap = 0): Map<T, number> {
  const ends: number[] = [];
  const out = new Map<T, number>();
  for (const item of [...items].sort((a, b) => start(a) - start(b) || end(b) - end(a))) {
    let row = ends.findIndex((e) => e + gap <= start(item));
    if (row < 0) row = ends.length;
    ends[row] = end(item);
    out.set(item, row);
  }
  return out;
}
