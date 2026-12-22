/* Money pieces shared by the dashboard, trips and the money page. */
import { plural } from "./bits";

export interface TotalsData {
  home: string; planned: string; actual: string; has_budget: boolean; over_budget: boolean;
  over: string; remaining: string; owed: string; not_converted: number;
}

/** Budget, spent, what's left and what work owes, as a row of cards. */
export function MoneySummary({ totals: t }: { totals: TotalsData }) {
  const over = t.over_budget ? " over" : "";
  return (
    <>
      <div className="money-cards">
        <div className="card stat"><span className="muted small">Budget</span><strong>{t.planned} {t.home}</strong></div>
        <div className={`card stat${over}`}><span className="muted small">Spent</span><strong>{t.actual} {t.home}</strong></div>
        {t.has_budget && (
          <div className={`card stat${over}`}>
            <span className="muted small">{t.over_budget ? "Over budget" : "Left"}</span>
            <strong>{t.over_budget ? t.over : t.remaining} {t.home}</strong>
          </div>
        )}
        {t.owed && <div className="card stat"><span className="muted small">Work, to be paid back</span><strong>{t.owed} {t.home}</strong></div>}
      </div>
      {t.not_converted > 0 && (
        <p className="small error">{plural(t.not_converted, "item")} left out: no exchange rate available right now.</p>
      )}
    </>
  );
}

export interface TripCardData {
  id: number; title: string; url: string; dates: string; stays: number; nights: number; approximate: boolean; places: string[];
}

export function TripCard({ trip: s }: { trip: TripCardData }) {
  return (
    <a className="card trip-card" href={s.url}>
      <strong>{s.title}</strong>
      <div className="muted small">
        {s.dates ? <>{s.dates} · {plural(s.stays, "stay")} · {s.approximate && "about "}{plural(s.nights, "night")}</> : "No stays yet"}
      </div>
      {s.places.length > 0 && <div className="small">{s.places.join(" → ")}</div>}
    </a>
  );
}

/** Save, Cancel and (when editing) Delete at the foot of a form. */
export function FormActions({ cancel, deleteUrl }: { cancel: string; deleteUrl?: string | null }) {
  return (
    <div className="form-actions">
      <button type="submit" className="button">Save</button>
      <a href={cancel}>Cancel</a>
      {deleteUrl && <><span className="spacer" /><a className="danger" href={deleteUrl}>Delete</a></>}
    </div>
  );
}
