/* The form for a shared cost on a group trip: what, how much, who paid, and
   how it is split (equally, by shares, by percentage or by amount). The
   server does the real sums; what each person pays is previewed here. */
import { CurrencySelect } from "@/components/CurrencySelect";
import { useMemo, useState } from "react";
import { AlreadyEntered, FormErrors, MARKS_HINT } from "@/components/Form";
import { Form } from "@/lib/router";
import { number, T, t, tn } from "../../i18n";

export interface CostFormData {
  values: {
    description: string; amount: string; currency: string; date: string; category: string; own_category?: string;
    paid_by: number | null; split: string; parts: Record<string, string>; notes: string;
    label?: number | string;
  };
  /** A shared pot's trip labels; none on a group trip. */
  labels?: [number, string][] | null;
  people: { id: number; name: string; you: boolean }[];
  splits: [string, string][];
  categories: [string, string][]; own_categories?: string[];
  max_receipts: number;
}

const num = (text: string) => { const n = Number(String(text).replace(",", ".")); return Number.isFinite(n) ? n : 0; };
/** The total as the server will read it: "1.500" and "1 500" are fifteen hundred, "1.500,50" too. */
export function readAmount(text: string): number {
  let s = String(text).replace(/[\s\u00a0\u202f'’٬]/g, "").replace(/[٠-٩]/g, (d) => String(d.charCodeAt(0) - 0x0660)).replace(/[۰-۹]/g, (d) => String(d.charCodeAt(0) - 0x06f0));
  if (s.includes("٫")) {
    // The Arabic decimal sign says which part is which.
    const [whole, cents] = [s.slice(0, s.indexOf("٫")).replace(/[.,]/g, ""), s.slice(s.indexOf("٫") + 1)];
    return /^\d+$/.test(whole) && /^\d+$/.test(cents) ? Number(`${whole}.${cents}`) : 0;
  }
  s = s.trim();
  if (!/^\d[\d.,]*$/.test(s) || /[.,]$/.test(s)) return 0;
  const signs = s.match(/[.,]/g) ?? [];
  if (signs.length === 0) return Number(s);
  // From here on as travel/amounts.py does it; amounts.json holds both to the same answers.
  const last = signs[signs.length - 1], other = last === "." ? "," : ".";
  const at = s.lastIndexOf(last);
  const whole = s.slice(0, at), cents = s.slice(at + 1);
  if (whole.includes(other) || signs.length > 1) {
    // Two kinds of sign, or one kind more than once: thousands, in threes.
    const mixed = whole.includes(other);
    if (mixed && (whole.includes(last) || cents.length > 2)) return 0;
    const groups = mixed ? whole.split(other) : s.split(last);
    if (groups[0].length > 3 || groups.slice(1).some((g) => g.length !== 3)) return 0;
    return Number(groups.join("") + (mixed ? `.${cents}` : ""));
  }
  if (cents.length === 3 && whole.length <= 3 && whole !== "0") return Number(whole + cents);
  return cents.length <= 2 || whole === "0" ? Number(`${whole}.${cents}`) : 0;
}
/** One person's part: an amount is read as the total is; shares and percentages are plain numbers. */
const part = (mode: string, text: string) => (mode === "amount" ? readAmount(text ?? "") : num(text));
// Grouped always, as the server writes amounts: Spanish leaves four digits ungrouped otherwise.
// A currency without cents, such as the yen, gets none, unless the sum has some.
export function money(n: number, currency = "") {
  const digits = NO_CENTS.has(currency) && Number.isInteger(n) ? 0 : 2;
  return number(n, { minimumFractionDigits: digits, maximumFractionDigits: digits, useGrouping: "always" } as Intl.NumberFormatOptions);
}
const NO_CENTS = new Set("BIF CLP DJF GNF ISK JPY KMF KRW PYG RWF UGX VND VUV XAF XOF XPF".split(" "));

export function CostForm({ form, action, errors, submit, receiptsLeft, extra, duplicate }: {
  form: CostFormData; action: string; errors: string[]; submit: string; receiptsLeft: number; extra?: Record<string, string>; duplicate?: string[];
}) {
  const v = form.values;
  const [amount, setAmount] = useState(v.amount);
  const [currency, setCurrency] = useState(v.currency);
  const [mode, setMode] = useState(v.split || "equal");
  const [inn, setInn] = useState<Record<number, boolean>>(() => Object.fromEntries(form.people.map((p) => [p.id, String(p.id) in v.parts])));
  const [parts, setParts] = useState<Record<number, string>>(() => Object.fromEntries(form.people.map((p) => [p.id, v.parts[String(p.id)] ?? ""])));
  const [files, setFiles] = useState(0);

  const total = readAmount(amount);
  const chosen = form.people.filter((p) => inn[p.id]);
  const preview = useMemo(() => {
    const out: Record<number, number> = {};
    if (mode === "equal") for (const p of chosen) out[p.id] = total / (chosen.length || 1);
    else if (mode === "amount") for (const p of chosen) out[p.id] = part(mode, parts[p.id]);
    else {
      const sum = chosen.reduce((s, p) => s + part(mode, parts[p.id]), 0);
      for (const p of chosen) out[p.id] = sum ? (total * part(mode, parts[p.id])) / sum : 0;
    }
    return out;
  }, [mode, chosen, parts, total]);
  const given = chosen.reduce((s, p) => s + part(mode, parts[p.id]), 0);
  let hint = "";
  let off = false;
  if (!chosen.length) { hint = t("Choose at least one person."); off = true; }
  else if (mode === "percent") { off = Math.abs(given - 100) > 0.005; hint = off ? given < 100 ? t("{given}% so far: {gap}% left", { given: +given.toFixed(2), gap: +(100 - given).toFixed(2) })
    : t("{given}% so far: {gap}% too much", { given: +given.toFixed(2), gap: +(given - 100).toFixed(2) }) : t("Adds up to 100%"); }
  else if (mode === "amount") { off = Math.abs(given - total) > 0.005; hint = off ? given < total ? t("{given} of {total}: {gap} left", { given: money(given), total: money(total), gap: money(total - given) })
    : t("{given} of {total}: {gap} too much", { given: money(given), total: money(total), gap: money(given - total) }) : t("Adds up"); }
  else if (mode === "shares") { off = given <= 0; hint = off ? t("Give each person a number of shares, such as 2 and 1.") : tn("{n} share in all", "{n} shares in all", +given.toFixed(2)); }
  else hint = total ? t("{amount} {currency} each", { amount: money(total / chosen.length), currency }) : "";
  const unit = mode === "percent" ? "%" : mode === "amount" ? currency : mode === "shares" ? t("shares") : "";

  return (
    <Form action={action} className="form cost-form" encType="multipart/form-data">
      {Object.entries(extra ?? {}).map(([k, val]) => <input key={k} type="hidden" name={k} value={val} />)}
      {errors.length > 0 && <FormErrors form={{ errors }} />}
      <AlreadyEntered items={duplicate} />
      <p className="cost-what">
        <label htmlFor="cost-description">{t("What was it for?")}</label>
        <input id="cost-description" name="description" defaultValue={v.description} maxLength={200} required />
      </p>
      <div className="cost-grid">
        <p><label htmlFor="cost-amount">{t("Amount")}</label>
          <input id="cost-amount" name="amount" inputMode="decimal" value={amount} onChange={(e) => setAmount(e.target.value)} required /></p>
        <p><label htmlFor="cost-currency">{t("Currency")}</label>
          <CurrencySelect id="cost-currency" name="currency" value={currency} onChange={(e) => setCurrency(e.target.value)} required /></p>
        <p><label htmlFor="cost-date">{t("Date")}</label>
          <input id="cost-date" name="date" type="date" defaultValue={v.date} required /></p>
        <p><label htmlFor="cost-paid">{t("Paid by")}</label>
          <select id="cost-paid" name="paid_by" defaultValue={v.paid_by ?? ""} required>
            {v.paid_by === null && <option value="">{t("Choose")}</option>}
            {form.people.map((p) => <option key={p.id} value={p.id}>{p.you ? t("{name} (you)", { name: p.name }) : p.name}</option>)}
          </select></p>
        <p><label htmlFor="cost-category">{t("Category")}</label>
          <select id="cost-category" name="category" defaultValue={v.category}>
            {form.categories.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select></p>
        <p><label htmlFor="cost-own-category">{t("A category of your own")}</label>
          <input id="cost-own-category" name="own_category" defaultValue={v.own_category ?? ""} maxLength={40} list="cost-own-categories" autoComplete="off" />
          <datalist id="cost-own-categories">{(form.own_categories ?? []).map((n) => <option key={n} value={n} />)}</datalist></p>
        {form.labels && (
          <p><label htmlFor="cost-label">{t("Trip")}</label>
            <select id="cost-label" name="label" defaultValue={v.label ?? ""}>
              <option value="">{t("No trip")}</option>
              {form.labels.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select></p>
        )}
      </div>

      <fieldset className="cost-split">
        <legend>{t("Split")}</legend>
        <div className="seg" role="group" aria-label={t("How to split it")}>
          {form.splits.map(([value, label]) => (
            <button key={value} type="button" aria-pressed={mode === value} onClick={() => setMode(value)}>{label}</button>
          ))}
        </div>
        <input type="hidden" name="split" value={mode} />
        <ul className="cost-people">
          {form.people.map((p) => (
            <li key={p.id} className={inn[p.id] ? "" : "out"}>
              <label className="cost-who">
                <input type="checkbox" name={`in_${p.id}`} checked={!!inn[p.id]} onChange={(e) => setInn({ ...inn, [p.id]: e.target.checked })} />
                <span>{p.name}{p.you && <span className="muted">{" "}{t("(you)")}</span>}</span>
              </label>
              {mode !== "equal" && inn[p.id] && (
                <span className="cost-part">
                  <input name={`part_${p.id}`} inputMode="decimal" value={parts[p.id]} aria-label={`${p.name}: ${unit}`}
                    onChange={(e) => setParts({ ...parts, [p.id]: e.target.value })} />
                  <span className="muted small">{unit}</span>
                </span>
              )}
              <span className="cost-pays small muted">{inn[p.id] && total > 0 && mode !== "amount" ? `${money(preview[p.id] ?? 0)} ${currency}` : ""}</span>
            </li>
          ))}
        </ul>
        <p className={`cost-hint small ${off ? "error" : "muted"}`} role="status">{hint}</p>
      </fieldset>

      <p><label htmlFor="cost-notes"><T text="Notes <span>(optional)</span>" span={<span className="muted" />} /></label>
        <textarea id="cost-notes" name="notes" rows={2} defaultValue={v.notes} maxLength={2000} aria-describedby="cost-notes-help" />
        <small className="muted" id="cost-notes-help">{MARKS_HINT()}</small></p>

      {receiptsLeft > 0 && (
        <p>
          <label htmlFor="cost-receipts">{t("Receipts")}{" "}<span className="muted">{tn("(optional, up to {n} picture)", "(optional, up to {n} pictures)", receiptsLeft)}</span></label>
          <input id="cost-receipts" name="receipts" type="file" accept="image/jpeg,image/png,image/webp" multiple={receiptsLeft > 1}
            onChange={(e) => setFiles(e.target.files?.length ?? 0)} />
          {files > receiptsLeft && <span className="error small" role="alert"><T text="Only the first {receiptsLeft} will be kept." receiptsLeft={receiptsLeft} /></span>}
        </p>
      )}
      <div className="form-actions"><button type="submit" className="button">{submit}</button></div>
    </Form>
  );
}
