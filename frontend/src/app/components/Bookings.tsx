import { type LinkRef, Out, Prose } from "./bits";
import { type StayCheck, StayChecks } from "./StayChecks";
import { T, t } from "../../i18n";

export interface BookingData {
  id: number; url: string; kind: string; kind_label: string; icon: string; label: string; reference: string; when: string;
  provider: string; seat: string; where: string; party_size: number | null; phone: string; stay_times: string[]; stay_checks?: StayCheck[]; link: string; notes: string; cost: string | null;
  edit_url: string | null; track_url: string | null; stay: LinkRef | null; trip: LinkRef | null;
  name: string; route: string; people: string[]; legs: { icon: string; route: string; when: string }[];
  cancel_by: string | null; cancel_ahead?: boolean; ticket_url: string | null;
  due?: { text: string; soon: boolean; passed: boolean } | null;
}

interface Part { type: "leg" | "wait"; kind: string; icon?: string; kind_label?: string; route?: string; when?: string; text?: string }
export interface TravelDay {
  date: string; day: string; route: string; from: string; to: string; legs_label: string; travellers_label: string;
  names: string[]; parts: Part[]; warnings: string[];
}

/** One day's transport as a journey: its legs in order, with the wait between bookings. */
export function TravelDays({ days }: { days: TravelDay[] }) {
  return (
    <>
      {days.map((d) => (
        <li key={d.date} className="card travel-day">
          <div>
            <strong>{t("Travel day")}</strong>{" "}
            <span className="muted">{d.day} · {d.from} – {d.to}</span>
          </div>
          <div className="small">
            {d.route && <>{d.route} · </>}{d.legs_label} · {d.travellers_label}
            {d.names.length > 1 && <span className="muted"> ({d.names.join(", ")})</span>}
          </div>
          <ol className="travel-parts small">
            {d.parts.map((p, i) => p.type === "leg"
              ? <li key={i}><span aria-hidden="true" title={p.kind_label}>{p.icon}</span> {p.route} <span className="muted">{p.when}</span></li>
              : <li key={i} className={`wait ${p.kind === "wait" ? "muted" : "error"}`}>{p.text}</li>)}
          </ol>
          {d.warnings.map((w) => <p key={w} className="error small">{w}</p>)}
        </li>
      ))}
    </>
  );
}

/** A booking in a line or two, for the page that lists them all: the rest is on its own page. */
export function BookingRows({ list }: { list: BookingData[] }) {
  return (
    <ul className="bookings short">
      {list.map((b) => (
        <li key={b.id} className="card booking" data-opens={b.url}>
          <div className="booking-head">
            <span className="kind" title={b.kind_label} aria-hidden="true">{b.icon}</span>
            <strong><a href={b.url}>{b.name}</a></strong>
            {b.reference && <code className="ref">{b.reference}</code>}
          </div>
          <div className="small">
            {b.when}
            {(b.route || b.where) && ` · ${b.route || b.where}`}
            {b.ticket_url && <> · <a href={b.ticket_url} target="_blank" rel="noreferrer">{t("Ticket")}</a></>}
          </div>
          {b.due && <div className={`small booking-due${b.due.soon || b.due.passed ? " soon" : ""}`}><strong>{b.due.text}</strong>{b.due.passed && <> <span className="pill late">{t("time has passed")}</span></>}</div>}
          {b.cancel_ahead && b.cancel_by && <div className="small muted"><T text="Free cancellation until {when}" when={b.cancel_by} /></div>}
        </li>
      ))}
    </ul>
  );
}

export function Bookings({ list }: { list: BookingData[] }) {
  return (
    <ul className="bookings">
      {list.map((b) => (
        <li key={b.id} className="card booking" data-opens={b.url}>
          <div className="booking-head">
            <span className="kind" title={b.kind_label} aria-hidden="true">{b.icon}</span>
            <strong><a href={b.url}>{b.name}</a></strong>
            {b.reference && <code className="ref">{b.reference}</code>}
            <span className="spacer" />
            {b.edit_url && <a href={b.edit_url}>{t("Edit")}</a>}
          </div>
          {b.due && <div className={`booking-due${b.due.soon || b.due.passed ? " soon" : ""}`}><strong>{b.due.text}</strong>{b.due.passed && <> <span className="pill late">{t("time has passed")}</span></>}</div>}
          {b.route && <div>{b.route}</div>}
          {b.legs.length > 0 && (
            <ol className="travel-parts small">
              {b.legs.map((l, i) => <li key={i}><span aria-hidden="true">{l.icon}</span> {l.route} <span className="muted">{l.when}</span></li>)}
            </ol>
          )}
          <div className="small">
            {b.when}
            {b.provider && ` · ${b.provider}`}
            {b.seat && ` · ${b.seat}`}
            {b.where && ` · ${b.where}`}
            {b.party_size !== null && ` · ${t("for {n}", { n: b.party_size })}`}
            {b.phone && <> · <a href={`tel:${b.phone.replace(/[^+\d]/g, "")}`}>{b.phone}</a></>}
            {b.cost && <> · {b.cost} {b.track_url && <a className="muted" href={b.track_url} title={t("Split it, mark it for reimbursement, or set a budget")}>{t("track")}</a>}</>}
            {b.link && <> · <Out href={b.link}>{t("Manage")}</Out></>}
            {b.ticket_url && <> · <a href={b.ticket_url} target="_blank" rel="noreferrer">{t("Ticket")}</a></>}
          </div>
          {b.stay_times.length > 0 && <div className="small muted">{b.stay_times.join(" · ")}</div>}
          <StayChecks checks={b.stay_checks} />
          {(b.people.length > 0 || b.cancel_by) && (
            <div className="small muted">
              {b.people.length > 0 && <T text="For {names}" names={b.people.join(", ")} />}
              {b.people.length > 0 && b.cancel_by && " · "}
              {b.cancel_by && <T text="Free cancellation until {when}" when={b.cancel_by} />}
            </div>
          )}
          {(b.stay || b.trip) && (
            <div className="small muted">
              {b.stay && <><T text="Stay: <a>{label}</a>" a={<a href={b.stay.url} />} label={b.stay.label} /></>}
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
