import { PageHead } from "@/components/bits";
import { MoneySummary, type TotalsData } from "@/components/Money";
import { PostButton } from "@/lib/router";
import { t, T, tn, back } from "../../../i18n";

interface Pair { label: string; planned: string; actual: string; url: string | null }
interface Row {
  key: string; date: string; description: string; is_work: boolean; claim: string; from_booking: boolean; upcoming: boolean; people: number; category: string;
  planned: string; actual: string; converted: boolean; share: string;
  edit_url: string | null; booking_url: string | null; track_url: string | null;
}
interface Props {
  trip: { id: number; title: string; url: string } | null;
  claim: string; year: number; years: number[]; home: string; totals: TotalsData; work: string; personal: string; add_url: string;
  balances: { person: string; owes_you: boolean; size: string; items: number; settle_url: string }[];
  balances_missing: number;
  rows: Row[]; categories: Pair[]; months: Pair[]; by_trip: Pair[];
}

function Breakdown({ title, rows }: { title: string; rows: Pair[] }) {
  return (
    <div>
      <h2>{title}</h2>
      <table className="money">
        <thead><tr><th><span className="sr">{title}</span></th><th>{t("Budget")}</th><th>{t("Spent")}</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.label + (r.url ?? "")}>
              <td>{r.url ? <a href={r.url}>{r.label}</a> : title === "By trip" ? <span className="muted">{r.label}</span> : r.label}</td>
              <td>{r.planned}</td><td>{r.actual}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function Money(p: Props) {
  const plain = !p.trip && !p.claim;
  const heading = p.claim ? t("Work expenses: {claim}", { claim: p.claim.toLowerCase() }) : p.trip ? t("Money: {title}", { title: p.trip.title }) : t("Money {year}", { year: p.year });
  return (
    <>
      <PageHead title={heading}><a className="button" href={p.add_url}>{t("+ Budget or expense")}</a></PageHead>
      <p className="muted small">
        <T text="Only you see this. Totals are your share, in {home} at each day's ECB rate (change the currency on your <a>profile</a>). Booking costs count as spending unless an expense is linked to the booking." home={p.home} a={<a href="/profile/" />} />
      </p>
      {p.claim ? <p className="back"><a href="/money/">{t("← All money")}</a></p>
        : p.trip ? <p className="back"><a href={p.trip.url}>{back()} {p.trip.title}</a> · <a href="/money/">{t("All money")}</a></p>
        : (
          <nav className="segmented year-tabs" aria-label={t("Year")}>
            {p.years.map((y) => <a key={y} href={`/money/?year=${y}`} aria-current={y === p.year ? "page" : undefined}>{y}</a>)}
          </nav>
        )}
      <MoneySummary totals={p.totals} />

      {p.balances.length > 0 && (
        <>
          <h2>{t("Settle up")}</h2>
          <p className="muted small"><T text="From shared costs not yet settled, all years, in {home}." home={p.home} /></p>
          <ul className="actions-list">
            {p.balances.map((b) => (
              <li key={b.settle_url} className="card">
                <span>{b.owes_you ? t("{person} owes you", { person: b.person }) : t("You owe {person}", { person: b.person })}</span>
                <span className="amount">{b.size} {p.home}</span>
                <span className="muted small">{tn("{n} item", "{n} items", b.items)}</span>
                <PostButton to={b.settle_url} className="button secondary small"
                  confirm={t("Mark everything with {person} as settled?", { person: b.person })}>{t("Mark settled")}</PostButton>
              </li>
            ))}
          </ul>
        </>
      )}
      {p.balances_missing > 0 && (
        <p className="small error">{tn("{n} shared item left out: no exchange rate available right now.", "{n} shared items left out: no exchange rate available right now.", p.balances_missing)}</p>
      )}

      {p.rows.length ? (
        <>
          <div className="money-grid">
            <div>
              <Breakdown title={t("By category")} rows={p.categories} />
              <p className="small muted"><T text="Spent on work: {work} · personal: {personal} {home}" work={p.work} personal={p.personal} home={p.home} /></p>
            </div>
            {plain && <Breakdown title={t("By month")} rows={p.months} />}
            {plain && <Breakdown title={t("By trip")} rows={p.by_trip} />}
          </div>
          <h2>{t("Items")}</h2>
          <div className="table-wrap">
            <table className="money items">
              <thead>
                <tr><th>{t("Date")}</th><th>{t("What")}</th><th>{t("Category")}</th><th>{t("Budget")}</th><th>{t("Spent")}</th><th><T text="Your share ({home})" home={p.home} /></th><th><span className="sr">{t("Actions")}</span></th></tr>
              </thead>
              <tbody>
                {p.rows.map((r) => (
                  <tr key={r.key} className={r.converted ? undefined : "muted"}>
                    <td className="nowrap">{r.date}</td>
                    <td>
                      {r.description}
                      {r.is_work && <> <span className="pill cat-work">{t("Work")}</span></>}
                      {r.claim && <> <span className="small muted">{r.claim}</span></>}
                      {r.from_booking && <> <span className="small muted">{t("(booking)")}</span></>}
                      {r.upcoming && <> <span className="pill">{t("to come")}</span></>}
                      {r.people > 1 && r.track_url && <> <span className="small muted"><T text="for {count} people, counted in full: <a>split it</a>" count={r.people} a={<a href={r.track_url} />} /></span></>}
                    </td>
                    <td>{r.category}</td>
                    <td className="nowrap">{r.planned}</td>
                    <td className="nowrap">{r.actual}</td>
                    <td className="nowrap">{r.converted ? r.share : t("no rate")}</td>
                    <td className="nowrap">
                      {r.edit_url ? <a href={r.edit_url}>{t("Edit")}</a> : (
                        <span className="money-links">
                          <a href={r.booking_url!}>{t("Booking")}</a>
                          <a href={r.track_url!} title={t("Split it, mark it for reimbursement, or set a budget")}>{t("Track")}</a>
                        </span>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <p className="empty">
          {t("Nothing here yet. Add a budget line (what you plan to spend) or an expense (what it cost); costs on bookings count too.")}
        </p>
      )}
    </>
  );
}
