import { PageHead, plural } from "@/components/bits";
import { MoneySummary, type TotalsData } from "@/components/Money";
import { PostButton } from "@/lib/router";

interface Pair { label: string; planned: string; actual: string; url: string | null }
interface Row {
  key: string; date: string; description: string; is_work: boolean; claim: string; from_booking: boolean; category: string;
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
        <thead><tr><th><span className="sr">{title}</span></th><th>Budget</th><th>Spent</th></tr></thead>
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
  const heading = p.claim ? `Work expenses: ${p.claim.toLowerCase()}` : p.trip ? `Money: ${p.trip.title}` : `Money ${p.year}`;
  return (
    <>
      <PageHead title={heading}><a className="button" href={p.add_url}>+ Budget or expense</a></PageHead>
      <p className="muted small">
        Only you see this. Totals are your share, in {p.home} at each day's ECB rate (change the currency on
        your <a href="/profile/">profile</a>). Booking costs count as spending unless an expense is linked to the booking.
      </p>
      {p.claim ? <p className="back"><a href="/money/">← All money</a></p>
        : p.trip ? <p className="back"><a href={p.trip.url}>← {p.trip.title}</a> · <a href="/money/">All money</a></p>
        : (
          <nav className="segmented year-tabs" aria-label="Year">
            {p.years.map((y) => <a key={y} href={`/money/?year=${y}`} aria-current={y === p.year ? "page" : undefined}>{y}</a>)}
          </nav>
        )}
      <MoneySummary totals={p.totals} />

      {p.balances.length > 0 && (
        <>
          <h2>Settle up</h2>
          <p className="muted small">From shared costs not yet settled, all years, in {p.home}.</p>
          <ul className="actions-list">
            {p.balances.map((b) => (
              <li key={b.settle_url} className="card">
                <span>{b.owes_you ? `${b.person} owes you` : `You owe ${b.person}`}</span>
                <span className="amount">{b.size} {p.home}</span>
                <span className="muted small">{plural(b.items, "item")}</span>
                <PostButton to={b.settle_url} className="button secondary small"
                  confirm={`Mark everything with ${b.person} as settled?`}>Mark settled</PostButton>
              </li>
            ))}
          </ul>
        </>
      )}
      {p.balances_missing > 0 && (
        <p className="small error">{plural(p.balances_missing, "shared item")} left out: no exchange rate available right now.</p>
      )}

      {p.rows.length ? (
        <>
          <div className="money-grid">
            <div>
              <Breakdown title="By category" rows={p.categories} />
              <p className="small muted">Spent on work: {p.work} · personal: {p.personal} {p.home}</p>
            </div>
            {plain && <Breakdown title="By month" rows={p.months} />}
            {plain && <Breakdown title="By trip" rows={p.by_trip} />}
          </div>
          <h2>Items</h2>
          <div className="table-wrap">
            <table className="money items">
              <thead>
                <tr><th>Date</th><th>What</th><th>Category</th><th>Budget</th><th>Spent</th><th>Your share ({p.home})</th><th><span className="sr">Actions</span></th></tr>
              </thead>
              <tbody>
                {p.rows.map((r) => (
                  <tr key={r.key} className={r.converted ? undefined : "muted"}>
                    <td className="nowrap">{r.date}</td>
                    <td>
                      {r.description}
                      {r.is_work && <> <span className="pill cat-work">Work</span></>}
                      {r.claim && <> <span className="small muted">{r.claim}</span></>}
                      {r.from_booking && <> <span className="small muted">(booking)</span></>}
                    </td>
                    <td>{r.category}</td>
                    <td className="nowrap">{r.planned}</td>
                    <td className="nowrap">{r.actual}</td>
                    <td className="nowrap">{r.converted ? r.share : "no rate"}</td>
                    <td className="nowrap">
                      {r.edit_url ? <a href={r.edit_url}>Edit</a> : (
                        <>
                          <a href={r.booking_url!}>Booking</a> ·{" "}
                          <a href={r.track_url!} title="Split it, mark it for reimbursement, or set a budget">Track</a>
                        </>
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
          Nothing here yet. Add a budget line (what you plan to spend) or an expense (what it cost); costs on bookings count too.
        </p>
      )}
    </>
  );
}
