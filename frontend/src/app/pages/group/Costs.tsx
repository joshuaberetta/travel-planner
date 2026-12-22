/* A group trip's shared costs: what was spent, who owes whom, and the list.
   Every member sees this page; members and organisers add to it. */
import { CostForm, type CostFormData } from "@/components/CostForm";
import { Back, Empty, Locked } from "@/components/bits";
import { Icon } from "@/components/Icon";
import { PostButton } from "@/lib/router";
import "../../../styles/group.css";

export interface CostRow {
  id: number; payment: boolean; description: string; amount: string; currency: string; date: string;
  category: string; paid_by: string; paid_by_you: boolean; split: string; notes: string;
  parts: { name: string; you: boolean; amount: string }[];
  receipts: { id: number; url: string }[];
  can_change: boolean; edit_url: string | null;
}
interface Balance {
  currency: string;
  people: { name: string; you: boolean; amount: string; owed: boolean }[];
  settle: { from: string; from_id: number; to: string; to_id: number; amount: string; value: string; mine: boolean; can_record: boolean }[];
}
interface Props {
  trip: { code: string; title: string };
  can_add: boolean; locked: boolean; can_post: boolean;
  spent: { amount: string; currency: string }[];
  balances: Balance[];
  costs: CostRow[];
  form: CostFormData | null;
  errors: string[];
  urls: { self: string; trip: string; csv: string; xlsx: string; pricing: string };
}

export function Receipts({ list }: { list: CostRow["receipts"] }) {
  if (!list.length) return null;
  return (
    <span className="cost-receipts">
      {list.map((r, i) => <a key={r.id} href={r.url} target="_blank" rel="noopener"><img src={r.url} alt={`Receipt ${i + 1}`} loading="lazy" /></a>)}
    </span>
  );
}

export default function Costs({ trip, locked, can_post, spent, balances, costs, form, errors, urls }: Props) {
  return (
    <div className="narrow group-trip costs">
      <Back href={urls.trip}>{trip.title}</Back>
      <header className="g-section-head">
        <h1>Shared costs</h1>
        {costs.length > 0 && (
          <span className="cost-export small">
            <a href={urls.csv} download>CSV</a> <a href={urls.xlsx} download>Excel</a>
          </span>
        )}
      </header>
      <p className="muted">Who paid for what, and who owes whom. Everyone on the trip sees this; your own budget and spending stay private.</p>

      {locked && can_post && <Locked>Shared costs are part of Plus, and this trip's organiser isn't on it. What is here stays readable.</Locked>}

      {spent.length > 0 && (
        <p className="cost-spent">
          <span className="muted small">Spent so far</span>
          {spent.map((s) => <b key={s.currency}>{s.amount} <small>{s.currency}</small></b>)}
        </p>
      )}

      {balances.length > 0 ? (
        <section className="g-section" aria-labelledby="balances">
          <h2 id="balances">Who owes whom</h2>
          {balances.map((b) => (
            <div className="card cost-balance" key={b.currency}>
              {balances.length > 1 && <h3>{b.currency}</h3>}
              <ul className="cost-nets">
                {b.people.map((p) => (
                  <li key={p.name} className={p.owed ? "owed" : "owes"}>
                    <span>{p.name}{p.you && <span className="muted"> (you)</span>}</span>
                    <span>{p.owed ? "is owed" : "owes"} <b>{p.amount}</b> {b.currency}</span>
                  </li>
                ))}
              </ul>
              <h4>To settle up</h4>
              <ul className="cost-settle">
                {b.settle.map((s) => (
                  <li key={`${s.from_id}-${s.to_id}`}>
                    <span><b>{s.from}</b> pays <b>{s.to}</b> {s.amount} {b.currency}</span>
                    {s.can_record && (
                      <PostButton className="button secondary small" to={urls.self}
                        data={{ do: "payment", from: s.from_id, to: s.to_id, amount: s.value, currency: b.currency }}
                        confirm={`Record that ${s.from} paid ${s.to} ${s.amount} ${b.currency}?`}>Mark as paid</PostButton>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      ) : costs.length > 0 && <p className="cost-square"><Icon name="tick" /> Everyone is square.</p>}

      {form && (
        <details className="card g-fold" open={errors.length > 0 || costs.length === 0}>
          <summary><span className="g-plus" aria-hidden="true">+</span> Add a cost</summary>
          <CostForm form={form} action={urls.self} errors={errors} submit="Add cost" receiptsLeft={form.max_receipts} extra={{ do: "add" }} />
        </details>
      )}

      <section className="g-section" aria-labelledby="all-costs">
        <h2 id="all-costs">Costs {costs.length > 0 && <small>{costs.length}</small>}</h2>
        {costs.length === 0 ? <Empty>Nothing yet. Add the first thing someone paid for.</Empty> : (
          <ul className="cost-list">
            {costs.map((c) => (
              <li key={c.id} className={`card cost${c.payment ? " payment" : ""}`}>
                <div className="cost-main">
                  <div className="cost-title"><b>{c.description}</b><span className="cost-amount">{c.amount} <small>{c.currency}</small></span></div>
                  <div className="small muted">
                    {c.date}{!c.payment && <> · {c.paid_by_you ? "You" : c.paid_by} paid · {c.split.toLowerCase()}{c.category && ` · ${c.category}`}</>}
                  </div>
                  {!c.payment && (
                    <ul className="cost-parts small">
                      {c.parts.map((p) => <li key={p.name} className={p.you ? "you" : ""}>{p.you ? "You" : p.name} <b>{p.amount}</b></li>)}
                    </ul>
                  )}
                  {c.notes && <p className="small cost-notes">{c.notes}</p>}
                  <Receipts list={c.receipts} />
                </div>
                {c.can_change && (
                  <div className="cost-actions">
                    {c.edit_url && <a className="icon-button" href={c.edit_url} aria-label={`Change ${c.description}`}><Icon name="edit" /></a>}
                    <PostButton className="icon-button" to={urls.self} data={{ do: "delete", id: c.id }} confirm={`Delete “${c.description}”?`} aria-label={`Delete ${c.description}`}><Icon name="trash" /></PostButton>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
