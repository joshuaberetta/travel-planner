import { GroupTripCards, type GroupTripCard, type Invitation } from "@/components/GroupCards";
import { PageHead } from "@/components/bits";
import { TripCard, type TripCardData } from "@/components/Money";

interface Props { upcoming: TripCardData[]; past: TripCardData[]; group_trips?: GroupTripCard[]; invitations?: Invitation[] }

export default function Trips({ upcoming, past, group_trips = [], invitations = [] }: Props) {
  return (
    <>
      <PageHead title="Trips"><a className="button" href="/trips/new/">+ Trip</a></PageHead>
      <GroupTripCards trips={group_trips} invitations={invitations} />
      <p className="muted">
        Group stays into one journey, like “UK in July”: the forum, then Wales. Only you see a trip, unless you make it a
        group trip; people who follow you see the stays as before.
      </p>
      <h2>Upcoming</h2>
      {upcoming.length
        ? <div className="trip-grid">{upcoming.map((t) => <TripCard key={t.id} trip={t} />)}</div>
        : <p className="empty">No upcoming trips. <a href="/trips/new/">Start one</a>.</p>}
      {past.length > 0 && (
        <>
          <h2>Past</h2>
          <div className="trip-grid">{past.map((t) => <TripCard key={t.id} trip={t} />)}</div>
        </>
      )}
    </>
  );
}
