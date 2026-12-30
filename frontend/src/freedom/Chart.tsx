/* Net worth over time: a column for each check, where its day falls, stacked by
   kind of account. Debts hang below the line, so what stands above it less what
   hangs below is the total, marked with a short line across. */
import { type KeyboardEvent, type PointerEvent, useState } from "react";
import { money } from "@/components/CostForm";
import { number, t } from "../i18n";
import type { State } from "./Worth";

const KINDS = ["invested", "locked", "cash", "owed", "debt"] as const;
const DAY = 86_400_000;
const key = (k: string) => ({ "--k": `var(--fw-${k})` }) as React.CSSProperties;
export const short = (n: number) => {
  const size = Math.abs(n);
  const [by, unit] = size >= 1e6 ? [1e6, "M"] : size >= 1e4 ? [1e3, "K"] : [1, ""];
  return number(n / by, { maximumFractionDigits: by === 1e6 ? 1 : 0 }) + unit;
};

/** The round step that covers `span` in about four. */
export function step(span: number): number {
  const rough = span / 4 || 1, unit = 10 ** Math.floor(Math.log10(rough));
  return ([1, 2, 2.5, 5, 10].find((m) => m * unit >= rough) ?? 10) * unit;
}

export function Chart({ checks, currency, names }: { checks: State[]; currency: string; names: Record<string, string> }) {
  const [at, setAt] = useState<number | null>(null);
  const above = (c: State) => KINDS.reduce((a, k) => a + Math.max(0, c.kinds[k]), 0);
  const below = (c: State) => KINDS.reduce((a, k) => a + Math.max(0, -c.kinds[k]), 0);
  const high = Math.max(...checks.map(above), 0), low = Math.max(...checks.map(below), 0);
  const by = step(high + low), top = Math.ceil(high / by) * by || by, bottom = Math.ceil(low / by) * by;
  const all = top + bottom, pct = (n: number) => `${(n / all) * 100}%`;
  const ticks = Array.from({ length: Math.round(all / by) + 1 }, (_, i) => i * by - bottom);
  const time = (c: State) => Date.parse(c.date) / DAY;
  const first = time(checks[0]), span = Math.max(1, time(checks[checks.length - 1]) - first);
  // Half a column of room at both ends.
  const on = (day: number) => 0.04 + 0.92 * ((day - first) / span);
  const x = (c: State) => on(time(c));
  const near = Math.min(...checks.slice(1).map((c, i) => x(c) - x(checks[i])));
  const used = KINDS.filter((k) => checks.some((c) => c.kinds[k] !== 0));
  const shown = at === null ? null : checks[at];

  const point = (ev: PointerEvent<HTMLDivElement>) => {
    const box = ev.currentTarget.getBoundingClientRect();
    let f = (ev.clientX - box.left) / box.width;
    if (document.documentElement.dir === "rtl") f = 1 - f;
    setAt(checks.reduce((best, c, i) => (Math.abs(x(c) - f) < Math.abs(x(checks[best]) - f) ? i : best), 0));
  };
  const press = (ev: KeyboardEvent) => {
    const turn = document.documentElement.dir === "rtl" ? -1 : 1;
    const by = { ArrowRight: turn, ArrowLeft: -turn }[ev.key];
    if (!by) return;
    ev.preventDefault();
    setAt(Math.min(checks.length - 1, Math.max(0, (at ?? checks.length - 1) + by)));
  };
  // Where each year starts, with room for its name on a phone.
  const from = Number(checks[0].date.slice(0, 4)), to = Number(checks[checks.length - 1].date.slice(0, 4));
  const every = Math.max(1, Math.ceil((0.13 * span) / 365 / 0.92));
  const years = Array.from({ length: to - from }, (_, i) => to - i).filter((_, i) => i % every === 0)
    .map((y) => ({ y, at: on(Date.UTC(y, 0, 1) / DAY) }));
  return (
    <figure className="chart card fw-chart">
      <h2>{t("Over time")}</h2>
      <ul className="chart-legend">
        {used.map((k) => <li key={k}><span className={`chart-key fw-${k}`} style={key(k)} />{names[k]}</li>)}
        <li><span className="fw-total-key" />{t("Total")}</li>
      </ul>
      <div className="columns">
        <div className="columns-ticks" aria-hidden="true">
          {ticks.map((n) => <span key={n} style={{ bottom: pct(n + bottom) }}>{short(n)}</span>)}
        </div>
        <div className="fw-plot" role="group" tabIndex={0} aria-label={t("Net worth on each check. Use the arrow keys to read them; the table below has the same figures.")}
          onPointerMove={point} onPointerDown={point} onPointerLeave={(ev) => { if (ev.pointerType === "mouse") setAt(null); }} onKeyDown={press} onBlur={() => setAt(null)}>
          {ticks.map((n) => <div key={n} className={`columns-grid${n === 0 ? " fw-zero" : ""}`} style={{ bottom: pct(n + bottom) }} />)}
          {checks.map((c, i) => (
            <div key={c.url} className={`fw-col${at === i ? " on" : ""}`} style={{ insetInlineStart: `${x(c) * 100}%`, width: `clamp(2px, ${near * 62}%, 24px)` }}>
              <Side parts={KINDS.filter((k) => c.kinds[k] > 0).map((k) => [k, c.kinds[k]])} from={bottom} up all={all} />
              <Side parts={KINDS.filter((k) => c.kinds[k] < 0).map((k) => [k, -c.kinds[k]])} from={bottom} all={all} />
              <span className="fw-total" style={{ bottom: pct(c.total + bottom) }} />
            </div>
          ))}
          {shown && (
            <div className="chart-tip" role="status" style={x(shown) < 0.5 ? { insetInlineStart: `${x(shown) * 100}%` } : { insetInlineEnd: `${100 - x(shown) * 100}%` }}>
              <strong>{shown.label}</strong>
              {used.map((k) => <div key={k}><i style={key(k)} />{names[k]}<b><bdi>{money(shown.kinds[k], currency)}</bdi></b></div>)}
              <div className="tip-total">{t("Total")}<b><bdi>{money(shown.total, currency)}</bdi></b></div>
            </div>
          )}
        </div>
        <div className="fw-names" aria-hidden="true">
          {years.length > 0
            ? years.map(({ y, at: spot }) => <span key={y} style={{ insetInlineStart: `${spot * 100}%` }}>{y}</span>)
            : [checks[0], checks[checks.length - 1]].map((c, i) => <span key={c.date} className={i ? "end" : "start"}>{c.label}</span>)}
        </div>
      </div>
    </figure>
  );
}

function Side({ parts, from, up, all }: { parts: [string, number][]; from: number; up?: boolean; all: number }) {
  const line = (from / all) * 100;
  return (
    <span className={`fw-side${up ? " up" : ""}`} style={up ? { bottom: `${line}%`, height: `${100 - line}%` } : { bottom: 0, height: `${line}%` }}>
      {parts.map(([k, n]) => <span key={k} className={`fw-part fw-${k}`} style={{ height: `${(n / (up ? all - from : from)) * 100}%`, ...key(k) }} />)}
    </span>
  );
}
