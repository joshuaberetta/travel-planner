/* The monthly check: a line for each account, filled in from the last time. */
import { useState } from "react";
import { Back } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { t, T } from "../i18n";

interface Line {
  code: string; name: string; currency: string; kind: string; kind_label: string;
  amount: string; value: string; out: boolean; since: string; error: string; lent: string;
}
interface Props {
  title: string; back: string; currency: string; today: string; date: string; new_money: string; note: string;
  first: boolean; is_new: boolean; same_day_url?: string; lines: Line[]; error: string; given_total: string; new_money_error: string;
}

export default function Check(p: Props) {
  const wrong = p.lines.filter((l) => l.error);
  return (
    <div className="narrow">
      <Back href={p.back}>{t("Net worth")}</Back>
      <h1>{p.title}</h1>
      {(p.error || wrong.length > 0) && (
        <div className="card error box" role="alert">
          <p>{p.error || t("Some lines need a look. Nothing was saved.")}{p.same_day_url && <>{" "}<a href={p.same_day_url}>{t("Open that day's check")}</a></>}</p>
          {wrong.length > 0 && <ul>{wrong.map((l) => <li key={l.code}><a href={`#fw-a-${l.code}`}>{l.name}</a>: {l.error}</li>)}</ul>}
        </div>
      )}
      {p.lines.length === 0
        ? <p>{t("Add an account first.")} <a href={p.back}>{t("Net worth")}</a></p>
        : (
          <Form className="form">
            <p><label htmlFor="fw-date">{t("Day")}</label>
              <input id="fw-date" type="date" name="date" defaultValue={p.date} max={p.today} required /></p>
            {p.lines.map((l) => <Account key={l.code + l.error} line={l} main={p.currency} />)}
            {!p.first && (
              <p><label htmlFor="fw-new">{t("Put in since the check before, in {currency}", { currency: p.currency })}</label>
                <input id="fw-new" name="new_money" inputMode="text" defaultValue={p.new_money} autoComplete="off" aria-describedby="fw-new-help" aria-invalid={!!p.new_money_error} />
                <small className="muted fw-help" id="fw-new-help">{t("Less what you took out, so it can be below zero. With it you see what the market did. Leave it empty if you don't know.")}</small>
                {p.new_money_error && <small className="error fw-wrong">{p.new_money_error}</small>}</p>
            )}
            <p><label htmlFor="fw-note">{t("Note")}</label>
              <input id="fw-note" name="note" defaultValue={p.note} maxLength={300} autoComplete="off" /></p>
            {p.given_total && <p className="muted">{t("Your own total for this day was {amount}.", { amount: `${p.given_total} ${p.currency}` })}</p>}
            <div className="form-actions">
              <button type="submit" className="button">{t("Save")}</button>
              <a href={p.back}>{t("Cancel")}</a>
              {!p.is_new && <PostButton to="" data={{ do: "remove" }} className="link danger" keepScroll={false} confirm={t("Delete this check with all its totals? This can't be undone.")}>{t("Delete")}</PostButton>}
            </div>
          </Form>
        )}
    </div>
  );
}

function Account({ line: l, main }: { line: Line; main: string }) {
  const [amount, setAmount] = useState(l.amount);
  const [typed, setTyped] = useState(!!l.value || !!l.error);
  const id = `fw-a-${l.code}`;
  const last = l.since && amount === l.amount;
  return (
    <fieldset className={`fw-line${l.error ? " wrong" : ""}`}>
      <legend className="sr-only">{l.name}</legend>
      <label htmlFor={id}>{l.name} <small className="muted">{l.kind_label}</small></label>
      <span className="fw-amount">
        <input id={id} name={`amount-${l.code}`} value={amount} onChange={(ev) => setAmount(ev.target.value)} autoComplete="off" aria-invalid={!!l.error} aria-describedby={`${id}-more`} />
        <span className="muted">{l.currency}</span>
      </span>
      <small className="muted" id={`${id}-more`}>
        {last && <span className="fw-since">{t("From {date}. Change it if it moved.", { date: l.since })} </span>}
        {l.kind === "debt" && t("What you still owe, without a minus.")}
        {l.lent && amount !== l.lent && <button type="button" className="link" onClick={() => setAmount(l.lent)}>{t("Use {amount}, still to come back of what you lent", { amount: `${l.lent} ${l.currency}` })}</button>}
      </small>
      {l.currency !== main && (typed
        ? (
          <span className="fw-value">
            <label htmlFor={`${id}-v`}><T text="Worth in {currency}, if you want to type it" currency={main} /></label>
            <input id={`${id}-v`} name={`value-${l.code}`} defaultValue={l.value} autoComplete="off" />
          </span>
        )
        : <button type="button" className="link fw-small" onClick={() => setTyped(true)}>{t("Type its worth in {currency} yourself", { currency: main })}</button>)}
      {amount.trim() === "" && <label className="check"><input type="checkbox" name={`out-${l.code}`} defaultChecked={l.out} /> {t("Leave it out of this check")}</label>}
      {l.error && <small className="error fw-wrong">{l.error}</small>}
    </fieldset>
  );
}

