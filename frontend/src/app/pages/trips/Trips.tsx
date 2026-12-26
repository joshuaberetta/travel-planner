import { Pager, type PagerData } from "@/components/Pager";
import { GroupTripCards, type GroupTripCard, type Invitation } from "@/components/GroupCards";
import { PageHead } from "@/components/bits";
import { TripCard, type TripCardData } from "@/components/Money";
import { T, t } from "../../../i18n";

interface Props { upcoming: TripCardData[]; past: TripCardData[]; pager?: PagerData | null; group_trips?: GroupTripCard[]; invitations?: Invitation[] }

export default function Trips({ upcoming, past, pager, group_trips = [], invitations = [] }: Props) {
  return (
    <>
      <PageHead title={t("Trips")}><a className="button" href="/trips/new/">{t("+ Trip")}</a></PageHead>
      <GroupTripCards trips={group_trips} invitations={invitations} />
      <p className="muted">
        {t("Group stays into one journey, like “UK in July”: the forum, then Wales. Only you see a trip, unless you make it a group trip; people who follow you see the stays as before.")}
      </p>
      <h2>{t("Upcoming")}</h2>
      {upcoming.length
        ? <div className="trip-grid">{upcoming.map((trip_) => <TripCard key={trip_.id} trip={trip_} />)}</div>
        : <p className="empty"><T text="No upcoming trips. <a>Start one</a>." a={<a href="/trips/new/" />} /></p>}
      {past.length > 0 && (
        <>
          <h2 id="past">{t("Past")}</h2>
          <div className="trip-grid">{past.map((trip_) => <TripCard key={trip_.id} trip={trip_} />)}</div>
          <Pager pager={pager} label={t("More past trips")} />
        </>
      )}
    </>
  );
}
