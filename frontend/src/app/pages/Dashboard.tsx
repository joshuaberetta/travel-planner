import { Bookings, type BookingData } from "@/components/Bookings";
import { Handovers, type HandoverDay } from "@/components/Handovers";
import { PageHead } from "@/components/bits";
import { Findings, type FindingData } from "@/components/Finding";
import { MoneySummary, type TotalsData } from "@/components/Money";
import { Icon } from "@/components/Icon";
import { KindMark } from "@/components/KindMark";
import { locale, t, T, tn } from "../../i18n";
import "../../styles/whatson.css";

interface Action { kind: string; text: string; url: string; amount: string; when: string; days: number | null; offer: { text: string; url: string } | null }
interface TripBudget { title: string; url: string; dates: string; planned: string; actual: string; budget_set: boolean; over_budget: boolean; not_converted: number }
interface BudgetLine { title: string; trip: boolean; url: string; label: string; spent: string; amount: string; currency: string; over: boolean; near: boolean; used_up: boolean; also: string; also_over: boolean }
interface Props {
  home: string; year: number; has_money: boolean;
  todo: FindingData[]; todo_count: number;
  on?: { id: number; title: string; kind: string; city: string; starts: string; venue: string; by: string }[]; on_url: string;
  next_stay: { label: string; url: string; where: string; dates: string; days: number } | null;
  actions: Action[];
  name_hint?: string;
  bookings: BookingData[] | null; handovers?: HandoverDay[];
  trip_budgets: TripBudget[]; budget_lines?: BudgetLine[];
  totals: TotalsData | null;
  all_clear?: string[];
  /** The newest message from Vee not read yet, or no words when there is none. */
  vee?: { text: string; url: string } | null;
  first_steps?: { done: boolean; title: string; text: string; url: string }[];
}

const away = (days: number) => (days < 0 ? t("overdue") : days === 0 ? t("today") : days === 1 ? t("tomorrow") : tn("in {n} day", "in {n} days", days));

export default function Dashboard({ home, year, has_money, todo, todo_count, on, on_url, next_stay, actions, name_hint, bookings, handovers, trip_budgets, budget_lines, totals, all_clear, vee, first_steps }: Props) {
  const steps = first_steps ?? [];
  return (
    <>
      <PageHead title={t("Dashboard")} />

      {vee && (
        <a className={vee.text ? "vee-line new" : "vee-line"} href={vee.url}>
          <Icon name="chat" /><span dir="auto">{vee.text ? <><strong>Vee</strong> {vee.text}</> : t("Ask or add anything")}</span><Icon name="chevron" />
        </a>
      )}

      {next_stay ? (
        <section className="card next-up">
          <div>
            <p>{next_stay.days > 0 ? t("Next up") : t("You're here now")}</p>
            <h2><a href={next_stay.url}>{next_stay.label}</a></h2>
            <p>{next_stay.where} · {next_stay.dates}</p>
          </div>
          {next_stay.days > 0 && <p className="days"><T one="<strong>{n}</strong> day to go" text="<strong>{n}</strong> days to go" n={next_stay.days} strong={<strong />} /></p>}
        </section>
      ) : (
        !steps.length && <p className="empty"><T text="Nothing coming up yet. <a>Add a stay</a> and this page fills in around it." a={<a href="/stays/new/" />} /></p>
      )}

      {steps.length > 0 && (
        <section className="card first-steps" aria-labelledby="first-steps">
          <h2 id="first-steps">{t("Three things to start with")}</h2>
          <ol>
            {steps.map((s) => (
              <li key={s.url} className={s.done ? "done" : undefined}>
                <span className="mark" aria-hidden="true">{s.done ? "✓" : ""}</span>
                <div>
                  {s.done ? <strong>{s.title}</strong> : <a href={s.url}><strong>{s.title}</strong></a>}
                  {s.done && <span className="sr"> ({t("done")})</span>}
                  <p className="muted small">{s.text}</p>
                </div>
              </li>
            ))}
          </ol>
        </section>
      )}

      <Handovers days={handovers} />

      {on && on.length > 0 && (
        <>
          <div className="head-row">
            <h2>{t("On while you're there")}</h2>
            <a className="small" href={on_url}>{t("Everything that's on")}</a>
          </div>
          <ul className="on-soon">
            {on.map((e) => (
              <li key={e.id}><a href={on_url}>
                <KindMark kind={e.kind} />
                <span><strong>{e.title}</strong><span className="muted small">{[new Date(`${e.starts}T12:00:00`).toLocaleDateString(locale(), { weekday: "short", day: "numeric", month: "short" }), e.venue || e.city, e.by].filter(Boolean).join(" · ")}</span></span>
              </a></li>
            ))}
          </ul>
        </>
      )}

      {todo.length > 0 && (
        <>
          <div className="head-row">
            <h2>{t("Before you go")}</h2>
            <a className="small" href="/todo/">{t("All to-dos")}{todo_count > todo.length && ` (${todo_count})`}</a>
          </div>
          <Findings list={todo} />
        </>
      )}

      {name_hint && <p className="card small"><a href="/profile/">{name_hint}</a></p>}

      {(actions.length > 0 || todo.length === 0) && <h2>{t("Next actions")}</h2>}
      {actions.length ? (
        <ul className="actions-list">
          {actions.map((a) => (
            <li key={a.url + a.text} data-opens={a.url} className={`card action action-${a.kind}`}>
              <a href={a.url}>{a.text}</a>
              {a.amount && <span className="amount">{a.amount}</span>}
              {a.offer && <a className="partner small" href={a.offer.url} target="_blank" rel="noopener sponsored">{a.offer.text}<span className="muted"> · {t("partner link")}</span></a>}
              {a.when && <span className="muted small">{a.when}{a.days !== null && ` · ${away(a.days)}`}</span>}
            </li>
          ))}
        </ul>
      ) : todo.length === 0 && (
        <p className="empty">{[t("Nothing needs doing."), ...(all_clear ?? [])].join(" ")}</p>
      )}

      {has_money && bookings ? (
        <>
          <h2>{t("Coming up: bookings")}</h2>
          {bookings.length ? <Bookings list={bookings} /> : <p className="muted">{t("Nothing booked in the next 30 days.")}</p>}
          {totals && <>
          <h2>{t("Spending")}</h2>
          <p className="muted small"><T text="{year}, in {home}. <a>Details</a>" year={year} home={home} a={<a href="/money/" />} /></p>
          {(budget_lines ?? []).length > 0 && (
            <ul className="budget-brief">
              {(budget_lines ?? []).map((b) => (
                <li key={b.url}>
                  <a href={b.url}>{b.trip ? b.title : t("{month} budget", { month: b.title })}</a>{b.label && <span className="muted"> · {b.label}</span>}
                  <span>{t("{spent} of {amount} {currency} spent", { spent: b.spent, amount: b.amount, currency: b.currency })}</span>
                  {b.over && <span className="pill budget-pill over">{t("Over")}</span>}
                  {b.used_up && <span className="pill budget-pill">{t("All used")}</span>}
                  {b.near && <span className="pill budget-pill">{t("Nearly used")}</span>}
                  {b.also && <span className="muted small">{b.also_over ? t("{category} is over", { category: b.also }) : t("{category} is nearly used", { category: b.also })}</span>}
                </li>
              ))}
            </ul>
          )}
          <MoneySummary totals={totals} />
          {trip_budgets.length > 0 && (
            <div className="table-wrap">
              <table className="money">
                <thead><tr><th>{t("Trip")}</th><th>{t("When")}</th><th>{t("Budget")}</th><th>{t("Spent")}</th><th><span className="sr">{t("Notes")}</span></th></tr></thead>
                <tbody>
                  {trip_budgets.map((row) => (
                    <tr key={row.url}>
                      <td><a href={row.url}>{row.title}</a></td>
                      <td className="nowrap">{row.dates}</td>
                      <td>{row.budget_set ? row.planned : row.planned && <span className="muted">{t("{amount} planned", { amount: row.planned })}</span>}</td>
                      <td className={row.over_budget ? "error" : undefined}>{row.actual}</td>
                      <td className="small">{row.not_converted > 0 && <span className="error"><T text="{not_converted} without a rate" not_converted={row.not_converted} /></span>}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          </>}
        </>
      ) : (
        <p className="muted small"><T text="Bookings, budgets and spending come with Plus. <a>See plans</a>" a={<a href="/pricing/" />} /></p>
      )}
      <p className="muted small">{t("Only you see this page.")}</p>
    </>
  );
}
