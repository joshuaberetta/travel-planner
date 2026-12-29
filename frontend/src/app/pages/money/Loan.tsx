/* Money lent to a business of your own or to a person: the loan, and what has come back. */
import { t } from "../../../i18n";
import { Back } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";

interface Props {
  back: string; is_new: boolean; to: string; amount: string; currency: string; date: string; today: string; note: string;
  written_off: boolean; left: string; owed: boolean; currencies: string[]; names: string[];
  repayments: { id: number; amount: string; date: string; note: string }[];
}

export default function Loan(p: Props) {
  const here = typeof location === "undefined" ? "" : location.pathname;
  return (
    <div className="narrow">
      <Back href={p.back}>{p.is_new ? t("Money") : p.to}</Back>
      <h1>{p.is_new ? t("Money lent") : t("Lent to {name}", { name: p.to })}</h1>
      <p className="lede">{t("Money you lent, to a business of your own or to a person. It is never counted as your spending, and what comes back is never income. Only you see it.")}</p>
      {!p.is_new && (
        <p>{p.written_off ? t("Marked as not coming back.") : p.owed ? <><strong>{p.left}</strong> {t("still owed to you")}</> : t("All of it is back.")}</p>
      )}
      <Form className="card form budget-form">
        <p><label htmlFor="loan-to">{t("Lent to")}</label>
          <input id="loan-to" name="to" defaultValue={p.to} maxLength={80} required autoComplete="off" list="loan-names" /></p>
        <datalist id="loan-names">{p.names.map((n) => <option key={n} value={n} />)}</datalist>
        <div className="budget-row">
          <p><label htmlFor="loan-amount">{t("Amount")}</label>
            <input id="loan-amount" name="amount" inputMode="decimal" autoComplete="off" required defaultValue={p.amount} /></p>
          <p><label htmlFor="loan-currency">{t("Currency")}</label>
            <select id="loan-currency" name="currency" defaultValue={p.currency}>
              {p.currencies.map((c) => <option key={c} value={c}>{c}</option>)}
            </select></p>
        </div>
        <p><label htmlFor="loan-date">{t("Day it was lent")}</label>
          <input id="loan-date" name="date" type="date" defaultValue={p.date} required /></p>
        <p><label htmlFor="loan-note">{t("Note")}</label>
          <input id="loan-note" name="note" defaultValue={p.note} maxLength={200} autoComplete="off" /></p>
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={p.back}>{t("Cancel")}</a>
        </div>
      </Form>
      {!p.is_new && (
        <section className="card form" aria-labelledby="loan-back">
          <h2 id="loan-back">{t("Paid back")}</h2>
          {p.repayments.length === 0
            ? <p className="muted small">{t("Nothing has come back yet.")}</p>
            : (
              <ul className="receipt-files">
                {p.repayments.map((r) => (
                  <li key={r.id}>
                    <span><b>{r.amount}</b> <span className="muted small">{r.date}{r.note && ` · ${r.note}`}</span></span>
                    <PostButton className="link" to={here} data={{ do: "undo", repayment: r.id }} danger confirm={t("Remove this repayment?")}>{t("Remove")}</PostButton>
                  </li>
                ))}
              </ul>
            )}
          {p.owed && (
            <Form className="budget-form" clear>
              <input type="hidden" name="do" value="repay" />
              <div className="budget-row">
                <p><label htmlFor="repay-amount">{t("Amount that came back ({currency})", { currency: p.currency })}</label>
                  <input id="repay-amount" name="amount" inputMode="decimal" autoComplete="off" required /></p>
                <p><label htmlFor="repay-date">{t("On")}</label>
                  <input id="repay-date" name="date" type="date" defaultValue={p.today} required /></p>
              </div>
              <div className="form-actions"><button type="submit" className="button secondary">{t("Add repayment")}</button></div>
            </Form>
          )}
          <p className="small">
            {p.written_off
              ? <PostButton className="link" to={here} data={{ do: "restore" }}>{t("It is owed to me after all")}</PostButton>
              : p.owed && <PostButton className="link" to={here} data={{ do: "write_off" }} confirm={t("Mark the rest as not coming back? It stops being owed to you, and still isn't counted as spending.")}>{t("The rest won't come back")}</PostButton>}
          </p>
        </section>
      )}
      {!p.is_new && (
        <p className="small">
          <PostButton className="link danger" to={here} data={{ do: "remove" }} confirm={t("Remove this loan and its repayments?")}>{t("Remove this loan")}</PostButton>
        </p>
      )}
    </div>
  );
}
