/* A decision as someone asked to compare it sees it: the question, the
   dates, each option's route. The owner is shown this same thing before
   asking anyone, so both pages draw it from here. */
import type { ReactNode } from "react";
import { t, tn, route } from "../../i18n";

export interface SharedStop { place: { name: string; country: string }; nights: number; start: string; end: string; dates: string }
export interface ForYou {
  clashes: { place: string; with: string; dates: string; nights: number }[];
  schengen: { days: number; limit: number; over: boolean; close: boolean } | null;
  people: { name: string; place: string; dates: string; where: string }[];
  friend_days: number;
}
export interface SharedOption {
  id: number; title: string; chosen: boolean; stops: SharedStop[]; nights: number; countries: string[]; km: number;
  preferred_by: number; for_you?: ForYou;
}
export interface SharedView {
  code: string; title: string; by: string; status: string; status_label: string; start: string; end: string; dates: string; nights: number | null;
  options: SharedOption[];
  your_preference: { option_id: number; comment: string } | null;
  your_suggestions: { id: number; title: string; note: string; status: string; status_label: string }[];
}

function Yours({ you }: { you: ForYou }) {
  const quiet = !you.clashes.length && !you.schengen && !you.people.length;
  return (
    <div className="shared-you">
      <h3>{t("For you")}</h3>
      {quiet && <p className="muted small">{t("Nothing in your own plans stands in the way.")}</p>}
      <ul className="plain small">
        {you.clashes.map((c, i) => <li key={i} className="bad">{t("You have {what} then ({dates})", { what: c.with, dates: c.dates })}</li>)}
        {you.schengen && <li className={you.schengen.over ? "bad" : ""}>{t("Your Schengen days would reach {days} of {limit}", { days: you.schengen.days, limit: you.schengen.limit })}</li>}
        {you.people.slice(0, 4).map((p, i) => <li key={i}>{t("{name} is near {place} ({dates})", { name: p.name, place: p.place, dates: p.dates })}</li>)}
      </ul>
      <p className="muted small">{t("Worked out from your own plans only.")}</p>
    </div>
  );
}

export function SharedOptions({ view, under }: { view: SharedView; under?: (o: SharedOption) => ReactNode }) {
  if (!view.options.length) return <p className="empty">{t("No options yet.")}</p>;
  return (
    <div className="compare-cols" style={{ "--cols": view.options.length } as React.CSSProperties}>
      {view.options.map((o) => (
        <article key={o.id} className={`card compare-col${o.chosen ? " lead" : ""}`}>
          <header>
            {o.chosen && <span className="verdict good"><span aria-hidden="true">✓</span> {t("Chosen")}</span>}
            <h2>{o.title}</h2>
            <p className="muted small">{route(o.stops.map((s) => s.place.name)) || t("No stops yet")}</p>
          </header>
          <ul className="plain small shared-stops">
            {o.stops.map((s, i) => <li key={i}><strong>{s.place.name}</strong> <span className="muted">{s.dates} · {tn("{n} night", "{n} nights", s.nights)}</span></li>)}
          </ul>
          <p className="muted small">
            {tn("{n} night", "{n} nights", o.nights)}
            {o.countries.length > 0 && ` · ${tn("{n} country", "{n} countries", o.countries.length)}`}
            {o.km > 0 && ` · ${t("{km} km between stops", { km: o.km.toLocaleString() })}`}
          </p>
          {o.preferred_by > 0 && <p className="small"><span className="tag">{tn("{n} would go for this", "{n} would go for this", o.preferred_by)}</span></p>}
          {o.for_you && <Yours you={o.for_you} />}
          {under?.(o)}
        </article>
      ))}
    </div>
  );
}

export function SharedHead({ view }: { view: SharedView }) {
  return (
    <header className="decide-head">
      <div>
        <p className="dswitch-kicker">{view.status_label} · {view.dates}{view.nights ? ` · ${tn("{n} night", "{n} nights", view.nights)}` : ""}</p>
        <h1>{view.title}</h1>
        <p className="muted">{t("{name} is deciding, and asked what you think.", { name: view.by })}</p>
      </div>
    </header>
  );
}
