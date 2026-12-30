/* Set the freedom goal, or change it. */
import type { ReactNode } from "react";
import { Back } from "@/components/bits";
import { Form, PostButton } from "@/lib/router";
import { t, tn } from "../i18n";

type Key = "amount" | "monthly" | "target_date" | "low" | "high" | "share" | "living" | "income";
interface Props {
  title: string; back: string; currency: string; is_new: boolean; today: string; values: Record<Key, string>;
  wrong: Partial<Record<Key, string>>; budget: string; average: string; average_months: number;
}

export default function GoalForm(p: Props) {
  const box = (name: Key, unit: string, needed = true) => (
    <Box name={name} wrong={p.wrong[name]}>
      <input id={`fw-${name}`} name={name} inputMode={unit === "%" && name !== "share" ? "text" : "decimal"} required={needed} defaultValue={p.values[name]} autoComplete="off"
        aria-invalid={p.wrong[name] ? true : undefined} aria-describedby={`fw-${name}-help`} />
      <span>{unit}</span>
    </Box>
  );
  const month = t("{currency} a month", { currency: p.currency });
  return (
    <div className="narrow fw">
      <Back href={p.back}>{t("Net worth")}</Back>
      <h1>{p.title}</h1>
      <p className="lede">{t("All in today's money, so that a price rise isn't taken for growth.")}</p>
      <Form className="form fw-goal-form" key={JSON.stringify(p.values)}>
        <Field name="amount" label={t("The amount to have")}>{box("amount", p.currency)}</Field>
        <Field name="monthly" label={t("What you plan to put in")}>{box("monthly", month)}</Field>
        <Field name="target_date" label={t("By when (optional)")} help={t("Then you see what each month would need.")}>
          <Box name="target_date" wrong={p.wrong.target_date}><input id="fw-target_date" type="date" name="target_date" min={p.is_new ? p.today : undefined} defaultValue={p.values.target_date} aria-describedby="fw-target_date-help" /></Box>
        </Field>
        <h2>{t("Return a year, after inflation")}</h2>
        <p className="muted">{t("Two guesses of your own: a low one, which may be below 0, and a high one. You see the goal at both.")}</p>
        <div className="fw-two">
          <Field name="low" label={t("Low")}>{box("low", "%")}</Field>
          <Field name="high" label={t("High")}>{box("high", "%")}</Field>
        </div>
        <h2>{t("What it should pay (optional)")}</h2>
        <Field name="share" label={t("Share you would take out in a year")} help={t("Then you see what the goal pays a month.")}>{box("share", "%", false)}</Field>
        <Field name="living" label={t("What your life costs")} help={
          p.budget ? t("Empty: your monthly budget here, {amount}.", { amount: `${p.budget} ${p.currency}` })
            : p.average ? tn("Empty: your average spending here over {n} whole month, {amount}.", "Empty: your average spending here over {n} whole months, {amount}.", p.average_months, { amount: `${p.average} ${p.currency}` })
              : t("Vagemo has no monthly budget and fewer than three whole months of spending to take it from.")}>{box("living", month, false)}</Field>
        <Field name="income" label={t("What you earn, after tax")} help={t("Then you see what is left to put in.")}>{box("income", month, false)}</Field>
        <div className="form-actions">
          <button type="submit" className="button">{t("Save")}</button>
          <a href={p.back}>{t("Cancel")}</a>
        </div>
      </Form>
      {!p.is_new && <p><PostButton to="" data={{ do: "close" }} className="link danger" confirm={t("Close this goal? It stays in your list of closed goals, and you can set a new one.")}>{t("Close this goal")}</PostButton></p>}
    </div>
  );
}

function Field({ name, label, help, children }: { name: Key; label: string; help?: string; children: ReactNode }) {
  return <div className="fw-field"><label htmlFor={`fw-${name}`}>{label}</label>{children}{help && <small className="muted fw-help" id={`fw-${name}-help`}>{help}</small>}</div>;
}

function Box({ name, wrong, children }: { name: Key; wrong?: string; children: ReactNode }) {
  return <><span className={`fw-amount${wrong ? " wrong" : ""}`}>{children}</span>{wrong && <span className="error fw-wrong" id={`fw-${name}-wrong`} role="alert">{wrong}</span>}</>;
}
