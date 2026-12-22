import { Bookings, type BookingData } from "@/components/Bookings";
import { Back, DeleteButton, Out, PageHead, type LinkRef, type PersonRef, Prose, Who, plural } from "@/components/bits";
import { Findings, type FindingData } from "@/components/Finding";
import { Briefs, type Brief, KnownMatches, type KnownMatch } from "@/components/Known";
import { WorldMap } from "@/components/WorldMap";

interface StayData {
  id: number; level: string; heading: string; person: PersonRef; companions: string[]; where: string; dates: string;
  nights: number | null; approximate: boolean; category: string | null; category_label: string; status: string;
  status_label: string; notes: string; trip: LinkRef | null; visibility: string; has_group_levels: boolean;
  map: { lat: number; lng: number; zoom: number; label: string; country: string };
}
interface EventData {
  id: number; title: string; link: string; dates: string; place: string; category: string; category_label: string;
  notes: string; edit_url: string | null; delete_url: string | null;
}
interface Props {
  stay: StayData;
  editable: boolean;
  urls: { edit: string; delete: string; add_event: string; add_booking: string } | null;
  events: EventData[] | null;
  findings: FindingData[];
  briefs: Brief[];
  bookings: BookingData[] | null;
  known: KnownMatch[] | null;
}

export default function Stay({ stay, editable, urls, events, findings, briefs, bookings, known }: Props) {
  return (
    <>
      <Back href="/stays/">All stays</Back>
      <PageHead title={stay.heading}>
        {urls && (
          <>
            <a className="button secondary" href={urls.edit}>Edit</a>
            <a className="button secondary" href={urls.add_event}>+ Event</a>
            <a className="button danger" href={urls.delete}>Delete</a>
          </>
        )}
      </PageHead>

      <div className="detail-grid">
        <dl className="facts">
          <dt>Who</dt><dd><Who person={stay.person} />{stay.companions.map((c) => `, ${c}`)}</dd>
          <dt>Where</dt><dd>{stay.where}</dd>
          <dt>When</dt>
          <dd>
            {stay.dates}
            {stay.nights !== null && <span className="muted"> ({stay.approximate && "about "}{plural(stay.nights, "night")})</span>}
            {stay.approximate && <><br /><span className="muted small">Dates not fixed yet</span></>}
          </dd>
          {stay.category && <><dt>Category</dt><dd><span className={`pill cat-${stay.category}`}>{stay.category_label}</span></dd></>}
          <dt>Status</dt><dd>{stay.status_label}</dd>
          {stay.trip && <><dt>Trip</dt><dd><a href={stay.trip.url}>{stay.trip.label}</a> <span className="muted small">(only you see this)</span></dd></>}
          {editable && (
            <>
              <dt>Visible to</dt>
              <dd>{stay.visibility}{stay.has_group_levels && urls && <span className="muted small"> (with group levels: <a href={urls.edit}>see the form</a>)</span>}</dd>
            </>
          )}
          {stay.notes && <><dt>Notes</dt><dd><Prose text={stay.notes} links /></dd></>}
        </dl>
        <WorldMap className="mini-map" label={`Map: ${stay.map.label}`} start={stay.map} countries={[stay.map.country]}
          pins={[{
            key: "here", lng: stay.map.lng, lat: stay.map.lat, label: stay.map.label, title: stay.map.label,
            ring: stay.person.colour, className: stay.category ? `cat-${stay.category}` : "",
          }]} />
      </div>

      {findings.length > 0 && (
        <>
          <h2>Before you go</h2>
          <Findings list={findings} />
          <p className="small"><a href="/todo/">Your whole list</a></p>
        </>
      )}

      {events && (
        <>
          <h2>Events</h2>
          {events.length ? (
            <ul className="events">
              {events.map((e) => (
                <li key={e.id}>
                  <span className={`pill cat-${e.category}`}>{e.category_label}</span>{" "}
                  <strong>{e.link ? <Out href={e.link}>{e.title}</Out> : e.title}</strong>{" "}
                  <span className="muted">{e.dates}{e.place && ` · ${e.place}`}</span>
                  <Prose text={e.notes} className="small" links />
                  {e.edit_url && <> <a href={e.edit_url}>Edit</a></>}
                  {e.delete_url && <> <DeleteButton to={e.delete_url} ask={`Delete ${e.title}?`} /></>}
                </li>
              ))}
            </ul>
          ) : (
            <p className="muted">No events.{urls && <> <a href={urls.add_event}>Add a conference, wedding, training…</a></>}</p>
          )}
        </>
      )}

      {bookings && (editable ? (
        <>
          <PageHead level={2} title="Bookings">{urls && <a className="button secondary small" href={urls.add_booking}>+ Booking</a>}</PageHead>
          {bookings.length ? <Bookings list={bookings} /> : <p className="muted">Nothing booked for this stay yet. Only you see bookings.</p>}
        </>
      ) : (
        <><h2>Bookings</h2><Bookings list={bookings} /></>
      ))}

      {briefs.length > 0 && <><h2>About this place</h2><Briefs list={briefs} /></>}

      {known && (
        <>
          <h2>People you know near here</h2>
          {known.length ? <KnownMatches list={known} />
            : <p className="muted">Nobody yet. Add where friends and colleagues are based from the <a href="/people/">People</a> page; only you see it.</p>}
        </>
      )}
    </>
  );
}
