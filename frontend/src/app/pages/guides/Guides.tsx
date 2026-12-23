/* Guides: your travel style as your history shows it, and the places you
   are going to, each with its guide. */
import { Empty, PageHead } from "@/components/bits";
import { t, tn } from "../../../i18n";

interface Style { own: string; interests: string; lines: string[]; enough: boolean; stays: number }
interface Row { code: string; place: string; season: string; start: string; written: boolean; url: string }
interface Props { style: Style; stays: Row[]; urls: { details: string; add: string } }

export default function Guides({ style, stays, urls }: Props) {
  return (
    <>
      <PageHead title={t("Guides")} />
      <p className="lede">{t("A short guidebook chapter for each place you're going to, written for the season you'll be there: how the place works, a little history, customs, phrases, food, neighbourhoods and day trips.")}</p>

      <section className="card guide-style">
        <h2>{t("Your travel style")}</h2>
        {style.own && <p className="guide-own">“{style.own}” <span className="muted small">{t("In your words")}</span></p>}
        {style.lines.length > 0 ? (
          <>
            <p className="muted small">{tn("Worked out by counting, from {n} past stay, your events and bookings. Nothing else goes into it.", "Worked out by counting, from {n} past stays, your events and bookings. Nothing else goes into it.", style.stays)}</p>
            <ul>{style.lines.map((line) => <li key={line}>{line}</li>)}</ul>
          </>
        ) : (
          <p className="muted">{t("Once you have three or more past stays, this shows what your own history says about how you travel.")}</p>
        )}
        {style.interests && <p className="small"><b>{t("Interests")}:</b> {style.interests}</p>}
        <p className="small"><a href={urls.details}>{style.own ? t("Change how you describe it") : t("Not how you see it? Say it in your own words")}</a></p>
      </section>

      <h2>{t("Places you're going to")}</h2>
      {stays.length === 0 ? (
        <Empty>{t("No upcoming stays in a city yet.")} <a href={urls.add}>{t("Add a stay")}</a></Empty>
      ) : (
        <ul className="guide-shelf">
          {stays.map((row) => (
            <li key={row.code}>
              <a href={row.url}><b>{row.place}</b></a>
              <span className="muted small">{row.season} · {t("from {date}", { date: row.start })}</span>
              <span className={row.written ? "pill" : "pill quiet"}>{row.written ? t("Written") : t("Not written yet")}</span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}
