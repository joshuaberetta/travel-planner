import { Back } from "@/components/bits";
import { money, readAmount } from "@/components/CostForm";
import { Form, PostButton } from "@/lib/router";
import { useState } from "react";
import { t } from "../../../i18n";

interface LineData { category: string; amount: string }
interface Copy { title: string; currency: string; total: string; lines: LineData[] }
interface Props {
  trip: string; month: string; currency: string; currencies: string[]; total: string; lines: LineData[];
  categories: { value: string; label: string }[]; suggest: Record<string, string>; hint: string;
  copies: Copy[]; has: boolean; back: string; inside?: Record<string, string>;
}

/** Set a budget in a few seconds: a total, and a line for any category that should have its own. */
export default function Budget(p: Props) {
  const [total, setTotal] = useState(p.total);
  const [currency, setCurrency] = useState(p.currency);
  const [lines, setLines] = useState<LineData[]>(p.lines);
  const taken = new Set(lines.map((l) => l.category.toLowerCase()));
  const free = p.categories.filter((c) => !taken.has(c.value.toLowerCase()));
  const label = (value: string) => p.categories.find((c) => c.value.toLowerCase() === value.toLowerCase())?.label ?? value;
  const set = (i: number, amount: string) => setLines(lines.map((l, n) => (n === i ? { ...l, amount } : l)));
  // One of the user's own counts inside its fixed category when that has a line too: not twice.
  const nested = (l: LineData) => { const parent = p.inside?.[l.category.toLowerCase()]; return Boolean(parent) && taken.has(parent!.toLowerCase()); };
  const sum = lines.reduce((a, l) => a + (nested(l) ? 0 : readAmount(l.amount)), 0);
  const whole = readAmount(total);
  const rest = whole - sum;
  const copy = (title: string) => {
    const from = p.copies.find((c) => c.title === title);
    if (!from) return;
    setTotal(from.total); setCurrency(from.currency); setLines(from.lines);
  };
  return (
    <div className="narrow">
      <Back href={p.back}>{p.trip || t("Money")}</Back>
      <h1>{p.trip ? t("Budget for {trip}", { trip: p.trip }) : t("Monthly budget")}</h1>
      <p className="lede">
        {p.trip
          ? t("What you mean to spend on this trip, whenever it is paid. Only you see it.")
          : t("What you mean to spend in a month. A change counts from {month} on; earlier months keep what they had. Only you see it.", { month: p.month })}
      </p>
      <Form className="card form budget-form">
        <input type="hidden" name="lines" value={JSON.stringify(lines)} />
        <div className="budget-row">
          <p><label htmlFor="budget-total">{p.trip ? t("In all") : t("In all, a month")}</label>
            <input id="budget-total" name="total" inputMode="decimal" autoComplete="off" value={total} placeholder={p.suggest[""] ?? ""} onChange={(e) => setTotal(e.target.value)} /></p>
          <p><label htmlFor="budget-currency">{t("Currency")}</label>
            <select id="budget-currency" name="currency" value={currency} onChange={(e) => setCurrency(e.target.value)}>
              {p.currencies.map((c) => <option key={c} value={c}>{c}</option>)}
            </select></p>
        </div>
        {p.hint && !total && (
          <p className="muted small">{p.hint} <button type="button" className="link" onClick={() => setTotal(p.suggest[""])}>{t("Use that")}</button></p>
        )}
        {lines.length > 0 && (
          <ul className="budget-edit">
            {lines.map((l, i) => (
              <li key={l.category}>
                <label htmlFor={`budget-${i}`}>{label(l.category)}</label>
                <input id={`budget-${i}`} inputMode="decimal" autoComplete="off" value={l.amount} placeholder={p.suggest[l.category] ?? ""} onChange={(e) => set(i, e.target.value)} />
                <button type="button" className="link small" onClick={() => setLines(lines.filter((_l, n) => n !== i))} aria-label={t("Remove {what}", { what: label(l.category) })}>{t("Remove")}</button>
              </li>
            ))}
          </ul>
        )}
        {free.length > 0 && (
          <p><label htmlFor="budget-add">{t("A category with its own budget")}</label>
            <select id="budget-add" value="" onChange={(e) => e.target.value && setLines([...lines, { category: e.target.value, amount: "" }])}>
              <option value="">{t("Add one…")}</option>
              {free.map((c) => <option key={c.value} value={c.value}>{c.label}</option>)}
            </select></p>
        )}
        {lines.length > 0 && whole > 0 && (
          <p className="muted small">
            {rest >= 0
              ? t("Everything else: {amount} {currency}.", { amount: money(rest, currency), currency })
              : t("The categories add up to {amount} {currency} more than the total.", { amount: money(-rest, currency), currency })}
          </p>
        )}
        {p.copies.length > 0 && (
          <p><label htmlFor="budget-copy">{t("Or start from another trip's budget")}</label>
            <select id="budget-copy" value="" onChange={(e) => copy(e.target.value)}>
              <option value="">{t("Choose a trip…")}</option>
              {p.copies.map((c) => <option key={c.title} value={c.title}>{c.title}</option>)}
            </select></p>
        )}
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={p.back}>{t("Cancel")}</a>
        </div>
      </Form>
      {p.has && (
        <p className="small">
          <PostButton className="link danger" to={typeof location === "undefined" ? "" : location.pathname + location.search} data={{ do: "remove" }}
            confirm={p.trip ? t("Remove this trip's budget?") : t("Remove the monthly budget? Earlier months keep theirs.")}>{t("Remove this budget")}</PostButton>
        </p>
      )}
      <p className="muted small">{t("Spending is your own share, and costs that are paid back stay out. A category of your own, such as coffee, counts inside the category it is filed under.")}</p>
    </div>
  );
}
