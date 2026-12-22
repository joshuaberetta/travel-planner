import { type LinkRef, Out, Prose } from "./bits";
import { T, t } from "../../i18n";

export interface BookingData {
  id: number; kind: string; kind_label: string; icon: string; label: string; reference: string; when: string;
  provider: string; seat: string; link: string; notes: string; cost: string | null;
  edit_url: string | null; track_url: string | null; stay: LinkRef | null; trip: LinkRef | null;
}

export function Bookings({ list }: { list: BookingData[] }) {
  return (
    <ul className="bookings">
      {list.map((b) => (
        <li key={b.id} className="card booking">
          <div className="booking-head">
            <span className="kind" title={b.kind_label} aria-hidden="true">{b.icon}</span>
            <strong>{b.label}</strong>
            {b.reference && <code className="ref">{b.reference}</code>}
            <span className="spacer" />
            {b.edit_url && <a href={b.edit_url}>{t("Edit")}</a>}
          </div>
          <div className="small">
            {b.when}
            {b.provider && ` · ${b.provider}`}
            {b.seat && ` · ${b.seat}`}
            {b.cost && <> · {b.cost} {b.track_url && <a className="muted" href={b.track_url} title={t("Split it, mark it for reimbursement, or set a budget")}>{t("track")}</a>}</>}
            {b.link && <> · <Out href={b.link}>{t("Manage")}</Out></>}
          </div>
          {(b.stay || b.trip) && (
            <div className="small muted">
              {b.stay && <><T text="For <a>{label}</a>" a={<a href={b.stay.url} />} label={b.stay.label} /></>}
              {b.stay && b.trip && " · "}
              {b.trip && <a href={b.trip.url}>{b.trip.label}</a>}
            </div>
          )}
          <Prose text={b.notes} className="small" />
        </li>
      ))}
    </ul>
  );
}
