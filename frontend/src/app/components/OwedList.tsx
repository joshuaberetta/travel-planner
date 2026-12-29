/* What is owed back to you: each card is one label, so a tap anywhere on it
   ticks its box once. Its link stays a link. */
import { t, tn } from "../../i18n";

export interface Owed {
  id: number; date: string; description: string; amount: string; claimed: boolean;
  status: string; got?: string; work_for: string; details: string; receipts: number; url: string; edit_url: string;
}

export function OwedList({ items }: { items: Owed[] }) {
  return (
    <ul className="owed-list">
      {items.map((o) => (
        <li key={o.id}>
          <label className="card owed-pick">
            <span className="owed-main">
              {/* Named by what it is and who pays, not by all the card says. */}
              <input type="checkbox" name="ids" value={o.id} aria-labelledby={`owed-${o.id}`} aria-describedby={`owed-${o.id}-amount`} />
              <span id={`owed-${o.id}`}>
                <b>{o.description}</b> <span className="muted small">{o.date}</span>
                {(o.work_for || o.details) && <span className="muted small owed-details">{[o.work_for, o.details].filter(Boolean).join(" · ")}</span>}
              </span>
            </span>
            <span className="amount" id={`owed-${o.id}-amount`}>{o.amount}{o.got && <span className="muted small owed-details">{t("{amount} is back already", { amount: o.got })}</span>}</span>
            <span className={o.claimed ? "pill" : "pill cat-work"}>{o.claimed ? t("Asked for") : t("Not asked for yet")}</span>
            <span className={o.receipts ? "muted small" : "small error"}>{o.receipts ? tn("{n} receipt", "{n} receipts", o.receipts) : t("No receipt")}</span>
            <a className="small" href={o.url} aria-label={t("Details: {name}", { name: o.description })}>{t("Details")}</a>
          </label>
        </li>
      ))}
    </ul>
  );
}
