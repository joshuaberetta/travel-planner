/* Earlier months from a list: paste it, look at the sums next to your own
   totals, save. Nothing is stored until the last step. */
import { useState } from "react";
import { money } from "@/components/CostForm";
import { CurrencySelect } from "@/components/CurrencySelect";
import { Back } from "@/components/bits";
import { Form } from "@/lib/router";
import { t, tn } from "../i18n";

interface Day {
  date: string; label: string; given: number | null; sum: number; difference: number | null; off: boolean;
  lines: { name: string; worth: number; amount: number; currency: string }[];
}
interface Props {
  back: string; text: string; own: boolean; currency: string; error: string; kinds: [string, string][]; currencies: string[];
  accounts: { name: string; kind: string; currency: string }[];
  preview: null | { token: string; off: number; problems: string[]; more_problems: number; days: Day[] };
}

export default function Import(p: Props) {
  const seen = p.preview, unread = !seen || (seen.days.length === 0 && seen.problems.length > 0);
  return (
    <div className="narrow fw">
      <Back href={p.back}>{t("Net worth")}</Back>
      <h1>{t("Add earlier months")}</h1>
      <p className="lede">{t("Paste them from your own spreadsheet. You see every sum next to your own total before anything is saved.")}</p>
      {p.error && <div className="card error box" role="alert"><p>{p.error}</p></div>}
      <Form className="form">
        <Paste {...p} open={unread} />
        {seen && (
          <>
            {p.accounts.length > 0 && (
              <section>
                <h2>{t("New accounts")}</h2>
                <p className="muted">{t("Say what each one is. Leave out a column that isn't an account, such as a subtotal.")}</p>
                {p.accounts.map((a, n) => (
                  <fieldset key={`${a.name}-${a.kind}-${a.currency}`} className="fw-line">
                    <legend className="sr-only">{a.name}</legend>
                    <strong>{a.name}</strong>
                    <input type="hidden" name={`name-${n}`} value={a.name} />
                    <span className="fw-pair">
                      <select name={`kind-${n}`} defaultValue={a.kind} aria-label={t("Kind")}>
                        {p.kinds.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
                        <option value="skip">{t("Not an account: leave it out")}</option>
                      </select>
                      <CurrencySelect name={`currency-${n}`} codes={p.currencies} defaultValue={a.currency} aria-label={t("Currency")} />
                    </span>
                  </fieldset>
                ))}
                <p><button type="submit" name="do" value="look" formNoValidate className="button secondary">{t("Work it out again")}</button></p>
              </section>
            )}
            {seen.problems.length > 0 && (
              <div className="card error box" role="alert">
                <p>{t("These need a look before anything can be saved.")}</p>
                <ul>{seen.problems.map((x) => <li key={x}>{x}</li>)}</ul>
                {seen.more_problems > 0 && <p>{t("And {count} more.", { count: seen.more_problems })}</p>}
              </div>
            )}
            {seen.days.length > 0 && <Sums days={seen.days} currency={p.currency} />}
            {seen.token && (
              <section>
                <input type="hidden" name="token" value={seen.token} />
                {seen.off > 0 && (
                  <p><label className="check"><input key={seen.token} type="checkbox" name="accept" required /> {tn("{n} total differs. Save the sums as they are here, and keep my own total beside them.", "{n} totals differ. Save the sums as they are here, and keep my own totals beside them.", seen.off)}</label></p>
                )}
                <div className="form-actions">
                  <button type="submit" name="do" value="save" className="button">{tn("Save {n} check", "Save {n} checks", seen.days.length)}</button>
                  <a href={p.back}>{t("Cancel")}</a>
                </div>
                <p className="muted small">{t("You can take them all out again in one go.")}</p>
              </section>
            )}
          </>
        )}
      </Form>
    </div>
  );
}

function Paste({ text, own, currency, open }: Props & { open: boolean }) {
  const fields = (
    <>
      <p><label htmlFor="fw-paste" className={open ? undefined : "sr-only"}>{t("Your list")}</label>
        <textarea id="fw-paste" name="text" rows={8} required defaultValue={text} dir="auto" className="fw-paste" spellCheck={false} autoComplete="off" aria-describedby="fw-paste-help" />
        <small className="muted fw-help" id="fw-paste-help">{t("With the headings. A row for each day: Date, then a column for each account, and Total. Or a row for each account: Date, Account, Value. A column called Put in is read too.")}</small></p>
      <fieldset className="fw-choice">
        <legend>{t("The figures are in")}</legend>
        <label className="check"><input type="radio" name="figures" value="main" defaultChecked={!own} /> {t("{currency}, all of them", { currency })}</label>
        <label className="check"><input type="radio" name="figures" value="own" defaultChecked={own} /> {t("each account's own currency, with the total in {currency}", { currency })}</label>
      </fieldset>
      <p><button type="submit" name="do" value="look" className={`button${open ? "" : " secondary"}`} formNoValidate={!open}>{t("See the sums")}</button></p>
    </>
  );
  return open ? fields : <details className="fw-list-box"><summary>{t("Your list")}</summary>{fields}</details>;
}

function Sums({ days, currency }: { days: Day[]; currency: string }) {
  const [only, setOnly] = useState(false);
  const [open, setOpen] = useState("");
  const off = days.filter((d) => d.off).length, none = days.filter((d) => d.given === null).length;
  return (
    <section>
      <h2>{t("Your totals and the sums here")}</h2>
      <p>
        {off ? tn("{n} day differs by more than 1.", "{n} days differ by more than 1.", off) : t("No day differs by more than 1.")}{" "}
        {none > 0 && tn("{n} day has no total of yours to compare.", "{n} days have no total of yours to compare.", none)}
      </p>
      {off > 0 && off < days.length && <p><label className="check"><input type="checkbox" checked={only} onChange={(ev) => setOnly(ev.target.checked)} /> {t("Only the days that differ")}</label></p>}
      <div className="table-wrap fw-scroll" tabIndex={0} role="region" aria-label={t("Your totals and the sums here")}>
        <table className="money fw-table">
          <thead><tr><th>{t("Day")}</th><th>{t("Yours")}</th><th>{t("Here")}</th><th>{t("Difference")}</th></tr></thead>
          {days.filter((d) => !only || d.off).map((d) => (
            <tbody key={d.date} className={d.off ? "fw-off" : undefined}>
              <tr>
                <td><button type="button" className="link" aria-expanded={open === d.date} onClick={() => setOpen(open === d.date ? "" : d.date)}>{d.label}</button></td>
                <td><bdi>{d.given === null ? "" : money(d.given, currency)}</bdi></td>
                <td><bdi>{money(d.sum, currency)}</bdi></td>
                <td>{d.difference === null ? "" : <bdi>{d.difference > 0 ? "+" : ""}{money(d.difference, currency)}</bdi>}</td>
              </tr>
              {open === d.date && d.lines.map((l) => (
                <tr key={l.name} className="fw-sub">
                  <td colSpan={2}>{l.name}{l.currency !== currency && <small className="muted"><bdi>{money(l.amount, l.currency)} {l.currency}</bdi></small>}</td>
                  <td><bdi>{money(l.worth, currency)}</bdi></td><td />
                </tr>
              ))}
            </tbody>
          ))}
        </table>
      </div>
    </section>
  );
}
