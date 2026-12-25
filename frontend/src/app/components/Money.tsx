/* Money pieces shared by the dashboard, trips and the money page. */
import { t, tn, route } from "../../i18n";

export interface TotalsData {
  home: string; planned: string; actual: string; has_budget: boolean; over_budget: boolean;
  over: string; remaining: string; owed: string; upcoming?: string; not_converted: number;
}

/** Budget, spent, what's left and what work owes, as a row of cards. */
export function MoneySummary({ totals: sums }: { totals: TotalsData }) {
  const over = sums.over_budget ? " over" : "";
  return (
    <>
      <div className="money-cards">
        <div className="card stat"><span className="muted small">{t("Budget")}</span><strong>{sums.planned} {sums.home}</strong></div>
        <div className={`card stat${over}`}><span className="muted small">{t("Spent")}</span><strong>{sums.actual} {sums.home}</strong>
          {sums.upcoming && <span className="muted small">{t("{amount} of it for dates still to come", { amount: sums.upcoming })}</span>}</div>
        {sums.has_budget && (
          <div className={`card stat${over}`}>
            <span className="muted small">{sums.over_budget ? t("Over budget") : t("Left")}</span>
            <strong>{sums.over_budget ? sums.over : sums.remaining} {sums.home}</strong>
          </div>
        )}
        {sums.owed && <div className="card stat"><span className="muted small">{t("Work, to be paid back")}</span><strong>{sums.owed} {sums.home}</strong></div>}
      </div>
      {sums.not_converted > 0 && (
        <p className="small error">{tn("{n} item left out: no exchange rate available right now.", "{n} items left out: no exchange rate available right now.", sums.not_converted)}</p>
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
        {s.dates ? <>{s.dates} · {tn("{n} stay", "{n} stays", s.stays)} · {s.approximate ? tn("about {n} night", "about {n} nights", s.nights) : tn("{n} night", "{n} nights", s.nights)}</> : t("No stays yet")}
      </div>
      {s.places.length > 0 && <div className="small">{route(s.places)}</div>}
    </a>
  );
}

/** Save, Cancel and (when editing) Delete at the foot of a form. */
export function FormActions({ cancel, deleteUrl }: { cancel: string; deleteUrl?: string | null }) {
  return (
    <div className="form-actions">
      <button type="submit" className="button">{t("Save")}</button>
      <a href={cancel}>{t("Cancel")}</a>
      {deleteUrl && <><span className="spacer" /><a className="danger" href={deleteUrl}>{t("Delete")}</a></>}
    </div>
  );
}
