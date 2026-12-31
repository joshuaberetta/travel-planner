/* The freedom goal on the net worth page: how far it is, when it could be there
   at a low and at a high return, and what it would pay. */
import { type KeyboardEvent, type PointerEvent, useState } from "react";
import { money } from "@/components/CostForm";
import { number, t, T, tn } from "../i18n";
import { short, step } from "./Chart";

export interface Way { yearly: number; months: number | null; label: string; needed: number | null }
export interface Point { date: string; label: string; have: number | null; low: number | null; high: number | null }
export interface GoalData {
  amount: number; currency: string; have: number | null; from_label: string; age: number; monthly: number;
  target_label: string; target_date: string; ways: Way[]; share: number | null; pays: number | null;
  living: number | null; living_from: string; average_months: number; partly: boolean; income: number | null;
  left_by_living: number | null; left_by_budget: number | null; left_last_month: number | null;
  targets: { label: string; amount: number }[]; line: Point[];
}

const percent = (n: number) => number(n / 100, { style: "percent", maximumFractionDigits: 2 });
const sum = (n: number, currency: string) => <bdi>{money(n, currency)} {currency}</bdi>;

/** "3 years and 2 months", from months. */
export function long(months: number): string {
  const years = Math.floor(months / 12), rest = months % 12;
  const y = tn("{n} year", "{n} years", years), m = tn("{n} month", "{n} months", rest);
  return !years ? m : !rest ? y : t("{years} and {months}", { years: y, months: m });
}

export function Goal({ goal: g, url }: { goal: GoalData | null; url: string }) {
  if (!g) {
    return (
      <section className="card fw-goal">
        <h2>{t("Freedom goal")}</h2>
        <p>{t("An amount to have one day. You see when it could be there, from your checks and what you put in.")}</p>
        <p><a className="button secondary" href={url}>{t("Set a goal")}</a></p>
      </section>
    );
  }
  const part = g.have === null ? 0 : Math.min(1, Math.max(0, g.have / g.amount));
  const from = {
    typed: t("the cost of living you typed"), budget: t("your monthly budget"),
    spending: tn("your average spending over {n} whole month", "your average spending over {n} whole months", g.average_months),
  }[g.living_from];
  return (
    <section className="card fw-goal">
      <h2>{t("Freedom goal")}</h2>
      {g.have === null ? <p>{t("Add a check to see how far it is.")}</p> : (
        <>
          <p className="fw-big"><bdi>{money(g.have, g.currency)}</bdi> <small><T text="of {amount}" amount={sum(g.amount, g.currency)} /></small></p>
          <div className="fw-bar" aria-hidden="true"><span style={{ width: `${part * 100}%` }} /></div>
          <p className="muted small">{t("{part} of the way, with the accounts that count. From your check of {day}.", { part: number(part, { style: "percent", maximumFractionDigits: 0 }), day: g.from_label })}</p>
          {g.age > 0 && <p className="fw-old">{tn("That check is {n} day old. A new one makes this better.", "That check is {n} days old. A new one makes this better.", g.age)}</p>}
          <p><T text="With {monthly} put in every month:" monthly={sum(g.monthly, g.currency)} /></p>
          <div className="table-wrap">
            <table className="money fw-table fw-ways">
              <thead><tr><th>{t("Return a year")}</th><th>{t("There")}</th>{g.target_date && <th>{t("A month for {day}", { day: g.target_label })}</th>}</tr></thead>
              <tbody>
                {g.ways.map((w, n) => (
                  <tr key={n}>
                    <td><bdi>{percent(w.yearly)}</bdi></td>
                    <td>{w.months === null ? t("Not within 50 years") : w.months === 0 ? t("Now") : <>{w.label}<small className="muted">{long(w.months)}</small></>}</td>
                    {g.target_date && <td><bdi>{w.needed === null ? "" : money(w.needed, g.currency)}</bdi></td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {g.line.length > 1 && <Ahead goal={g} />}
        </>
      )}
      <p className="muted small">{t("A sum from your own numbers, in today's money. Not advice, and returns can be negative.")}</p>
      {g.pays !== null && g.share !== null && (
        <>
          <h3>{t("What it pays")}</h3>
          <p><T text="Taking out {share} a year, the goal pays {pays} a month." share={<bdi>{percent(g.share)}</bdi>} pays={sum(g.pays, g.currency)} />{" "}
            {g.living !== null && from && <T text="Your life costs {living} a month, from {source}." living={sum(g.living, g.currency)} source={from} />}</p>
          {g.living_from === "spending" && g.partly && <p className="muted small">{t("Some costs had no exchange rate and are not in it.")}</p>}
        </>
      )}
      {g.income !== null && g.left_by_living === null && g.left_by_budget === null && g.left_last_month === null && (
        <>
          <h3>{t("Left to put in")}</h3>
          <p className="muted"><T text="Nothing to take off what you earn yet. <a>Add what your life costs</a>, or set a monthly budget." a={<a href={url} />} /></p>
        </>
      )}
      {(g.left_by_living !== null || g.left_by_budget !== null || g.left_last_month !== null) && (
        <>
          <h3>{t("Left to put in")}</h3>
          <dl className="fw-split fw-left">
            {g.left_by_living !== null && <div><dt>{t("Income less what your life costs")}</dt><dd><bdi>{money(g.left_by_living, g.currency)}</bdi></dd></div>}
            {g.left_by_budget !== null && <div><dt>{t("Income less your budget")}</dt><dd><bdi>{money(g.left_by_budget, g.currency)}</bdi></dd></div>}
            {g.left_last_month !== null && <div><dt>{t("Income less last month's spending")}</dt><dd><bdi>{money(g.left_last_month, g.currency)}</bdi></dd></div>}
          </dl>
        </>
      )}
      {g.targets.length > 1 && (
        <details>
          <summary>{t("How the goal changed")}</summary>
          <ul>{g.targets.map((x) => <li key={x.label}>{x.label}: {sum(x.amount, g.currency)}</li>)}</ul>
        </details>
      )}
      <p><a href={url}>{t("Change the goal")}</a></p>
    </section>
  );
}

function Ahead({ goal }: { goal: GoalData }) {
  const [at, setAt] = useState<number | null>(null);
  const points = goal.line, day = (d: string) => Date.parse(d) / 86_400_000;
  const all = points.flatMap((p) => [p.have, p.low, p.high]).filter((n) => n !== null);
  // Enough to see the goal in, not the far end of a high return.
  const roof = Math.max(goal.amount * 1.15, ...points.map((p) => p.have ?? 0)), floor = Math.min(0, ...all);
  const by = step(roof - floor), top = Math.ceil(roof / by) * by, bottom = Math.floor(floor / by) * by;
  const first = day(points[0].date), last = day(points[points.length - 1].date), span = Math.max(1, last - first);
  const x = (d: string) => ((day(d) - first) / span) * 100, up = (n: number) => ((n - bottom) / (top - bottom)) * 100;
  const path = (key: "have" | "low" | "high") => points.filter((p) => p[key] !== null).map((p) => `${x(p.date)},${100 - up(p[key]!)}`);
  const low = path("low"), high = path("high");
  const ticks = Array.from({ length: Math.round((top - bottom) / by) + 1 }, (_, i) => bottom + i * by);
  const from = Number(points[0].date.slice(0, 4)), to = Number(points[points.length - 1].date.slice(0, 4));
  const every = Math.max(1, Math.ceil((to - from) / 5));
  const years = Array.from({ length: to - from }, (_, i) => from + 1 + i).filter((y) => (y - from) % every === 0 || every === 1);
  const shown = at === null ? null : points[at];
  const rtl = () => document.documentElement.dir === "rtl";
  const point = (ev: PointerEvent<HTMLDivElement>) => {
    const box = ev.currentTarget.getBoundingClientRect(), f = ((ev.clientX - box.left) / box.width) * 100, want = rtl() ? 100 - f : f;
    setAt(points.reduce((best, p, i) => (Math.abs(x(p.date) - want) < Math.abs(x(points[best].date) - want) ? i : best), 0));
  };
  const press = (ev: KeyboardEvent) => {
    const move = { ArrowRight: 1, ArrowLeft: -1 }[ev.key];
    if (!move) return;
    ev.preventDefault();
    const now = points.findIndex((p) => p.low !== null);
    setAt(Math.min(points.length - 1, Math.max(0, (at ?? now) + (rtl() ? -move : move))));
  };
  const [slow, fast] = goal.ways;
  const names = { have: t("Counts towards it"), low: t("At {rate} a year", { rate: percent(slow.yearly) }), high: t("At {rate} a year", { rate: percent(fast.yearly) }) };
  const keys = (["have", "low", "high"] as const).filter((k) => k !== "high" || slow.yearly !== fast.yearly);
  return (
    <figure className="fw-ahead">
      <ul className="chart-legend">
        {keys.map((k) => <li key={k}><span className={`fw-stroke ${k}`} />{names[k]}</li>)}
        <li><span className="fw-stroke goal" />{t("Goal")}</li>
      </ul>
      <div className="columns">
        <div className="columns-ticks" aria-hidden="true">{ticks.map((n) => <span key={n} style={{ bottom: `${up(n)}%` }}>{short(n)}</span>)}</div>
        <div className="fw-plot" role="group" tabIndex={0} aria-label={t("What counts towards the goal, and how it could go on. Use the arrow keys to read it.")}
          onPointerMove={point} onPointerDown={point} onPointerLeave={(ev) => { if (ev.pointerType === "mouse") setAt(null); }} onKeyDown={press} onBlur={() => setAt(null)}>
          {ticks.map((n) => <div key={n} className={`columns-grid${n === 0 ? " fw-zero" : ""}`} style={{ bottom: `${up(n)}%` }} />)}
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            <polygon className="range" points={[...low, ...high.toReversed()].join(" ")} />
            <polyline className="low" points={low.join(" ")} /><polyline className="high" points={high.join(" ")} />
            <polyline className="have" points={path("have").join(" ")} />
            <line className="goal" x1="0" x2="100" y1={100 - up(goal.amount)} y2={100 - up(goal.amount)} />
          </svg>
          {goal.target_date && x(goal.target_date) <= 100 && <span className="fw-when" style={{ insetInlineStart: `${x(goal.target_date)}%` }} />}
          {shown && (
            <>
              <span className="fw-at" style={{ insetInlineStart: `${x(shown.date)}%` }} />
              <div className="chart-tip" role="status" style={x(shown.date) < 50 ? { insetInlineEnd: 0 } : { insetInlineStart: 0 }}>
                <strong>{shown.label}</strong>
                {keys.map((k) => shown[k] !== null && !(k !== "have" && shown.have !== null) && <div key={k}><i className={`fw-stroke ${k}`} />{names[k]}<b><bdi>{money(shown[k], goal.currency)}</bdi></b></div>)}
              </div>
            </>
          )}
        </div>
        <div className="fw-names" aria-hidden="true">
          {years.map((y) => <span key={y} style={{ insetInlineStart: `${x(`${y}-01-01`)}%` }}>{y}</span>)}
        </div>
      </div>
    </figure>
  );
}
