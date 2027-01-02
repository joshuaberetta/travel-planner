/* When a stay or an event is: two days, or with "Month only" one month. The
   form is always sent two days; a month is its first and its last. */
import { useMemo, useState } from "react";
import { Field, type DjangoForm } from "./Form";
import { locale, t } from "../../i18n";

const two = (n: number) => String(n).padStart(2, "0");
const first = (month: string) => `${month}-01`;
const last = (month: string) => `${month}-${two(new Date(Date.UTC(Number(month.slice(0, 4)), Number(month.slice(5)), 0)).getUTCDate())}`;

/** One month, picked by name and year: not every browser has a month field of its own. */
function Month({ label, value, onPick, errors = [] }: { label: string; value: string; onPick: (month: string) => void; errors?: string[] }) {
  const now = new Date().getFullYear();
  const [year, setYear] = useState(value ? Number(value.slice(0, 4)) : now);
  const month = value.slice(5);
  const from = Math.min(now - 10, year), to = Math.max(now + 5, year);
  return (
    <fieldset className={`field month-pick${errors.length ? " has-error" : ""}`}>
      <legend>{label} *</legend>
      <div>
        <select aria-label={t("Month")} value={month} required onChange={(ev) => onPick(ev.target.value ? `${year}-${ev.target.value}` : "")}>
          <option value="">{t("Pick a month")}</option>
          {Array.from({ length: 12 }, (_, i) => (
            <option key={i} value={two(i + 1)}>{new Date(Date.UTC(2026, i, 15)).toLocaleDateString(locale(), { month: "long", timeZone: "UTC" })}</option>
          ))}
        </select>
        <select aria-label={t("Year")} value={year} onChange={(ev) => { setYear(Number(ev.target.value)); if (month) onPick(`${ev.target.value}-${month}`); }}>
          {Array.from({ length: to - from + 1 }, (_, i) => <option key={i} value={from + i}>{from + i}</option>)}
        </select>
      </div>
      {errors.map((e) => <small key={e} className="error">{e}</small>)}
    </fieldset>
  );
}

export function When({ form }: { form: DjangoForm }) {
  const { start_date, end_date, date_precision } = form.fields;
  const [precision, setPrecision] = useState(String(date_precision?.value ?? ""));
  // What was saved or typed stays as it is until a month is picked.
  const [start, setStart] = useState(String(start_date.value ?? ""));
  const [end, setEnd] = useState(String(end_date.value ?? ""));
  const from = start.slice(0, 7), to = end.slice(0, 7);
  // Only what was kept as several months shows a second one.
  const [several] = useState(precision === "month" && from !== to);

  // Made anew only when the two days come back, so that they keep what is typed in them.
  const days = useMemo(() => [{ ...start_date, value: start }, { ...end_date, value: end }],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [start_date, end_date, precision]);

  const change = (ev: React.FormEvent) => {
    const el = ev.target as HTMLInputElement | HTMLSelectElement;
    if (el.name === start_date.html_name) setStart(el.value);
    if (el.name === end_date.html_name) setEnd(el.value);
    if (el.name !== date_precision?.html_name) return;
    // Days typed before "Month only" was chosen: their month.
    if (el.value === "month" && start) { setStart(first(from)); setEnd(last(from)); }
    setPrecision(el.value);
  };

  return (
    <div className="form-grid" onChange={change}>
      {/* Its hint is about guessing dates: a month asks for none. */}
      <Field field={date_precision}>{precision === "month" ? "" : undefined}</Field>
      {precision === "month" ? (
        <>
          <input type="hidden" name={start_date.html_name} value={start} />
          <input type="hidden" name={end_date.html_name} value={end} />
          <Month label={several ? t("From") : t("Month")} value={from} errors={[...start_date.errors, ...(several ? [] : end_date.errors)]}
            onPick={(m) => { setStart(m && first(m)); if (!several || !m || to < m) setEnd(m && last(m)); }} />
          {several && <Month label={t("To")} value={to} errors={end_date.errors} onPick={(m) => setEnd(m && last(m))} />}
        </>
      ) : (
        <>
          <Field field={days[0]} />
          <Field field={days[1]} />
        </>
      )}
    </div>
  );
}
