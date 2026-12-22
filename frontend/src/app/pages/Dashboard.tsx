import { Bookings, type BookingData } from "@/components/Bookings";
import { PageHead, plural } from "@/components/bits";
import { Findings, type FindingData } from "@/components/Finding";
import { MoneySummary, type TotalsData } from "@/components/Money";

interface Action { kind: string; text: string; url: string; amount: string; when: string; days: number | null }
interface TripBudget { title: string; url: string; dates: string; planned: string; actual: string; over_budget: boolean; not_converted: number }
interface Props {
  home: string; year: number; has_money: boolean;
  todo: FindingData[]; todo_count: number;
  next_stay: { label: string; url: string; where: string; dates: string; days: number } | null;
  actions: Action[];
  bookings: BookingData[] | null;
  trip_budgets: TripBudget[];
  totals: TotalsData | null;
}

const away = (days: number) => (days < 0 ? "overdue" : days === 0 ? "today" : days === 1 ? "tomorrow" : `in ${plural(days, "day")}`);

export default function Dashboard({ home, year, has_money, todo, todo_count, next_stay, actions, bookings, trip_budgets, totals }: Props) {
  return (
    <>
      <PageHead title="Dashboard" />

      {next_stay ? (
        <section className="card next-up">
          <div>
            <p>{next_stay.days > 0 ? "Next up" : "You're here now"}</p>
            <h2><a href={next_stay.url}>{next_stay.label}</a></h2>
            <p>{next_stay.where} · {next_stay.dates}</p>
          </div>
          {next_stay.days > 0 && <p className="days"><strong>{next_stay.days}</strong> {next_stay.days === 1 ? "day" : "days"} to go</p>}
        </section>
      ) : (
        <p className="empty">Nothing coming up yet. <a href="/stays/new/">Add a stay</a> and this page fills in around it.</p>
      )}

      {todo.length > 0 && (
        <>
          <div className="head-row">
            <h2>Before you go</h2>
            <a className="small" href="/todo/">All to-dos{todo_count > todo.length && ` (${todo_count})`}</a>
          </div>
          <Findings list={todo} />
        </>
      )}

      <h2>Next actions</h2>
      {actions.length ? (
        <ul className="actions-list">
          {actions.map((a) => (
            <li key={a.url + a.text} className={`card action action-${a.kind}`}>
              <a href={a.url}>{a.text}</a>
              {a.amount && <span className="amount">{a.amount}</span>}
              {a.when && <span className="muted small">{a.when}{a.days !== null && ` · ${away(a.days)}`}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="empty">
          {has_money ? "Nothing needs doing. Lodging is booked, claims are in, and no trip is over budget." : "Nothing needs doing."}
        </p>
      )}

      {has_money && bookings && totals ? (
        <>
          <h2>Coming up: bookings</h2>
          {bookings.length ? <Bookings list={bookings} /> : <p className="muted">Nothing booked in the next 30 days.</p>}
          <h2>Budget vs spent</h2>
          <p className="muted small">{year}, in {home}. <a href="/money/">Details</a></p>
          <MoneySummary totals={totals} />
          {trip_budgets.length > 0 && (
            <div className="table-wrap">
              <table className="money">
                <thead><tr><th>Trip</th><th>When</th><th>Budget</th><th>Spent</th><th><span className="sr">Notes</span></th></tr></thead>
                <tbody>
                  {trip_budgets.map((t) => (
                    <tr key={t.url}>
                      <td><a href={t.url}>{t.title}</a></td>
                      <td className="nowrap">{t.dates}</td>
                      <td>{t.planned}</td>
                      <td className={t.over_budget ? "error" : undefined}>{t.actual}</td>
                      <td className="small">{t.not_converted > 0 && <span className="error">{t.not_converted} without a rate</span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </>
      ) : (
        <p className="muted small">Bookings, budgets and spending come with Plus. <a href="/pricing/">See plans</a></p>
      )}
      <p className="muted small">Only you see this page.</p>
    </>
  );
}
