import { Findings, type FindingData } from "@/components/Finding";
import { Fragment } from "react";
import { Bookings, type BookingData, TravelDays, type TravelDay } from "@/components/Bookings";
import { Back, PageHead, Prose } from "@/components/bits";
import { Icon } from "@/components/Icon";
import "../../../styles/group.css";
import { BudgetCard, type BudgetData } from "@/components/Budget";
import { MoneySummary, type TotalsData } from "@/components/Money";
import { type PackingData, PackingCard } from "@/components/PackingCard";
import { OwnNote, type OwnNoteData, Together, type TogetherData } from "@/components/Together";
import "../../../styles/together.css";
import { Form } from "@/lib/router";
import { t, T, tn, route } from "../../../i18n";
import { StayPicks, type StayPick } from "./StayPicks";

interface EventData { id: number; title: string; dates: string; category: string; category_label: string; url?: string; place?: string }
interface Plan { id: number; icon: string; kind_label: string; name: string; where: string; day: string; when: string; party_size: number | null; url: string }
interface Leg {
  plans: Plan[];
  id: number; label: string; url: string; dates: string; nights: number | null; person: string;
  gap_before: number; overlap_before: boolean; events: EventData[]; travel_before: TravelDay[];
}
interface Props {
  trip: { id: number; title: string; notes: string; dates: string; stays: number; nights: number; approximate: boolean; places: string[]; countries: string[] };
  urls: { edit: string; delete: string; add_event: string; add_booking: string; add_expense: string; add_step: string; money: string };
  legs: Leg[];
  steps: FindingData[];
  travel_after: TravelDay[];
  travel_alone: TravelDay[];
  loose_events: EventData[];
  candidates: StayPick[];
  bookings: BookingData[] | null;
  totals: TotalsData | null;
  budget?: BudgetData | null;
  packing?: PackingData;
  together?: TogetherData;
  own_note?: OwnNoteData;
  group?: { shared: boolean; url: string; members: number; plus: boolean };
}

export default function Trip({ trip, urls, legs, steps, travel_after, travel_alone, loose_events, candidates, bookings, totals, budget, group, packing, together, own_note }: Props) {
  // First on a trip with no stays yet, where it is the next thing to do; else last.
  const choose = (
    <>
        <h2>{t("Choose stays")}</h2>
        {candidates.length ? (
          <Form className="card" keepScroll>
            <p className="muted small">{t("Your stays that aren't in another trip, newest first.")}</p>
            <StayPicks stays={candidates} />
            <div className="form-actions"><button type="submit" className="button">{t("Save stays")}</button></div>
          </Form>
        ) : (
          <p className="empty"><T text="No stays to add yet. <a>Add a stay</a> first." a={<a href="/stays/new/" />} /></p>
        )}
    </>
  );
  return (
    <>
      <Back href="/trips/">{t("All trips")}</Back>
      <PageHead title={trip.title}>
        <a className="button secondary" href={urls.edit}>{t("Edit")}</a>
        <a className="button danger" href={urls.delete}>{t("Delete")}</a>
      </PageHead>

      <dl className="facts">
        <dt>{t("When")}</dt><dd>{trip.dates || <span className="muted">{t("No stays yet")}</span>}</dd>
        {legs.length > 0 && (
          <>
            <dt>{t("Stays")}</dt><dd>{trip.stays} · {trip.approximate ? tn("about {n} night", "about {n} nights", trip.nights) : tn("{n} night", "{n} nights", trip.nights)}</dd>
            <dt>{t("Route")}</dt>
            <dd>{route(trip.places)}{trip.countries.length > 0 && <span className="muted"> ({trip.countries.join(", ")})</span>}</dd>
          </>
        )}
        {trip.notes && <><dt>{t("Notes")}</dt><dd><Prose text={trip.notes} /></dd></>}
        <dt>{t("Visible to")}</dt><dd>{group?.shared ? t("Only you. The group sees the group trip, not this page.") : together?.with.length ? t("You and {names}", { names: together.with.map((p) => p.name).join(", ") }) : t("Only you")}</dd>
      </dl>

      {together && <Together data={together} kind="trip" id={trip.id} remove={urls.delete} />}
      {own_note && <OwnNote {...own_note} />}

      {legs.length === 0 && choose}

      {group && (
        <div className="card group-card">
          <Icon name="people" />
          <div>
            <strong>{group.shared ? t("This is a group trip") : t("Plan it with others")}</strong>
            <div className="muted small">
              {group.shared
                ? tn("{n} person on it. The shared route, tasks, ideas and feed are on the group page.", "{n} people on it. The shared route, tasks, ideas and feed are on the group page.", group.members)
                : group.plus
                  ? t("A shared route, tasks, ideas and a feed for the people you invite. You choose what they see.")
                  : t("A shared route, tasks, ideas and a feed for the people you invite. You choose what they see; starting one is part of Plus.")}
            </div>
          </div>
          <a className={group.shared ? "button" : "button secondary"} href={group.url}>{group.shared ? t("Open") : t("Start a group trip")}</a>
        </div>
      )}

      <PageHead level={2} title={t("Your own steps")}><a className="button secondary small" href={urls.add_step}>{t("+ Step")}</a></PageHead>
      {steps.length > 0 ? <Findings list={steps} /> : <p className="muted small">{t("Nothing of your own to do for this trip yet.")}</p>}

      {packing && <PackingCard data={packing} />}

      {legs.length > 0 && (
        <>
          <h2>{t("Itinerary")}</h2>
          <ol className="legs">
            {legs.map((leg) => (
              <Fragment key={leg.id}>
                {leg.gap_before > 0 && <li className="gap muted small">{tn("{n} day with nothing planned", "{n} days with nothing planned", leg.gap_before)}</li>}
                {leg.overlap_before && <li className="gap error small">{t("Overlaps the stay before")}</li>}
                <TravelDays days={leg.travel_before} />
                <li className="card leg" data-opens={leg.url}>
                  <div>
                    <strong><a href={leg.url}>{leg.label}</a></strong>{" "}
                    <span className="muted">{leg.dates}{leg.nights !== null && ` · ${tn("{n} night", "{n} nights", leg.nights)}`}</span>
                    {leg.person && <span className="small"> · {leg.person}</span>}
                  </div>
                  {leg.plans.length > 0 && (
                    <ul className="plans small">
                      {leg.plans.map((p) => (
                        <li key={p.id} data-opens={p.url}>
                          <span aria-hidden="true">{p.icon}</span>{" "}
                          <span className="muted">{p.day}, {p.when}</span>{" "}
                          <a href={p.url}>{p.name}</a>
                          <span className="sr-only"> ({p.kind_label})</span>
                          {p.where && <span className="muted"> · {p.where}</span>}
                          {p.party_size !== null && <span className="muted"> · {t("for {n}", { n: p.party_size })}</span>}
                        </li>
                      ))}
                    </ul>
                  )}
                  {leg.events.length > 0 && (
                    <ul className="events small">
                      {leg.events.map((e) => (
                        <li key={e.id} data-opens={e.url}><span className={`pill cat-${e.category}`}>{e.category_label}</span> <a href={e.url}>{e.title}</a> <span className="muted">{e.dates}</span></li>
                      ))}
                    </ul>
                  )}
                </li>
              </Fragment>
            ))}
            <TravelDays days={travel_after} />
          </ol>
        </>
      )}
      {travel_alone.length > 0 && (
        <>
          <h2>{t("Itinerary")}</h2>
          <ol className="legs"><TravelDays days={travel_alone} /></ol>
        </>
      )}

      {loose_events.length > 0 && (
        <>
          <h2>{t("Events on their own")}</h2>
          <ul className="events">
            {loose_events.map((e) => (
              <li key={e.id} data-opens={e.url}>
                <span className={`pill cat-${e.category}`}>{e.category_label}</span> <a href={e.url}>{e.title}</a>{" "}
                <span className="muted">{e.dates}{e.place && ` · ${e.place}`}</span>
              </li>
            ))}
          </ul>
        </>
      )}
      <p className="small"><a href={urls.add_event}>{t("+ Event on its own")}</a> <span className="muted">{t("(e.g. a day trip or a flight with no stay)")}</span></p>

      {bookings && totals && (
        <>
          <PageHead level={2} title={t("Bookings")}><a className="button secondary small" href={urls.add_booking}>{t("+ Booking")}</a></PageHead>
          {bookings.length ? <Bookings list={bookings} /> : <p className="muted">{t("No bookings yet.")}</p>}
          <PageHead level={2} title={t("Budget")}>
            <a href={urls.money}>{t("Details")}</a>
            <a className="button secondary small" href={urls.add_expense}>{t("+ Expense")}</a>
          </PageHead>
          <MoneySummary totals={totals} />
          {budget && <BudgetCard budget={budget} />}
        </>
      )}

      {legs.length > 0 && choose}
    </>
  );
}
