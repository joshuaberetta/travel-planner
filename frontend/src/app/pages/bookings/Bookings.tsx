import { Pager, type PagerData } from "@/components/Pager";
import { Bookings as BookingList, type BookingData } from "@/components/Bookings";
import { PageHead } from "@/components/bits";
import { T, t } from "../../../i18n";

export default function Bookings({ upcoming, past, past_total, pager }: { upcoming: BookingData[]; past: BookingData[]; past_total: number; pager?: PagerData | null }) {
  return (
    <>
      <PageHead title={t("Bookings")}><a className="button" href="/bookings/new/">{t("+ Booking")}</a></PageHead>
      <p className="muted">
        {t("Flights, trains, buses, car hire, lodging and tickets, with their references and times where they happen. Only you see bookings, and followers you gave Full.")}
      </p>
      <h2>{t("Upcoming")}</h2>
      {upcoming.length ? <BookingList list={upcoming} />
        : <p className="empty"><T text="Nothing booked ahead. <a>Add a booking</a>." a={<a href="/bookings/new/" />} /></p>}
      {past.length > 0 && (
        <details className="past" id="past" open={Boolean(pager && pager.page > 1) || undefined}>
          <summary><h2><T text="Past ({count})" count={past_total} /></h2></summary>
          <BookingList list={past} />
          <Pager pager={pager} label={t("More past bookings")} />
        </details>
      )}
    </>
  );
}
