import { Sources, type Source } from "@/components/bits";
import { language, T, t } from "../../../i18n";

interface Dose { code: string; date: string; number: string; until: string; next?: boolean; certificate: boolean; note: string; url: string }
export interface Vaccine { name: string; state: string; says: string; certificate: boolean; doses: Dose[]; next: string }
interface Need { name: string; required: boolean; applies: string; why: string; state: string; says: string }
export interface Going { country: string; dates: string; url: string; checked: string; tried: string; failed: string; note: string; incomplete: boolean; under_way: boolean; needs: Need[]; sources: Source[] }
interface Props { locked: boolean; vaccines: Vaccine[]; trips: Going[]; new: string; research: string; official: string }

/** What a coming trip asks for, the required apart from the recommended, and what the record says to it. */
function Trip({ trip }: { trip: Going }) {
  const group = (heading: string, list: Need[]) => list.length > 0 && (
    <>
      <h3>{heading}</h3>
      <ul className="vx-says">
        {list.map((n) => (
          <li key={n.name + n.why}>
            <b dir="auto">{n.name}</b> {n.says && <span className={`vx-state ${n.state}`}>{n.says}</span>}
            {n.why && <span className="muted small vx-note" dir="auto">{n.why}</span>}
          </li>
        ))}
      </ul>
    </>
  );
  return (
    <li className="card vx">
      <div className="vx-top"><h2><a href={trip.url}>{trip.country}</a></h2><span className="muted small">{trip.dates}{trip.under_way && ` · ${t("under way")}`}</span></div>
      {trip.needs.length === 0 && <p>{t("The official source asks for nothing.")}</p>}
      {group(t("Required to enter"), trip.needs.filter((n) => n.required && n.applies === "yes"))}
      {group(t("Required for some"), trip.needs.filter((n) => n.required && n.applies === "depends"))}
      {group(t("Recommended, not required"), trip.needs.filter((n) => !n.required && n.applies !== "no"))}
      {group(t("Not needed on your route"), trip.needs.filter((n) => n.applies === "no"))}
      {trip.incomplete && <p className="small"><span className="vx-state soon">{t("This list may not be complete")}</span>{" "}<span className="muted">{t("The source may recommend more. Read it before you rely on this.")}</span></p>}
      {trip.note && <p className="small" dir="auto">{trip.note}</p>}
      <p className="muted small">{t("A travel clinic may advise others for your trip.")}</p>
      <p className="muted small">{t("Checked {day}", { day: trip.checked })}{trip.sources.length > 0 && " · "}<Sources list={trip.sources} /></p>
    </li>
  );
}

function One({ v }: { v: Vaccine }) {
  const [last, ...earlier] = v.doses;
  const line = (d: Dose) => (
    <li key={d.code}>
      <span>{[d.date, d.number, d.until && (d.next ? t("next dose {day}", { day: d.until }) : t("until {day}", { day: d.until })), d.certificate && t("certificate")].filter(Boolean).join(" · ")}</span>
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
export default function Vaccinations({ locked, vaccines, trips, new: add, research, official }: Props) {
  const looked = trips.filter((g) => g.checked);
  const names = (list: Going[]) => [...new Set(list.map((g) => g.country))];
  const waiting = names(trips.filter((g) => !g.checked && !g.tried && !g.failed));
  const failed = names(trips.filter((g) => !g.checked && g.failed));
  // Looked for, and no official source was found: said with its day, so nobody pays to look again at once.
  const tried = trips.filter((g) => !g.checked && g.tried && !g.failed);
  const days = [...new Set(tried.map((g) => g.tried))];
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
          {trips.length > 0 && <h2>{t("For your trips now and coming")}</h2>}
          {looked.length > 0 && <ul className="vx-list">{looked.map((g) => <Trip key={g.url} trip={g} />)}</ul>}
          {days.map((day) => (
            <p key={day} className="muted small">
              <span className="vx-state">{t("Not checked")}</span>{" "}
              <T text="Looked up on {day}, no official source found: {countries}. Check the government's own site. The WHO has <a>what each country requires</a>, in a list from 2022."
                day={day} countries={names(tried.filter((g) => g.tried === day)).join(", ")} a={<a href={official} rel="noopener noreferrer" target="_blank" />} />
            </p>
          ))}
          {failed.length > 0 && (
            <p className="muted small">
              <span className="vx-state">{t("Not checked")}</span>{" "}
              {t("The last look-up didn't finish: {countries}. The next research run tries again.", { countries: failed.join(", ") })}
            </p>
          )}
          {waiting.length > 0 && (
            <p className="muted small">
              {research
                ? <T text="Not looked up yet, so this says nothing about what they ask for: {countries}. <a>Research</a> does that." countries={waiting.join(", ")} a={<a href={research} />} />
                : <T text="Not looked up yet, so this says nothing about what they ask for: {countries}. The WHO has <a>what each country requires</a>, in a list from 2022." countries={waiting.join(", ")} a={<a href={official} rel="noopener noreferrer" target="_blank" />} />}
            </p>
          )}
        </>
      )}
      <p className="muted small">{t("Not medical advice. A travel clinic can tell you what to take, and when.")}{trips.length > 0 && !language().startsWith("en") && <>{" "}{t("Notes taken from the sources are in English, as they are shared.")}</>}</p>
    </div>
  );
}
