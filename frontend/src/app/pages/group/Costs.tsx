/* A group trip's shared costs: what was spent, who owes whom, and the list.
   Every member sees this page; members and organisers add to it. */
import { Receipt, type ReceiptFile, receiptAlt } from "@/components/Receipt";
import { Pager, type PagerData } from "@/components/Pager";
import { BudgetCard, type BudgetData } from "@/components/Budget";
import { CurrencySelect } from "@/components/CurrencySelect";
import { CostForm, type CostFormData } from "@/components/CostForm";
import { Back, Empty, Locked, Prose } from "@/components/bits";
import { Icon } from "@/components/Icon";
import { Form, PostButton } from "@/lib/router";
import "../../../styles/group.css";
import { T, t, tn } from "../../../i18n";

export interface CostRow {
  id: number; payment: boolean; description: string; amount: string; currency: string; date: string;
  category: string; paid_by: string; paid_by_you: boolean; in_pot?: string; rough?: boolean; no_rate?: boolean; split: string; notes: string;
  parts: { name: string; you: boolean; amount: string }[];
  receipts: (ReceiptFile & { id: number })[];
  can_change: boolean; mine?: boolean; url: string; edit_url: string | null; label?: string;
}
type Sum = { amount: string; currency: string }[];
/** What a shared pot's page adds to a group trip's costs. */
interface Pot {
  month: Sum; year: Sum; year_name: number;
  by_label: { name: string; dates: string; spent: Sum }[];
  labels: { id: number; name: string; start: string; end: string }[];
  can_label: boolean; people: string[]; waiting: number;
  move_from: { code: string; title: string }[];
  currency: string; currencies: string[]; rough: boolean;
  left_out: { id: number; description: string; amount: string }[];
  bookings: { id: number; label: string; price: string; date: string }[];
  removed: { id: number; description: string; amount: string; currency: string; by: string }[];
  changes: { who: string; what: string; when: string }[];
  urls: { people: string; money: string };
}
interface Balance {
  currency: string;
  people: { name: string; you: boolean; amount: string; owed: boolean }[];
  settle: { from: string; from_id: number; to: string; to_id: number; amount: string; value: string; mine: boolean; can_record: boolean }[];
}
interface Props {
  trip: { code: string; title: string };
  pot: Pot | null; budget?: BudgetData | null;
  can_add: boolean; locked: boolean; can_post: boolean;
  spent: { amount: string; currency: string }[];
  balances: Balance[];
  costs: CostRow[]; costs_total: number; pager?: PagerData | null;
  form: CostFormData | null;
  errors: string[]; duplicate?: string[];
  urls: { self: string; trip: string; csv: string; xlsx: string; pricing: string };
}

function Pictures({ list, of }: { list: CostRow["receipts"]; of: string }) {
  if (!list.length) return null;
  return (
    <span className="cost-receipts">
      {list.map((r, i) => <Receipt key={r.id} file={r} alt={receiptAlt(i + 1, of)} look="small" />)}
    </span>
  );
}

function Amounts({ list }: { list: Sum }) {
  if (!list.length) return <span className="muted">{t("Nothing yet")}</span>;
  return <>{list.map((s) => <b key={s.currency}>{s.amount} <small>{s.currency}</small></b>)}</>;
}

/** A pot's spending: this month, this year and by trip label, then its labels. */
function PotTotals({ pot, self }: { pot: Pot; self: string }) {
  return (
    <>
      <section className="card pot-totals" aria-label={t("What you've spent together")}>
        <p><span className="muted small">{t("This month")}</span><Amounts list={pot.month} /></p>
        <p><span className="muted small">{t("This year ({year})", { year: pot.year_name })}</span><Amounts list={pot.year} /></p>
        {pot.rough && <p className="small muted pot-note">{t("Some costs in other currencies are counted at an earlier day's rate, so these figures are approximate.")}</p>}
        {pot.left_out.length > 0 && (
          <p className="small pot-note">
            {t("Not counted here or in the balance, as there is no rate for them:")}{" "}
            {pot.left_out.map((c) => `${c.description} (${c.amount})`).join(", ")}
          </p>
        )}
      </section>
      {pot.by_label.length > 0 && (
        <section className="g-section" aria-labelledby="by-trip">
          <h2 id="by-trip">{t("By trip")}</h2>
          <ul className="card pot-labels">
            {pot.by_label.map((l) => (
              <li key={l.name}><span>{l.name}{l.dates && <small className="muted">{" "}{l.dates}</small>}</span><span><Amounts list={l.spent} /></span></li>
            ))}
          </ul>
        </section>
      )}
      {pot.can_label && (
        <details className="card g-fold">
          <summary><T text="<span>+</span> Add a trip label" span={<span className="g-plus" aria-hidden="true" />} /></summary>
          <p className="muted small">{t("A name, and dates if you know them, such as “Lisbon in March”. Everyone in the pot sees it, and a cost on those days takes it unless you say otherwise.")}</p>
          {pot.labels.length > 0 && <p className="small">{t("So far:")}{" "}{pot.labels.map((l) => l.name).join(", ")}</p>}
          <Form action={self} className="form pot-label-form">
            <input type="hidden" name="do" value="label" />
            <p><label htmlFor="label-name">{t("Name")}</label><input id="label-name" name="name" maxLength={80} required /></p>
            <p><label htmlFor="label-start">{t("From")}</label><input id="label-start" name="start" type="date" /></p>
            <p><label htmlFor="label-end">{t("Until")}</label><input id="label-end" name="end" type="date" /></p>
            <p><button className="button secondary" type="submit">{t("Add label")}</button></p>
          </Form>
        </details>
      )}
      {pot.can_label && (
        <details className="card g-fold">
          <summary>{t("Counted in {currency}", { currency: pot.currency })}</summary>
          <p className="muted small">{t("The balance and totals are in one currency. Each cost keeps the amount and currency it was entered in.")}</p>
          <Form action={self} className="form pot-label-form">
            <input type="hidden" name="do" value="currency" />
            <p>
              <label htmlFor="pot-currency">{t("Currency")}</label>
              <CurrencySelect id="pot-currency" name="currency" codes={pot.currencies} defaultValue={pot.currency} />
            </p>
            <p><button className="button secondary" type="submit">{t("Change")}</button></p>
          </Form>
        </details>
      )}
      {pot.bookings.length > 0 && (
        <details className="card g-fold">
          <summary>{t("Add one of your bookings")}</summary>
          <p className="small muted">{t("Its price is split equally here, and your own budget then counts only your share. The others see the cost, not your booking.")}</p>
          <ul className="pot-move">
            {pot.bookings.map((b) => (
              <li key={b.id}>
                <span>{b.label} <span className="muted">{b.date} · {b.price}</span></span>
                <PostButton className="button secondary small" to={self} data={{ do: "booking", id: b.id }}>{t("Add")}</PostButton>
              </li>
            ))}
          </ul>
        </details>
      )}
      {pot.move_from.length > 0 && (
        <details className="card g-fold">
          <summary>{t("Move a group trip's costs here")}</summary>
          <p className="muted small">{t("Every cost and payment of the trip moves into this pot, under a label named after the trip. Who paid and each person's part stay as they are. Everyone on those costs has to be in this pot.")}</p>
          <ul className="pot-move">
            {pot.move_from.map((m) => (
              <li key={m.code}>
                <span>{m.title}</span>
                <PostButton className="button secondary small" to={self} data={{ do: "move", from: m.code }}
                  confirm={t("Move all costs of “{trip}” into this pot?", { trip: m.title })}>{t("Move here")}</PostButton>
              </li>
            ))}
          </ul>
        </details>
      )}
    </>
  );
}

export default function Costs({ trip, pot, budget, locked, can_post, spent, balances, costs, costs_total: total, pager, form, errors, duplicate, urls }: Props) {
  return (
    <div className="narrow group-trip costs">
      {pot ? <Back href={pot.urls.money}>{t("Money")}</Back> : <Back href={urls.trip}>{trip.title}</Back>}
      <header className="g-section-head">
        <h1>{pot ? trip.title : t("Shared costs")}</h1>
        {total > 0 && (
          <span className="cost-export small">
            <a href={urls.csv} download>{t("CSV")}</a> <a href={urls.xlsx} download>{t("Excel")}</a>
          </span>
        )}
      </header>
      {pot ? (
        <>
          <p className="muted">{t("What you spend together, all year: who paid for what, and who owes whom. Everyone in the pot sees this; your own budget and spending stay private.")}</p>
          <p className="pot-people small">
            <span>{pot.people.join(", ")}</span>
            {pot.waiting > 0 && <span className="muted">{" · "}{tn("{n} invited", "{n} invited", pot.waiting)}</span>}
            {" · "}<a href={pot.urls.people}>{t("People and invitations")}</a>
          </p>
        </>
      ) : <p className="muted">{t("Who paid for what, and who owes whom. Everyone on the trip sees this; your own budget and spending stay private.")}</p>}

      {locked && can_post && <Locked>{t("Shared costs are part of Plus, and this trip's organiser isn't on it. What is here stays readable.")}</Locked>}

      {pot && <PotTotals pot={pot} self={urls.self} />}

      {spent.length > 0 && !pot && (
        <p className="cost-spent">
          <span className="muted small">{t("Spent so far")}</span>
          {spent.map((s) => <b key={s.currency}>{s.amount} <small>{s.currency}</small></b>)}
        </p>
      )}

      {budget && (
        <div className="cost-own-budget">
          <BudgetCard budget={budget} />
          <p className="muted small">{t("Your own budget for this trip. Only you see it.")}</p>
        </div>
      )}

      {balances.length > 0 ? (
        <section className="g-section" aria-labelledby="balances">
          <h2 id="balances">{t("Who owes whom")}</h2>
          {balances.map((b) => (
            <div className="card cost-balance" key={b.currency}>
              {balances.length > 1 && <h3>{b.currency}</h3>}
              <ul className="cost-nets">
                {b.people.map((p) => (
                  <li key={p.name} className={p.owed ? "owed" : "owes"}>
                    <span>{p.name}{p.you && <span className="muted">{" "}{t("(you)")}</span>}</span>
                    <span>{p.owed ? <T text="is owed <b>{amount}</b> {currency}" b={<b />} amount={p.amount} currency={b.currency} /> : <T text="owes <b>{amount}</b> {currency}" b={<b />} amount={p.amount} currency={b.currency} />}</span>
                  </li>
                ))}
              </ul>
              <h4>{t("To settle up")}</h4>
              <ul className="cost-settle">
                {b.settle.map((s) => (
                  <li key={`${s.from_id}-${s.to_id}-${s.value}`}>
                    <span><T text="<b>{from}</b> pays <b2>{to}</b2> {amount} {currency}" b={<b />} from={s.from} b2={<b />} to={s.to} amount={s.amount} currency={b.currency} /></span>
                    {s.can_record && (
                      <Form action={urls.self} className="cost-pay" keepScroll>
                        <input type="hidden" name="do" value="payment" />
                        <input type="hidden" name="from" value={s.from_id} />
                        <input type="hidden" name="to" value={s.to_id} />
                        <input type="hidden" name="currency" value={b.currency} />
                        {/* The whole amount, or the part that was paid. */}
                        <input name="amount" inputMode="decimal" autoComplete="off" defaultValue={s.value} required
                          aria-label={t("Amount paid, in {currency}", { currency: b.currency })} />
                        <button type="submit" className="button secondary small">{t("Mark as paid")}</button>
                      </Form>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      ) : total > 0 && <p className="cost-square"><Icon name="tick" />{" "}{t("Everyone is square.")}</p>}

      {form && (
        <details className="card g-fold" open={errors.length > 0 || Boolean(duplicate?.length) || total === 0}>
          <summary><T text="<span>+</span> Add a cost" span={<span className="g-plus" aria-hidden="true" />} /></summary>
          <CostForm key={`${total}:${costs[0]?.id ?? 0}`} form={form} action={urls.self} errors={errors} duplicate={duplicate} submit={t("Add cost")} receiptsLeft={form.max_receipts} extra={{ do: "add" }} />
        </details>
      )}

      <section className="g-section" aria-labelledby="all-costs">
        <h2 id="all-costs">{t("Costs")}{" "}{total > 0 && <small>{total}</small>}</h2>
        {total === 0 ? <Empty>{t("Nothing yet. Add the first thing someone paid for.")}</Empty> : (
          <ul className="cost-list">
            {costs.map((c) => (
              <li key={c.id} data-opens={c.url} className={`card cost${c.payment ? " payment" : ""}`}>
                <div className="cost-main">
                  <div className="cost-title"><b><a href={c.url}>{c.description || t("Payment")}</a></b><span className="cost-amount">{c.amount} <small>{c.currency}</small>
                    {c.in_pot && <small className="muted cost-in-pot">{c.rough ? t("about {amount}", { amount: c.in_pot }) : c.in_pot}</small>}
                    {c.no_rate && <small className="muted cost-in-pot">{t("no rate yet")}</small>}</span></div>
                  <div className="small muted">
                    {c.date}{!c.payment && <> · {c.paid_by_you ? t("You paid") : t("{name} paid", { name: c.paid_by })} · {c.split.toLowerCase()}{c.category && ` · ${c.category}`}{c.label && ` · ${c.label}`}</>}
                  </div>
                  {!c.payment && (
                    <ul className="cost-parts small">
                      {c.parts.map((p) => <li key={p.name} className={p.you ? "you" : ""}>{p.you ? t("You") : p.name} <b>{p.amount}</b></li>)}
                    </ul>
                  )}
                  {c.notes && <Prose text={c.notes} className="small cost-notes" />}
                  <Pictures list={c.receipts} of={c.description} />
                  {c.mine && (
                    <details className="fold small cost-mine">
                      <summary>{t("Not a shared cost?")}</summary>
                      <p className="muted">{t("Take it out of the pot and keep it in your own money. The others will no longer see it, and the balance forgets it.")}</p>
                      <div className="button-row">
                        <PostButton className="button secondary small" to={urls.self} data={{ do: "mine", id: c.id, kind: "personal" }}>{t("Only mine")}</PostButton>
                        <PostButton className="button secondary small" to={urls.self} data={{ do: "mine", id: c.id, kind: "work" }}>{t("Work expense")}</PostButton>
                      </div>
                    </details>
                  )}
                </div>
                {c.can_change && (
                  <div className="cost-actions">
                    {c.edit_url && <a className="icon-button" href={c.edit_url} aria-label={t("Change {description}", { description: c.description })}><Icon name="edit" /></a>}
                    <PostButton className="icon-button" to={urls.self} data={{ do: "delete", id: c.id }} danger act={pot ? t("Remove") : t("Delete")} confirm={pot ? t("Remove “{description}”? It can be put back.", { description: c.description }) : t("Delete “{description}”?", { description: c.description })} aria-label={t("Delete {description}", { description: c.description })}><Icon name="trash" /></PostButton>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        <Pager pager={pager} label={t("More costs")} />
      </section>
      {pot && pot.removed.length > 0 && (
        <section className="g-section" aria-labelledby="removed">
          <h2 id="removed">{t("Removed")}</h2>
          <ul className="card pot-move">
            {pot.removed.map((c) => (
              <li key={c.id}>
                <span>{c.description} <span className="muted">{c.amount} {c.currency}{c.by && <>{" · "}{t("removed by {name}", { name: c.by })}</>}</span></span>
                <PostButton className="button secondary small" to={urls.self} data={{ do: "restore", id: c.id }}>{t("Put back")}</PostButton>
              </li>
            ))}
          </ul>
        </section>
      )}
      {pot && pot.changes.length > 0 && (
        <details className="card g-fold">
          <summary>{t("Who changed what")}</summary>
          <ul className="pot-changes small">
            {pot.changes.map((c, i) => <li key={i}><span className="muted">{c.when}</span> <b>{c.who}</b> {c.what}</li>)}
          </ul>
        </details>
      )}
    </div>
  );
}
