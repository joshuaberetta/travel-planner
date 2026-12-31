import { t } from "../../../i18n";

interface Dose { code: string; date: string; number: string; until: string; certificate: boolean; note: string; url: string }
export interface Vaccine { name: string; state: string; says: string; certificate: boolean; doses: Dose[]; next: string }
interface Props { locked: boolean; vaccines: Vaccine[]; new: string }

function One({ v }: { v: Vaccine }) {
  const [last, ...earlier] = v.doses;
  const line = (d: Dose) => (
    <li key={d.code}>
      <span>{[d.date, d.number, d.until && t("until {day}", { day: d.until }), d.certificate && t("certificate")].filter(Boolean).join(" · ")}</span>
      <a className="small" href={d.url} aria-label={t("Change the dose of {day}", { day: d.date })}>{t("Change")}</a>
      {d.note && <span className="muted small vx-note" dir="auto">{d.note}</span>}
    </li>
  );
  return (
    <li className="card vx" data-state={v.state}>
      <div className="vx-top"><h2 dir="auto">{v.name}</h2><span className={`vx-state ${v.state}`}>{v.says}</span></div>
      <ul className="vx-doses">{line(last)}</ul>
      {earlier.length > 0 && <details><summary>{t("Earlier doses")}</summary><ul className="vx-doses">{earlier.map(line)}</ul></details>}
      <p><a className="small" href={v.next}>{t("Add the next dose")}</a></p>
    </li>
  );
}

/** The traveller's own vaccinations: nobody else ever sees this page. */
export default function Vaccinations({ locked, vaccines, new: add }: Props) {
  return (
    <div className="narrow">
      <h1>{t("Vaccinations")}</h1>
      <p className="lede">{t("What you have had, and when the next one is due.")}</p>
      <p className="muted small">{t("Private to you, whatever you share with others, and encrypted before it is stored.")}</p>
      {locked ? <p className="error box" role="alert">{t("Your list can't be opened right now. Nothing is lost.")}</p> : (
        <>
          {vaccines.length > 0 ? <ul className="vx-list">{vaccines.map((v) => <One key={v.doses[0].code} v={v} />)}</ul>
            : <p className="empty">{t("Nothing here yet. Add what is on your vaccination card, one dose at a time.")}</p>}
          <p><a className="button" href={add}>{t("Add a dose")}</a></p>
        </>
      )}
      <p className="muted small">{t("Not medical advice. A travel clinic can tell you what to take, and when.")}</p>
    </div>
  );
}
