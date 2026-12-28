import { useState } from "react";
import { t, T } from "../../i18n";

export interface ChartData {
  months: { label: string; name: string; personal: number; shared: number; work: number }[];
  categories: { label: string; value: number }[];
}

const KINDS = ["personal", "shared", "work"] as const;
// Figures in the reader's language: 1,234.50 or 1 234,50.
const lang = () => document.documentElement.lang || "en";
const money = (n: number) => n.toLocaleString(lang(), { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const short = (n: number) => (n >= 10000 ? `${Math.round(n / 1000)}K` : n.toLocaleString(lang(), { maximumFractionDigits: 0 }));

/** A round number at or above `n`, so the axis ends on a clean tick. */
/** A month's first letter: Arabic dates come wrapped in invisible direction marks. */
const first = (label: string) => Array.from(label.replace(/[\u200e\u200f\u202a-\u202e\u2066-\u2069]/g, ""))[0] ?? "";

function ceiling(n: number): number {
  if (n <= 0) return 1;
  const unit = 10 ** Math.floor(Math.log10(n));
  return ([1, 2, 2.5, 5, 10].find((m) => m * unit >= n) ?? 10) * unit;
}

/** Spending per month, each column stacked by kind; the same figures as a table underneath. */
function Months({ months, home }: { months: ChartData["months"]; home: string }) {
  const [at, setAt] = useState<number | null>(null);
  const names: Record<(typeof KINDS)[number], string> = { personal: t("Only mine"), shared: t("Shared"), work: t("Work") };
  const sum = (m: ChartData["months"][number]) => m.personal + m.shared + m.work;
  const top = ceiling(Math.max(...months.map(sum)));
  const shown = at === null ? null : months[at];
  // The tooltip hangs over its column, and leans inwards near either edge.
  const lean = at === null ? {} : at < months.length / 3 ? { insetInlineStart: 0 } : at >= (months.length * 2) / 3 ? { insetInlineEnd: 0 } : { insetInlineStart: "50%", transform: "translateX(-50%)" };
  return (
    <figure className="chart card">
      <h2>{t("Spending by month")}</h2>
      <p className="muted small chart-note"><T text="Your share, in {home}. Money that work pays back is left out." home={home} /></p>
      <ul className="chart-legend">
        {KINDS.map((k) => <li key={k}><span className="chart-key" style={{ "--k": `var(--kind-${k})` } as React.CSSProperties} />{names[k]}</li>)}
      </ul>
      <div className="columns">
        <div className="columns-ticks" aria-hidden="true">
          {[1, 0.5, 0].map((f) => <span key={f} style={{ bottom: `${f * 100}%` }}>{short(top * f)}</span>)}
        </div>
        <div className="columns-plot" onPointerLeave={() => setAt(null)}>
          {[1, 0.5].map((f) => <div key={f} className="columns-grid" style={{ bottom: `${f * 100}%` }} />)}
          {months.map((m, i) => (
            <button type="button" key={m.name} className="column" onPointerEnter={() => setAt(i)} onFocus={() => setAt(i)} onBlur={() => setAt(null)}
              aria-label={t("{month}: {amount} {home}", { month: m.name, amount: money(sum(m)), home })}>
              {KINDS.filter((k) => m[k] > 0).map((k) => (
                <span key={k} className="column-part" style={{ height: `${(m[k] / top) * 100}%`, "--k": `var(--kind-${k})` } as React.CSSProperties} />
              ))}
              {at === i && shown && (
                <span className="chart-tip" role="status" style={lean}>
                  <strong>{shown.name}</strong>
                  {KINDS.map((k) => <div key={k}><i style={{ "--k": `var(--kind-${k})` } as React.CSSProperties} />{names[k]}<b>{money(shown[k])}</b></div>)}
                  <div className="tip-total">{t("Total")}<b>{money(sum(shown))}</b></div>
                </span>
              )}
            </button>
          ))}
        </div>
        <div className="columns-names" aria-hidden="true">{months.map((m) => <span key={m.name}>{months.length > 8 ? first(m.label) : m.label}</span>)}</div>
      </div>
      <details className="chart-table">
        <summary>{t("Show as a table")}</summary>
        <div className="table-wrap">
          <table className="money">
            <thead><tr><th>{t("Month")}</th>{KINDS.map((k) => <th key={k}>{names[k]}</th>)}<th>{t("Total")}</th></tr></thead>
            <tbody>
              {months.filter((m) => sum(m) > 0).map((m) => (
                <tr key={m.name}><td>{m.name}</td>{KINDS.map((k) => <td key={k}>{money(m[k])}</td>)}<td>{money(sum(m))}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}

/** Where the money went: one bar per category, largest first, each with its amount and share. */
function Categories({ categories, home }: { categories: ChartData["categories"]; home: string }) {
  const total = categories.reduce((a, c) => a + c.value, 0);
  const top = Math.max(...categories.map((c) => c.value));
  return (
    <figure className="chart card">
      <h2>{t("Where it went")}</h2>
      <p className="muted small chart-note"><T text="By category, largest first, in {home}." home={home} /></p>
      <ul className="ranked">
        {categories.map((c) => (
          <li key={c.label}>
            <span className="ranked-name">{c.label}</span>
            <span className="ranked-track">
              <span className="ranked-bar" style={{ width: `calc((100% - 8.5rem) * ${c.value / top})` }} />
              <span className="ranked-value">{money(c.value)} <span className="muted small">{Math.round((c.value / total) * 100)}%</span></span>
            </span>
          </li>
        ))}
      </ul>
    </figure>
  );
}

export function MoneyCharts({ charts, home }: { charts: ChartData; home: string }) {
  const any = charts.categories.length > 0;
  if (!any) return null;
  return (
    <section className="money-charts" aria-label={t("Charts")}>
      {charts.months.length > 1 && <Months months={charts.months} home={home} />}
      <Categories categories={charts.categories} home={home} />
    </section>
  );
}
