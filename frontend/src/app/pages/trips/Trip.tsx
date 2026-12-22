import { Fragment } from "react";
import { Bookings, type BookingData } from "@/components/Bookings";
import { Back, PageHead, Prose, plural } from "@/components/bits";
import { Icon } from "@/components/Icon";
import "../../../styles/group.css";
import { MoneySummary, type TotalsData } from "@/components/Money";
import { Form } from "@/lib/router";

interface EventData { id: number; title: string; dates: string; category: string; category_label: string; url?: string; place?: string }
interface Leg {
  id: number; label: string; url: string; dates: string; nights: number | null; person: string;
  gap_before: number; overlap_before: boolean; events: EventData[];
}
interface Props {
  trip: { id: number; title: string; notes: string; dates: string; stays: number; nights: number; approximate: boolean; places: string[]; countries: string[] };
  urls: { edit: string; delete: string; add_event: string; add_booking: string; add_expense: string; money: string };
  legs: Leg[];
  loose_events: EventData[];
  candidates: { id: number; label: string; dates: string; person: string; picked: boolean }[];
  bookings: BookingData[] | null;
  totals: TotalsData | null;
  group?: { shared: boolean; url: string; members: number; plus: boolean };
}

export default function Trip({ trip, urls, legs, loose_events, candidates, bookings, totals, group }: Props) {
  return (
    <>
      <Back href="/trips/">All trips</Back>
      <PageHead title={trip.title}>
        <a className="button secondary" href={urls.edit}>Edit</a>
        <a className="button danger" href={urls.delete}>Delete</a>
      </PageHead>

      <dl className="facts">
        <dt>When</dt><dd>{trip.dates || <span className="muted">No stays yet</span>}</dd>
        {legs.length > 0 && (
          <>
            <dt>Stays</dt><dd>{trip.stays} · {trip.approximate && "about "}{plural(trip.nights, "night")}</dd>
            <dt>Route</dt>
            <dd>{trip.places.join(" → ")}{trip.countries.length > 0 && <span className="muted"> ({trip.countries.join(", ")})</span>}</dd>
          </>
        )}
        {trip.notes && <><dt>Notes</dt><dd><Prose text={trip.notes} links /></dd></>}
        <dt>Visible to</dt><dd>{group?.shared ? "Only you. The group sees the group trip, not this page." : "Only you"}</dd>
      </dl>

      {group && (
        <div className="card group-card">
          <Icon name="people" />
          <div>
            <strong>{group.shared ? "This is a group trip" : "Plan it with others"}</strong>
            <div className="muted small">
              {group.shared
                ? `${plural(group.members, "person", "people")} on it. The shared route, tasks, ideas and feed are on the group page.`
                : `A shared route, tasks, ideas and a feed for the people you invite. You choose what they see${group.plus ? "" : "; starting one is part of Plus"}.`}
            </div>
          </div>
          <a className={group.shared ? "button" : "button secondary"} href={group.url}>{group.shared ? "Open" : "Start a group trip"}</a>
        </div>
      )}

      {legs.length > 0 && (
        <>
          <h2>Itinerary</h2>
          <ol className="legs">
            {legs.map((leg) => (
              <Fragment key={leg.id}>
                {leg.gap_before > 0 && <li className="gap muted small">{plural(leg.gap_before, "day")} with nothing planned</li>}
                {leg.overlap_before && <li className="gap error small">Overlaps the stay before</li>}
                <li className="card leg">
                  <div>
                    <strong><a href={leg.url}>{leg.label}</a></strong>{" "}
                    <span className="muted">{leg.dates}{leg.nights !== null && ` · ${plural(leg.nights, "night")}`}</span>
                    {leg.person && <span className="small"> · {leg.person}</span>}
                  </div>
                  {leg.events.length > 0 && (
                    <ul className="events small">
                      {leg.events.map((e) => (
                        <li key={e.id}><span className={`pill cat-${e.category}`}>{e.category_label}</span> {e.title} <span className="muted">{e.dates}</span></li>
                      ))}
                    </ul>
                  )}
                </li>
              </Fragment>
            ))}
          </ol>
        </>
      )}

      {loose_events.length > 0 && (
        <>
          <h2>Events on their own</h2>
          <ul className="events">
            {loose_events.map((e) => (
              <li key={e.id}>
                <span className={`pill cat-${e.category}`}>{e.category_label}</span> <a href={e.url}>{e.title}</a>{" "}
                <span className="muted">{e.dates}{e.place && ` · ${e.place}`}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="small"><a href={urls.add_event}>+ Event on its own</a> <span className="muted">(e.g. a day trip or a flight with no stay)</span></p>

      {bookings && totals && (
        <>
          <PageHead level={2} title="Bookings"><a className="button secondary small" href={urls.add_booking}>+ Booking</a></PageHead>
          {bookings.length ? <Bookings list={bookings} /> : <p className="muted">No bookings yet.</p>}
          <PageHead level={2} title="Budget">
            <a href={urls.money}>Details</a>
            <a className="button secondary small" href={urls.add_expense}>+ Budget or expense</a>
          </PageHead>
          <MoneySummary totals={totals} />
        </>
      )}

      <h2>Choose stays</h2>
      {candidates.length ? (
        <Form className="card" keepScroll>
          <p className="muted small">Your stays that aren't in another trip, newest first.</p>
          <div className="pick-list">
            {candidates.map((s) => (
              <label key={s.id}>
                <input type="checkbox" name="stays" value={s.id} defaultChecked={s.picked} />{" "}
                {s.label} <span className="muted small">{s.dates}{s.person && ` · ${s.person}`}</span>
              </label>
            ))}
          </div>
          <div className="form-actions"><button type="submit" className="button">Save stays</button></div>
        </Form>
      ) : (
        <p className="empty">No stays to add yet. <a href="/stays/new/">Add a stay</a> first.</p>
      )}
    </>
  );
}
