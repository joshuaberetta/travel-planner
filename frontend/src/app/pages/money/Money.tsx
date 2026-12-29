import { Icon } from "@/components/Icon";
import { OwedList, type Owed } from "@/components/OwedList";
import { Pager, type PagerData } from "@/components/Pager";
import { PageHead } from "@/components/bits";
import { BudgetCard, MonthLinks, type BudgetData } from "@/components/Budget";
import { MoneySummary, type TotalsData } from "@/components/Money";
import { MoneyCharts, type ChartData } from "@/components/MoneyCharts";
import { Form, PostButton } from "@/lib/router";
import { t, T, tn, back } from "../../../i18n";

interface Pair { label: string; planned: string; actual: string; url: string | null }
interface Row {
  key: string; given_part?: string; owed?: boolean; note?: string; date: string; description: string; is_work: boolean; kind: "personal" | "shared" | "work"; comes_back: boolean; no_receipt: boolean; receipts: number; kind_url: string | null; work_for: string; claim: string; given?: string; from_booking: boolean; pot: { title: string; url: string } | null; upcoming: boolean; people: number; category: string;
  planned: string; actual: string; converted: boolean; share: string;
  url: string | null; edit_url: string | null; booking_url: string | null; track_url: string | null;
}
interface LoanRow { id: number; to: string; date: string; amount: string; back: string; left: string; written_off: boolean; note: string; url: string }
interface BucketData {
  id: number; name: string; closed: boolean; monthly: boolean; month: string; currency: string; amount: string; spent: string; left: string;
  over: boolean; near: boolean; used_up: boolean; part: number; url: string; edit_url: string; back?: string; counts_back?: boolean; prev_url?: string; next_url?: string;
}
interface Props {
  /** Nothing entered in any year. */
  empty?: boolean;
  trip: { id: number; title: string; url: string } | null;
  /** One of the user's own budgets by name, when this page is that budget's; and on Money itself, all of them. */
  bucket?: BucketData | null; buckets?: BucketData[]; bucket_new_url?: string;
  lent?: { new_url: string; open: LoanRow[]; done: LoanRow[] } | null;
  given_only?: boolean; given?: { month: string; year: string; kinds: { label: string; total: string }[]; url: string } | null;
  claim: string; year: number; years: number[]; by?: { now: "paid" | "used"; paid_url: string; used_url: string } | null; home: string; totals: TotalsData; budget?: BudgetData | null; add_url: string;
  /** The kind shown ("" for all), and each kind's spending in the whole year or trip. */
  kind: string; kinds: { key: string; label: string; spent: string; owed?: string; url: string }[];
  charts: ChartData;
  owed_back: {
    by: { name: string; total: string }[];
    total: string; paid_back: string; mark_url: string; back: string;
    items: Owed[];
  };
  balances: { person: string; owes_you: boolean; size: string; items: number; what: string; settle_url: string; edit_url: string }[];
  split_owed?: string; split_owing?: string;
  balances_missing: number;
  /** Shared pots you're in; absent on a trip's or a claim's page. */
  pots?: { list: { title: string; url: string; people: string[] }[]; invitations?: { trip: string; by: string; url: string }[]; ended?: { title: string; lines: string[] }[]; can_start: boolean; new_url: string; pricing: string } | null;
  rows: Row[]; pager?: PagerData | null; categories: Pair[]; months: Pair[]; by_trip: Pair[];
}

function Breakdown({ title, rows }: { title: string; rows: Pair[] }) {
  // Planned amounts on single expenses: a column only where there are some.
  const planned = rows.some((r) => r.planned);
  return (
    <div>
      <h2>{title}</h2>
      <table className="money">
        <thead><tr><th><span className="sr">{title}</span></th>{planned && <th>{t("Planned")}</th>}<th>{t("Spent")}</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.label + (r.url ?? "")}>
              <td>{r.url ? <a href={r.url}>{r.label}</a> : title === "By trip" ? <span className="muted">{r.label}</span> : r.label}</td>
              {planned && <td>{r.planned}</td>}<td>{r.actual}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** One of the user's own budgets by name: what was spent in it, and of how much. */
function BucketLine({ bucket: b, own }: { bucket: BucketData; own?: boolean }) {
  const state = b.over ? " over" : b.near ? " near" : "";
  const when = b.monthly ? t("in {month}", { month: b.month }) : t("in all");
  return (
    <div className={`card named-budget budget-line${state}`}>
      <div className="budget-head">
        <span className="budget-name">
          {own ? b.name : <a href={b.url}>{b.name}</a>}
          {b.closed && <> <span className="pill">{t("Closed")}</span></>}
        </span>
        <span className="budget-left">
          {b.amount
            ? b.over ? <strong>{t("{amount} {currency} over", { amount: b.left, currency: b.currency })}</strong> : <><strong>{b.left} {b.currency}</strong> {t("left")}</>
            : <strong>{b.spent} {b.currency}</strong>}
          {b.used_up ? <span className="pill budget-pill">{t("All used")}</span> : b.near && <span className="pill budget-pill">{t("Nearly used")}</span>}
        </span>
      </div>
      {b.amount && (
        <div className="budget-bar" role="img" aria-label={t("{spent} of {amount} {currency} spent", { spent: b.spent, amount: b.amount, currency: b.currency })}>
          <span className="spent" style={{ width: `${b.part}%` }} />
        </div>
      )}
      <div className="muted small">
        {b.amount
          ? <T text="{spent} of {amount} {currency} spent" spent={b.spent} amount={b.amount} currency={b.currency} />
          : t("spent")} {when}
        {own && <> · <a href={b.edit_url}>{t("Change")}</a></>}
      </div>
      {b.back && (
        <div className="muted small">
          {b.counts_back
            ? t("Includes {amount} {currency} that is paid back to you.", { amount: b.back, currency: b.currency })
            : t("{amount} {currency} coming back, not counted.", { amount: b.back, currency: b.currency })}
        </div>
      )}
      {own && <MonthLinks prev={b.prev_url} next={b.next_url} />}
    </div>
  );
}

export default function Money(p: Props) {
  const plain = !p.trip && !p.claim && !p.bucket && !p.given_only;
  const heading = p.given_only ? t("For others {year}", { year: p.year }) : p.claim ? t("Paid back: {claim}", { claim: p.claim.toLowerCase() }) : p.trip ? t("Money: {title}", { title: p.trip.title }) : p.bucket ? t("Money: {title}", { title: p.bucket.name }) : t("Money {year}", { year: p.year });
  // A tool not used yet waits in one fold below; once used, it stands on the page.
  const buckets = plain && p.buckets && (p.buckets.length > 0 || p.budget) ? (
    <section className="named-budgets" aria-labelledby="buckets-title">
      <div className="budget-top">
        <h2 id="buckets-title">{t("Other budgets")}</h2>
        <a className="small" href={p.bucket_new_url}>{t("+ Another budget")}</a>
      </div>
      {p.buckets.length > 0
        ? <ul className="named-list">{p.buckets.map((b) => <li key={b.id}><BucketLine bucket={b} /></li>)}</ul>
        : <p className="muted small">{t("For money you keep apart, such as a business or a wedding. What you put in one counts there, and not in your personal spending.")}</p>}
    </section>
  ) : null;
  const lent = p.lent ? (
    <section className="named-budgets" aria-labelledby="lent-title">
      <div className="budget-top">
        <h2 id="lent-title">{t("Money lent")}</h2>
        <a className="small" href={p.lent.new_url}>{t("+ Money lent")}</a>
      </div>
      {p.lent.open.length === 0
        ? <p className="muted small">{t("Lent money to a business of your own, or to a person? Keep it here: it never counts as your spending.")}</p>
        : (
          <ul className="named-list">
            {p.lent.open.map((l) => (
              <li key={l.id}>
                <div className="card named-budget" data-opens={l.url}>
                  <div className="budget-head">
                    <span className="budget-name"><a href={l.url}>{l.to}</a></span>
                    <span className="budget-left"><strong>{l.left}</strong> {t("owed to you")}</span>
                  </div>
                  <div className="muted small">
                    {l.back ? t("{amount} lent on {date}, {back} back", { amount: l.amount, date: l.date, back: l.back }) : t("{amount} lent on {date}", { amount: l.amount, date: l.date })}
                    {l.note && ` · ${l.note}`}
                  </div>
                </div>
              </li>
            ))}
          </ul>
        )}
      {p.lent.done.length > 0 && (
        <p className="muted small">{t("Settled:")} {p.lent.done.map((l, i) => <span key={l.id}>{i > 0 && ", "}<a href={l.url}>{l.to} ({l.amount})</a></span>)}</p>
      )}
    </section>
  ) : null;
  const pots = p.pots ? (
    <section className="money-pots" aria-labelledby="pots">
      <h2 id="pots">{t("Shared pots")}</h2>
      <p className="muted small">{t("For what you spend with someone all year, on a trip or not: one list you both see, split as you go, with who owes whom. Each person adds from their own account.")}</p>
      {(p.pots.invitations ?? []).map((i) => (
        <p key={i.url} className="card">
          {i.by ? t("{by} invited you to the pot “{trip}”.", { by: i.by, trip: i.trip }) : t("You're invited to the pot “{trip}”.", { trip: i.trip })}{" "}
          <a className="button small" href={i.url}>{t("Join the pot")}</a>
        </p>
      ))}
      {(p.pots.ended ?? []).map((pot) => (
        <p key={pot.title} className="card pot-ended">
          <b>{pot.title}</b> <span className="muted small">{t("Pot ended")}</span><br />
          {pot.lines.join("; ")}
        </p>
      ))}
      {p.pots.list.length > 0 && (
        <ul className="actions-list">
          {p.pots.list.map((pot) => (
            <li key={pot.url} className="card">
              <a href={pot.url}><b>{pot.title}</b></a>
              <span className="muted small">{pot.people.join(", ")}</span>
            </li>
          ))}
        </ul>
      )}
      {p.pots.can_start ? (
        <Form action={p.pots.new_url} className="form pot-new">
          <label htmlFor="pot-name" className="sr">{t("Name of a new pot")}</label>
          <input id="pot-name" name="name" maxLength={200} placeholder={t("Name, such as “Alex and Robin”")} required />
          <button className="button secondary" type="submit">{t("Start a pot")}</button>
        </Form>
      ) : <p className="small"><T text="Shared pots are part of Plus. <a>See the plans</a>" a={<a href={p.pots.pricing} />} /></p>}
    </section>
  ) : null;
  const uses = {
    buckets: Boolean(p.buckets?.length), lent: Boolean(p.lent && (p.lent.open.length || p.lent.done.length)),
    pots: Boolean(p.pots && (p.pots.list.length || p.pots.invitations?.length || p.pots.ended?.length)),
  };
  return (
    <>
      <PageHead title={heading}>{!p.empty && <a className="button" href={p.add_url}>{t("+ Expense")}</a>}</PageHead>
      {p.empty ? (
        <>
          <p className="lede">{t("Keep what you spend here, on a trip or at home, and see where it goes. Only you see it.")}</p>
          <p className="form-actions wrap">
            <a className="button" href={p.add_url}>{t("Add an expense")}</a>
            {p.budget && !p.budget.lines.length && <a className="button secondary" href={p.budget.edit_url}>{t("Set a monthly budget")}</a>}
          </p>
        </>
      ) : <p className="muted small">
        <T text="Only you see this. Totals are your share, in {home} at each day's ECB rate (change the currency on your <a>profile</a>). Booking costs count as spending unless an expense is linked to the booking." home={p.home} a={<a href="/profile/" />} />
      </p>}
      {p.empty ? null : p.claim || p.given_only ? <p className="back"><a href="/money/">{t("← All money")}</a></p>
        : p.trip ? <p className="back"><a href={p.trip.url}>{back()} {p.trip.title}</a> · <a href="/money/">{t("All money")}</a></p>
        : p.bucket ? <p className="back"><a href="/money/">{t("← All money")}</a></p>
        : (
          <>
            <div className="money-views">
              <nav className="segmented year-tabs" aria-label={t("Year")}>
                {p.years.map((y) => <a key={y} href={`/money/?year=${y}`} aria-current={y === p.year ? "page" : undefined}>{y}</a>)}
              </nav>
              {p.by && (
                <nav className="segmented" aria-label={t("How to read the year")}>
                  <a href={p.by.paid_url} aria-current={p.by.now === "paid" ? "page" : undefined}>{t("When paid")}</a>
                  <a href={p.by.used_url} aria-current={p.by.now === "used" ? "page" : undefined}>{t("When used")}</a>
                </nav>
              )}
            </div>
            {p.by?.now === "used" && (
              <p className="muted small">{t("Each thing counts in the months it is for: rent paid ahead in the months you live there, a year's subscription a twelfth a month, a place to stay over its nights. Give an expense the days it is for to spread it.")}</p>
            )}
          </>
        )}
      {!p.empty && !p.given_only && p.kinds.length > 0 && (
        <nav className="kind-tabs" aria-label={t("Kind of expense")}>
          {p.kinds.map((k) => (
            <a key={k.key} href={k.url} aria-current={k.key === p.kind ? "page" : undefined}>
              <span>{k.label}</span><b>{k.spent} {p.home}</b>
              {k.owed && <small>{t("{amount} {home} owed back", { amount: k.owed, home: p.home })}</small>}
            </a>
          ))}
        </nav>
      )}
      {!p.empty && !p.given_only && <MoneySummary totals={p.totals} />}
      {p.given && (
        <p className="muted small given-line">
          {p.given.month
            ? <T text="For others: {month} {home} this month, {year} {home} this year." month={p.given.month} year={p.given.year} home={p.home} />
            : <T text="For others: {year} {home} in the year." year={p.given.year} home={p.home} />}
          {p.given.kinds.length > 0 && <> {p.given.kinds.map((k) => `${k.label}: ${k.total}`).join(" · ")}.</>}
          {" "}{p.given_only
            ? t("It is part of your spending, not on top of it. Only you see it.")
            : <a href={p.given.url}>{t("See them")}</a>}
        </p>
      )}
      {p.budget && (!p.empty || p.budget.lines.length > 0) && <BudgetCard budget={p.budget} />}
      {p.bucket && <BucketLine bucket={p.bucket} own />}
      {uses.buckets && buckets}
      {p.owed_back.items.length > 0 && (
        <section className="owed-back" aria-labelledby="owed-back">
          <h2 id="owed-back">{t("Owed to you")}</h2>
          <p className="muted small">
            <T text="{total} {home} to come back to you. It is not counted as your spending, and only you see it." total={p.owed_back.total} home={p.home} />
            {p.owed_back.paid_back && <> <T text="Already paid back here: {amount} {home}." amount={p.owed_back.paid_back} home={p.home} /></>}
          </p>
          {p.owed_back.by.length > 0 && (
            <ul className="owed-by">
              {p.owed_back.by.map((b) => <li key={b.name}>{b.name || t("Not said who by")}: <b>{b.total} {p.home}</b></li>)}
            </ul>
          )}
          <Form action={p.owed_back.mark_url} className="form">
            <input type="hidden" name="next" value={p.owed_back.back} />
            <OwedList items={p.owed_back.items} />
            <div className="form-actions wrap">
              <button type="submit" name="status" value="claimed" className="button secondary small">{t("Mark ticked as asked for")}</button>
              <button type="submit" name="status" value="reimbursed" className="button secondary small">{t("Mark ticked as paid back")}</button>
            </div>
          </Form>
        </section>
      )}

      {uses.lent && lent}

      {p.balances.length > 0 && (
        <>
          <h2>{t("Split with friends")}</h2>
          <p className="muted small">
            <T text="From costs you split, not yet settled, all years, in {home}. Only your own part counts as your spending." home={p.home} />
            {p.split_owed && <> <T text="Owed to you: {amount} {home}." amount={p.split_owed} home={p.home} /></>}
            {p.split_owing && <> <T text="You owe: {amount} {home}, kept apart." amount={p.split_owing} home={p.home} /></>}
          </p>
          <ul className="actions-list">
            {p.balances.map((b, i) => (
              <li key={i} className="card">
                <span>{!b.settle_url ? t("Others owe you") : b.owes_you ? t("{person} owes you", { person: b.person }) : t("You owe {person}", { person: b.person })}{b.what && <span className="muted small"> · {b.what}</span>}</span>
                <span className="amount">{b.size} {p.home}</span>
                {b.settle_url
                  ? (
                    <>
                      <span className="muted small">{tn("{n} item", "{n} items", b.items)}</span>
                      <PostButton to={b.settle_url} className="button secondary small"
                        confirm={t("Mark everything with {person} as settled?", { person: b.person })}>{t("Mark settled")}</PostButton>
                      {b.owes_you && (
                        <PostButton to={b.settle_url} data={{ lost: 1 }} className="link small"
                          confirm={t("{person} won't pay this back? It then counts as your own spending, in the month of each cost.", { person: b.person })}>{t("Won't be paid back")}</PostButton>
                      )}
                    </>
                  )
                  : <a className="small" href={b.edit_url}>{t("Say who paid back")}</a>}
              </li>
            ))}
          </ul>
        </>
      )}
      {p.balances_missing > 0 && (
        <p className="small error">{tn("{n} shared item left out: no exchange rate available right now.", "{n} shared items left out: no exchange rate available right now.", p.balances_missing)}</p>
      )}

      {uses.pots && pots}

      {plain && !p.kind && !(uses.buckets && uses.lent && uses.pots && p.given) && (
        <details className="fold money-more">
          <summary>{t("More money tools")}</summary>
          {!uses.buckets && buckets}
          {!uses.lent && lent}
          {!uses.pots && pots}
          {!p.given && (
            <section className="named-budgets" aria-labelledby="given-title">
              <h2 id="given-title">{t("For others")}</h2>
              <p className="muted small">{t("A gift, a treat or something you paid for someone? Say so on the expense, under More, and what you spend on others adds up here. Only you see it.")}</p>
            </section>
          )}
        </details>
      )}

      {p.empty ? null : p.rows.length ? (
        <>
          {!p.given_only && <MoneyCharts charts={p.charts} home={p.home} />}
          {!p.given_only && <div className="money-grid">
            <div>
              <Breakdown title={t("By category")} rows={p.categories} />
              <p className="small"><a href="/money/categories/">{t("Your categories")}</a></p>
            </div>
            {plain && <Breakdown title={t("By month")} rows={p.months} />}
            {plain && <Breakdown title={t("By trip")} rows={p.by_trip} />}
          </div>}
          <h2 id="items">{t("Items")}</h2>
          <div className="table-wrap">
            <table className="money items">
              <thead>
                <tr><th>{t("Date")}</th><th>{t("What")}</th><th>{t("Category")}</th><th>{t("Planned")}</th><th>{t("Spent")}</th><th><T text="Your share ({home})" home={p.home} /></th><th><span className="sr">{t("Actions")}</span></th></tr>
              </thead>
              <tbody>
                {p.rows.map((r) => (
                  <tr key={r.key} data-opens={r.url ?? undefined} className={r.converted ? undefined : "muted"} data-kind={r.kind}>
                    <td className="nowrap">{r.date}</td>
                    <td>
                      {r.url ? <a href={r.url}>{r.description}</a> : r.description}
                      {r.kind === "work" && <> <span className="pill cat-work">{r.work_for || t("Work")}</span></>}
                      {r.kind === "shared" && <> <span className="pill">{t("Shared")}</span></>}
                      {r.claim && <> <span className="small muted">{r.claim}</span></>}
                      {r.given && !p.given_only && <> <span className="small muted">{r.given}</span></>}
                      {r.note && <> <span className="small muted">({r.note})</span></>}
                      {r.receipts > 0 && <> <span className="receipt-count small muted" title={tn("{n} receipt", "{n} receipts", r.receipts)}><Icon name="clip" /><span aria-hidden="true">{r.receipts}</span><span className="sr">{tn("{n} receipt", "{n} receipts", r.receipts)}</span></span></>}
                      {r.no_receipt && <> <span className="small error">{t("No receipt")}</span></>}
                      {r.from_booking && <> <span className="small muted">{t("(booking)")}</span></>}
                      {r.pot && <> <span className="small muted">{t("your share in {pot}", { pot: r.pot.title })}</span></>}
                      {r.upcoming && <> <span className="pill">{t("to come")}</span></>}
                      {r.people > 1 && r.track_url && <> <span className="small muted"><T text="for {count} people, counted in full: <a>split it</a>" count={r.people} a={<a href={r.track_url} />} /></span></>}
                    </td>
                    <td>{r.category}</td>
                    <td className="nowrap">{r.planned}</td>
                    <td className="nowrap">{p.given_only && r.given_part ? <><b>{r.given_part}</b> <span className="small muted">{t("of {cost}", { cost: r.actual })}</span></> : r.actual}</td>
                    <td className="nowrap">{!r.converted ? t("no rate") : r.comes_back ? <span className="muted" title={r.owed ? t("To be paid back: not counted as your spending") : t("Paid back: not counted as your spending")}>({r.share})</span> : r.share}</td>
                    <td className="nowrap">
                      {r.pot ? (r.pot.url ? <a href={r.pot.url}>{t("Pot")}</a> : <span className="muted small">{t("Pot ended")}</span>) : r.edit_url ? <a href={r.edit_url}>{t("Edit")}</a> : (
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
          <Pager pager={p.pager} label={t("More items")} />
        </>
      ) : (
        <p className="empty">
          {t("Nothing here yet. Add a budget line (what you plan to spend) or an expense (what it cost); costs on bookings count too.")}
        </p>
      )}
    </>
  );
}
