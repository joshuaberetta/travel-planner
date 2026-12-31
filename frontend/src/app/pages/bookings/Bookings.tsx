import { Pager, type PagerData } from "@/components/Pager";
import { BookingRows, type BookingData } from "@/components/Bookings";
import { PageHead } from "@/components/bits";
import { T, t } from "../../../i18n";

interface Props {
  upcoming: BookingData[]; past: BookingData[]; past_total: number; pager?: PagerData | null;
  type: string; types: { key: string; label: string }[]; add_url: string;
}

export default function Bookings({ upcoming, past, past_total, pager, type, types, add_url }: Props) {
  const none = Boolean(type) && !upcoming.length && !past_total;
  return (
    <>
      <PageHead title={t("Bookings")}><a className="button" href={add_url}>{t("+ Booking")}</a></PageHead>
      <p className="muted">{t("Only you see bookings, and followers you gave Full.")}</p>
      {types.length > 0 && (
        <nav className="type-chips" aria-label={t("Type of booking")}>
          {[{ key: "", label: t("All") }, ...types].map((k) => (
            <a key={k.key} href={k.key ? `/bookings/?type=${k.key}` : "/bookings/"} aria-current={k.key === type ? "page" : undefined}>{k.label}</a>
          ))}
        </nav>
      )}
      {none ? <p className="empty"><T text="No bookings of this type. <a>Show all</a>." a={<a href="/bookings/" />} /></p> : (
        <>
          <h2>{t("Upcoming")}</h2>
          {upcoming.length ? <BookingRows list={upcoming} />
            : <p className="empty">{type
              ? <T text="Nothing of this type ahead. <a>Add a booking</a>." a={<a href={add_url} />} />
              : <T text="Nothing booked ahead. <a>Add a booking</a>." a={<a href={add_url} />} />}</p>}
          {past.length > 0 && (
            <details className="past" id="past" open={Boolean(pager && pager.page > 1) || undefined}>
              <summary><h2><T text="Past ({count})" count={past_total} /></h2></summary>
              <BookingRows list={past} />
              <Pager pager={pager} label={t("More past bookings")} />
            </details>
          )}
        </>
      )}
    </>
  );
}
