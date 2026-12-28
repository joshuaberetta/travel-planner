import { Back } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { number, t, tn } from "../../../i18n";
import { ItemCard } from "./parts";
import type { Choice, Item, Visit } from "./types";

interface Props {
  title: string; country: string; reference: string; accident: boolean; hospital_stay: boolean;
  status: string; status_label: string; statuses: Choice[];
  paid: string; refused: string; currency: string; reply_by: string; refused_on: string; appeals: number;
  over: boolean; ask_files: boolean; reminders: boolean;
  template: { own?: boolean; name: string; version: string; source: string; checked: string; notes: string[] };
  exclusions: string; visit_kinds: Choice[]; log_kinds: Choice[]; expenses: Choice[]; today: string;
  log: { id: number; kind: string; date: string; text: string }[];
  visits: Visit[]; whole: Item[];
  counts: { missing: number; incomplete: number; complete: number; skipped: number };
  missing: string[]; warnings: string[];
  deadlines: { what: string; date: string; iso: string; note: string }[];
  claimed: { currency: string; amount: string }[];
  money_offers?: { kind: string; text: string; button: string; can_apply: boolean; expenses: { id: number; description: string; amount: string; url: string }[] }[];
  urls: { back: string; self: string; upload: string; clinic: string; export: string; delete: string; policy: string; packet: string };
}

/** One claim: its visits, what each needs, what is missing and the dates. */
export default function Claim(p: Props) {
  const { urls } = p;
  return (
    <div className="narrow claim">
      <Back href={urls.back}>{t("Insurance claims")}</Back>
      <h1>{p.title}</h1>
      <p><span className="pill">{p.status_label}</span>{" "}
        {p.claimed.map((c) => <span key={c.currency} className="muted">{t("Claiming {amount} {currency}", { amount: number(Number(c.amount), { minimumFractionDigits: 2, useGrouping: "always" } as Intl.NumberFormatOptions), currency: c.currency })} </span>)}</p>

      {p.ask_files && (
        <section className="card claim-ask" aria-labelledby="keep">
          <h2 id="keep">{t("Keep or delete this claim's files?")}</h2>
          <p>{t("The claim is over. Its documents stay until you say otherwise.")}</p>
          <div className="form-actions wrap">
            <PostButton className="button secondary" to={urls.self} data={{ do: "keep" }}>{t("Keep them")}</PostButton>
            <PostButton className="button danger" to={urls.self} data={{ do: "delete_files" }} confirm={t("Delete every file of this claim? They can't be brought back.")}>{t("Delete the files")}</PostButton>
          </div>
        </section>
      )}

      {p.warnings.map((w) => <p key={w} className="card claim-warning">{w}</p>)}

      {(p.money_offers ?? []).map((o) => (
        <section key={o.kind} className="card" aria-label={t("This claim and your spending")}>
          <h2>{t("This claim and your spending")}</h2>
          <p>{o.text}</p>
          <ul>
            {o.expenses.map((e) => <li key={e.id}><a href={e.url}>{e.description}</a> <span className="muted">{e.amount}</span></li>)}
          </ul>
          {o.can_apply
            ? <div className="form-actions wrap"><PostButton className="button secondary" to={urls.self} data={{ do: "money", kind: o.kind }}>{o.button}</PostButton></div>
            : null}
          <p className="muted small">{t("Nothing changes unless you say so. The expense is not told which claim it is in.")}</p>
        </section>
      ))}

      {p.deadlines.length > 0 && (
        <section className="card" aria-labelledby="dates">
          <h2 id="dates">{t("Dates")}</h2>
          <ul className="claim-dates">
            {p.deadlines.map((d) => (
              <li key={d.what}><strong>{d.what}: <time dateTime={d.iso}>{d.date}</time></strong>{d.note && <span className="muted small"> {d.note}</span>}</li>
            ))}
          </ul>
        </section>
      )}

      <section className="card" aria-labelledby="missing">
        <h2 id="missing">{p.missing.length ? t("Still to sort out") : t("Nothing is missing")}</h2>
        {p.missing.length > 0
          ? <ul className="claim-missing">{p.missing.map((m) => <li key={m}>{m}</li>)}</ul>
          : <p className="muted">{t("Every document on the list is there and checked. Sending it is yours to do.")}</p>}
        <p className="muted small">{[
          tn("{n} document complete", "{n} documents complete", p.counts.complete),
          tn("{n} incomplete document", "{n} incomplete documents", p.counts.incomplete),
          tn("{n} document missing", "{n} documents missing", p.counts.missing),
        ].join(" · ")}</p>
        <p className="form-actions wrap"><a className="button" href={urls.clinic}>{t("Before you leave the clinic")}</a>
          <a className="button secondary" href={urls.packet}>{t("Build the packet")}</a></p>
      </section>

      {p.visits.map((v) => (
        <section key={v.id} className="card" aria-label={v.provider}>
          <div className="claim-item-head">
            <h2>{v.provider} <span className="muted small">{v.kind_label} · {v.date}</span></h2>
            <PostButton className="link small" to={urls.self} data={{ do: "visit_remove", id: v.id }} danger confirm={t("Remove this visit, with its payments and files?")}>{t("Remove")}</PostButton>
          </div>
          {v.outside && <p className="error small">{t("This date falls outside every period of your policy.")}</p>}
          {v.items.map((i) => <ItemCard key={i.id} item={i} to={urls.self} upload={urls.upload} />)}
          {v.payments.map((pay) => (
            <div key={pay.id} className="claim-payment">
              <div className="claim-item-head">
                <h3>{t("Paid {amount} {currency}", { amount: pay.shown ?? pay.amount, currency: pay.currency })} <span className="muted small">{pay.paid_on}{pay.expense && ` · ${pay.expense}`}</span></h3>
                <PostButton className="link small" to={urls.self} data={{ do: "payment_remove", id: pay.id }} danger confirm={t("Remove this payment, with its files?")}>{t("Remove")}</PostButton>
              </div>
              {pay.items.map((i) => <ItemCard key={i.id} item={i} to={urls.self} upload={urls.upload} />)}
            </div>
          ))}
          <details key={`pay-${v.payments.length}`}>
            <summary>{t("Add a payment")}</summary>
            <Form action={urls.self} keepScroll className="form">
              <input type="hidden" name="do" value="payment" />
              <input type="hidden" name="visit" value={v.id} />
              <div className="claim-row">
                <p><label htmlFor={`amount-${v.id}`}>{t("Amount")}</label><input id={`amount-${v.id}`} name="amount" inputMode="decimal" required autoComplete="off" /></p>
                <p><label htmlFor={`currency-${v.id}`}>{t("Currency")}</label><input id={`currency-${v.id}`} name="currency" maxLength={3} size={5} required autoComplete="off" /></p>
                <p><label htmlFor={`paid-${v.id}`}>{t("Paid on")}</label><input id={`paid-${v.id}`} name="paid_on" type="date" defaultValue={v.iso} /></p>
              </div>
              {p.expenses.length > 0 && (
                <p><label htmlFor={`expense-${v.id}`}>{t("One of your expenses (optional)")}</label>
                  <select id={`expense-${v.id}`} name="expense" defaultValue="">
                    <option value="">{t("None")}</option>
                    {p.expenses.map((e) => <option key={e.value} value={e.value}>{e.label}</option>)}
                  </select></p>
              )}
              <div className="form-actions"><button type="submit" className="button secondary">{t("Add payment")}</button></div>
            </Form>
          </details>
        </section>
      ))}

      {p.whole.length > 0 && (
        <section className="card" aria-labelledby="whole">
          <h2 id="whole">{t("For the whole claim")}</h2>
          {p.whole.map((i) => <ItemCard key={i.id} item={i} to={urls.self} upload={urls.upload} />)}
        </section>
      )}

      <section className="card form" aria-labelledby="add-visit">
        <h2 id="add-visit">{t("Add a visit")}</h2>
        <Form action={urls.self} keepScroll key={`visit-${p.visits.length}`}>
          <input type="hidden" name="do" value="visit" />
          <p><label htmlFor="visit-provider">{t("Where")}</label><input id="visit-provider" name="provider" maxLength={120} required autoComplete="off" /></p>
          <div className="claim-row">
            <p><label htmlFor="visit-kind">{t("Kind")}</label>
              <select id="visit-kind" name="kind">{p.visit_kinds.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select></p>
            <p><label htmlFor="visit-date">{t("Date")}</label><input id="visit-date" name="date" type="date" defaultValue={p.today} required /></p>
          </div>
          <p><label><input type="checkbox" name="tests" /> {t("Tests were done (blood, scans, X-rays)")}</label></p>
          <div className="form-actions"><button type="submit" className="button secondary">{t("Add visit")}</button></div>
        </Form>
        <Form action={urls.self} keepScroll key={`item-${p.counts.missing + p.counts.incomplete + p.counts.complete + p.counts.skipped}`}>
          <input type="hidden" name="do" value="item" />
          <p><label htmlFor="item-label">{t("Another document this claim needs")}</label><input id="item-label" name="label" maxLength={120} required autoComplete="off" /></p>
          <div className="form-actions"><button type="submit" className="button secondary">{t("Add to the list")}</button></div>
        </Form>
      </section>

      <section className="card form" aria-labelledby="status">
        <h2 id="status">{t("Where it stands")}</h2>
        <Form action={urls.self} keepScroll>
          <input type="hidden" name="do" value="status" />
          <p><label htmlFor="claim-status">{t("Status")}</label>
            <select id="claim-status" name="status" defaultValue={p.status}>{p.statuses.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select></p>
          <div className="claim-row">
            <p><label htmlFor="claim-reply">{t("Reply by")}</label><input id="claim-reply" name="reply_by" type="date" defaultValue={p.reply_by} /></p>
            <p><label htmlFor="claim-refused-on">{t("Refused on")}</label><input id="claim-refused-on" name="refused_on" type="date" defaultValue={p.refused_on} /></p>
            <p><label htmlFor="claim-appeals">{t("Appeals made")}</label><input id="claim-appeals" name="appeals" type="number" min={0} max={9} defaultValue={p.appeals} /></p>
          </div>
          <div className="claim-row">
            <p><label htmlFor="claim-paid">{t("Paid by the insurer")}</label><input id="claim-paid" name="paid" inputMode="decimal" defaultValue={p.paid} autoComplete="off" /></p>
            <p><label htmlFor="claim-refused">{t("Refused")}</label><input id="claim-refused" name="refused" inputMode="decimal" defaultValue={p.refused} autoComplete="off" /></p>
            <p><label htmlFor="claim-currency">{t("Currency")}</label><input id="claim-currency" name="currency" maxLength={3} size={5} defaultValue={p.currency} autoComplete="off" /></p>
          </div>
          <div className="form-actions"><button type="submit" className="button secondary">{t("Save")}</button></div>
        </Form>
      </section>

      <section className="card form" aria-labelledby="log">
        <h2 id="log">{t("What was sent and asked")}</h2>
        {p.log.length > 0 && (
          <ul className="claim-log">
            {p.log.map((l) => (
              <li key={l.id}><span><strong>{l.date}</strong> · {l.kind}{l.text && `: ${l.text}`}</span>
                <PostButton className="link small" to={urls.self} data={{ do: "log_remove", id: l.id }}>{t("Remove")}</PostButton></li>
            ))}
          </ul>
        )}
        <Form action={urls.self} keepScroll key={`log-${p.log.length}`}>
          <input type="hidden" name="do" value="log" />
          <div className="claim-row">
            <p><label htmlFor="log-kind">{t("What happened")}</label>
              <select id="log-kind" name="kind">{p.log_kinds.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}</select></p>
            <p><label htmlFor="log-date">{t("Date")}</label><input id="log-date" name="date" type="date" defaultValue={p.today} required /></p>
          </div>
          <p><label htmlFor="log-text">{t("Note (optional)")}</label><input id="log-text" name="text" maxLength={300} autoComplete="off" /></p>
          <div className="form-actions"><button type="submit" className="button secondary">{t("Add to the log")}</button></div>
        </Form>
      </section>

      <details className="card form">
        <summary>{t("Claim details")}</summary>
        <Form action={urls.self} keepScroll>
          <input type="hidden" name="do" value="save" />
          <p><label htmlFor="claim-title">{t("Title")}</label><input id="claim-title" name="title" maxLength={120} defaultValue={p.title} required autoComplete="off" /></p>
          <div className="claim-row">
            <p><label htmlFor="claim-country">{t("Country (two letters)")}</label><input id="claim-country" name="country" maxLength={2} size={4} defaultValue={p.country} autoComplete="off" /></p>
            <p><label htmlFor="claim-reference">{t("Insurer's reference")}</label><input id="claim-reference" name="reference" maxLength={80} defaultValue={p.reference} autoComplete="off" /></p>
          </div>
          <p><label><input type="checkbox" name="accident" defaultChecked={p.accident} /> {t("It was an accident")}</label></p>
          <p><label><input type="checkbox" name="hospital_stay" defaultChecked={p.hospital_stay} /> {t("It includes a hospital stay")}</label></p>
          <input type="hidden" name="reminders_shown" value="1" />
          <p><label><input type="checkbox" name="reminders" defaultChecked={p.reminders} /> {t("Remind me of this claim's dates by email and on my phone")}</label>
            <span className="help">{t("14, 7 and 2 days before, and on the day. A reminder never names the claim, a clinic or an amount.")}</span></p>
          <div className="form-actions"><button type="submit" className="button secondary">{t("Save")}</button></div>
        </Form>
      </details>

      <section className="card">
        <h2>{p.template.own ? p.template.name : t("The checklist")}</h2>
        <p className="muted small">{t("Checklist version {version}. Source: {source}. Last checked {date}.", { version: p.template.version, source: p.template.source.replace(/[.。]\s*$/, ""), date: p.template.checked })}</p>
        {p.template.notes.length > 0 && <ul className="small">{p.template.notes.map((n) => <li key={n}>{n}</li>)}</ul>}
        <p className="muted small">{p.exclusions}</p>
      </section>

      <p className="form-actions wrap">
        <a href={urls.export} className="button secondary" download>{t("Download everything")}</a>
        <PostButton className="link danger" to={urls.delete} keepScroll={false} data={{}} confirm={t("Delete this claim, its log and every file? Nothing brings it back.")}>{t("Delete this claim")}</PostButton>
      </p>
      <p className="muted small">{t("No other user can open these files, and a connected assistant only if you switch that on. Deleted files are gone from the site at once; copies in backups expire within 30 days.")}</p>
    </div>
  );
}
