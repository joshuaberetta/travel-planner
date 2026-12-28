/* A budget of the user's own by name ("Business", "Wedding"): add or change one. */
import { useState } from "react";
import { t, tn } from "../../../i18n";
import { Form, PostButton } from "@/lib/router";
import { Back } from "@/components/bits";

interface Props {
  back: string; is_new: boolean; name: string; period: "month" | "total"; amount: string; currency: string; closed: boolean; counts_back: boolean;
  expenses: number; currencies: string[]; closed_ones: { name: string; url: string }[];
}

export default function Bucket(p: Props) {
  const [period, setPeriod] = useState(p.period);
  return (
    <div className="narrow">
      <Back href={p.back}>{p.is_new ? t("Money") : p.name}</Back>
      <h1>{p.is_new ? t("Another budget") : t("Budget: {name}", { name: p.name })}</h1>
      <p className="lede">{t("For money you keep apart, such as a business or a wedding. What you put in one counts there, and not in your personal spending. Only you see it.")}</p>
      <Form className="card form budget-form">
        <p><label htmlFor="bucket-name">{t("Name")}</label>
          <input id="bucket-name" name="name" defaultValue={p.name} maxLength={40} required autoComplete="off" placeholder={t("Business")} /></p>
        <fieldset className="choice">
          <legend>{t("What the amount is for")}</legend>
          <label><input type="radio" name="period" value="month" checked={period === "month"} onChange={() => setPeriod("month")} /> {t("Every month")}</label>
          <label><input type="radio" name="period" value="total" checked={period === "total"} onChange={() => setPeriod("total")} /> {t("One total")}</label>
        </fieldset>
        <div className="budget-row">
          <p><label htmlFor="bucket-amount">{period === "month" ? t("Amount a month") : t("Amount in all")}</label>
            <input id="bucket-amount" name="amount" inputMode="decimal" autoComplete="off" defaultValue={p.amount} aria-describedby="bucket-amount-hint" /></p>
          <p><label htmlFor="bucket-currency">{t("Currency")}</label>
            <select id="bucket-currency" name="currency" defaultValue={p.currency}>
              {p.currencies.map((c) => <option key={c} value={c}>{c}</option>)}
            </select></p>
        </div>
        <p className="muted small" id="bucket-amount-hint">{t("Leave the amount empty to only keep these costs apart.")}</p>
        <p><label className="check"><input type="checkbox" name="counts_back" defaultChecked={p.counts_back} /> {t("Also count costs that are paid back to me: they are this budget's own costs")}</label></p>
        {!p.is_new && (
          <p><label className="check"><input type="checkbox" name="closed" defaultChecked={p.closed} /> {t("Closed: keep it and its costs, but stop offering it")}</label></p>
        )}
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={p.back}>{t("Cancel")}</a>
        </div>
      </Form>
      {!p.is_new && (
        <p className="small">
          <PostButton className="link danger" to={typeof location === "undefined" ? "" : location.pathname + location.search} data={{ do: "remove" }}
            confirm={p.expenses > 0
              ? tn("Remove this budget? Its {n} expense stays and counts in your personal budget again.", "Remove this budget? Its {n} expenses stay and count in your personal budget again.", p.expenses)
              : t("Remove this budget?")}>{t("Remove this budget")}</PostButton>
        </p>
      )}
      {p.closed_ones.length > 0 && (
        <p className="muted small">{t("Closed budgets:")} {p.closed_ones.map((c, i) => <span key={c.url}>{i > 0 && ", "}<a href={c.url}>{c.name}</a></span>)}</p>
      )}
    </div>
  );
}
