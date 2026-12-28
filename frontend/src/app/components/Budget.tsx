/* A budget against what was spent: one bar per line. On Money and on a trip. */
import { t, T, tn } from "../../i18n";

export interface BudgetLine {
  key: string; label: string; overall: boolean; amount: string; spent: string; booked: string; left: string;
  over: boolean; near: boolean; used_up?: boolean; inside: string; spent_part: number; booked_part: number;
}
export interface BudgetData {
  edit_url: string; trip: boolean; lines: BudgetLine[]; currency?: string; month?: string; per_day?: string;
  days_left?: number; not_converted?: number; over_allocated?: string; coming_back?: string;
  prev_url?: string; next_url?: string; past?: boolean; empty_month?: boolean;
}

/** To the month before and after: a budget is kept month by month. */
export function MonthLinks({ prev, next }: { prev?: string; next?: string }) {
  if (!prev && !next) return null;
  return (
    <p className="budget-months small">
      {prev ? <a href={prev}>{t("← Earlier month")}</a> : <span />}
      {next && <a href={next}>{t("Later month →")}</a>}
    </p>
  );
}

function Bar({ line, currency }: { line: BudgetLine; currency: string }) {
  const label = line.overall ? t("In all") : line.label;
  const state = line.over ? " over" : line.near ? " near" : "";
  return (
    <li className={`budget-line${state}${line.overall ? " overall" : ""}${line.inside ? " inside" : ""}`}>
      <div className="budget-head">
        <span className="budget-name">{label}
          {line.inside && <small className="muted"> {t("part of {category}", { category: line.inside })}</small>}</span>
        <span className="budget-left">
          {line.over
            ? <strong>{t("{amount} {currency} over", { amount: line.left, currency })}</strong>
            : <><strong>{line.left} {currency}</strong> {t("left")}</>}
          {line.used_up ? <span className="pill budget-pill">{t("All used")}</span> : line.near && <span className="pill budget-pill">{t("Nearly used")}</span>}
        </span>
      </div>
      <div className="budget-bar" role="img" aria-label={t("{spent} of {amount} {currency} spent", { spent: line.spent, amount: line.amount, currency })}>
        <span className="spent" style={{ width: `${line.spent_part}%` }} />
        <span className="booked" style={{ width: `${line.booked_part}%` }} />
      </div>
      <div className="muted small">
        <T text="{spent} of {amount} {currency} spent" spent={line.spent} amount={line.amount} currency={currency} />
        {line.booked && <> · {t("{amount} booked for days to come", { amount: line.booked })}</>}
      </div>
    </li>
  );
}

/** The budget card. Without a budget, only a small way to set one. */
export function BudgetCard({ budget }: { budget: BudgetData }) {
  if (budget.lines.length === 0 && budget.empty_month) {
    return (
      <section className="card budget" aria-labelledby="budget-title">
        <h2 id="budget-title">{t("{month} budget", { month: budget.month ?? "" })}</h2>
        <p className="muted small">{t("No budget was set for this month.")}</p>
        <MonthLinks prev={budget.prev_url} next={budget.next_url} />
      </section>
    );
  }
  if (budget.lines.length === 0) {
    return (
      <p className="budget-none">
        <a className="button secondary small" href={budget.edit_url}>{budget.trip ? t("Set a budget for this trip") : t("Set a monthly budget")}</a>
      </p>
    );
  }
  const currency = budget.currency ?? "";
  return (
    <section className="card budget" aria-labelledby="budget-title">
      <div className="budget-top">
        <h2 id="budget-title">{budget.trip ? t("Trip budget") : t("{month} budget", { month: budget.month ?? "" })}</h2>
        {!budget.past && <a className="small" href={budget.edit_url}>{t("Change")}</a>}
      </div>
      <ul className="budget-lines">
        {budget.lines.map((line) => <Bar key={line.key || "all"} line={line} currency={currency} />)}
      </ul>
      {budget.per_day && (
        <p className="small">
          {tn("About {amount} {currency} a day for the {n} day left.", "About {amount} {currency} a day for the {n} days left.", budget.days_left ?? 0, { amount: budget.per_day, currency })}
        </p>
      )}
      {budget.over_allocated && (
        <p className="muted small">{t("The categories add up to {amount} {currency} more than the total.", { amount: budget.over_allocated, currency })}</p>
      )}
      {budget.coming_back && (
        <p className="muted small">{t("{amount} {currency} of what was paid here is coming back, not counted.", { amount: budget.coming_back, currency })}</p>
      )}
      {!budget.trip && <p className="muted small">{t("Each thing counts in the month it is for, whichever way the list below is read.")}</p>}
      {!budget.trip && <MonthLinks prev={budget.prev_url} next={budget.next_url} />}
      {(budget.not_converted ?? 0) > 0 && (
        <p className="small error">{tn("{n} item left out: no exchange rate available right now.", "{n} items left out: no exchange rate available right now.", budget.not_converted ?? 0)}</p>
      )}
    </section>
  );
}
