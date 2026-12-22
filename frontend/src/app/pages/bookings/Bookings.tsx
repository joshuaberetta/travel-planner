import { Bookings as BookingList, type BookingData } from "@/components/Bookings";
import { PageHead } from "@/components/bits";

export default function Bookings({ upcoming, past }: { upcoming: BookingData[]; past: BookingData[] }) {
  return (
    <>
      <PageHead title="Bookings"><a className="button" href="/bookings/new/">+ Booking</a></PageHead>
      <p className="muted">
        Flights, trains, buses, car hire, lodging and tickets, with their references and times where they happen. Only you
        see bookings.
      </p>
      <h2>Upcoming</h2>
      {upcoming.length ? <BookingList list={upcoming} />
        : <p className="empty">Nothing booked ahead. <a href="/bookings/new/">Add a booking</a>.</p>}
      {past.length > 0 && (
        <details className="past">
          <summary><h2>Past ({past.length})</h2></summary>
          <BookingList list={past} />
        </details>
      )}
    </>
  );
}
