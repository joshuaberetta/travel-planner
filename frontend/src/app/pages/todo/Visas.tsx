import { Sources, type Source } from "@/components/bits";
import { language, T, t, tn } from "../../../i18n";

interface Held { code: string; who: string; area: string; state: string; says: string; dates: string; facts: string[]; note: string; url: string }
interface Limit { where: string; dates: string; url: string; last: string; says: string; over: boolean; known: boolean; left: number | null }
interface Days { name: string; you: boolean; limits: Limit[]; free: boolean; no_passport: boolean; edit: string; unchecked: string[]; no_days: string[]; by_source?: { where: string; days: number }[] }
interface Going { who: string; where: string; dates: string; tentative: boolean; under_way: boolean; status: string; status_label: string; says: string; passport: string; lines: string[]; opens: string; by: string; late: boolean; no_date: boolean; next: string; sources: Source[]; checked: string; url: string }
interface Props { locked: boolean; visas: Held[]; trips: Going[]; days: Days[]; new: string }

function One({ v }: { v: Held }) {
  return (
    <li className="card vx">
      <div className="vx-top"><h2 dir="auto">{v.who ? `${v.who}: ${v.area}` : v.area}</h2><span className={`vx-state ${v.state}`}>{v.says}</span></div>
      <ul className="vx-doses">
        <li><span>{v.facts.join(" · ")}</span><a className="small" href={v.url} aria-label={t("Change the visa for {area}", { area: v.area })}>{t("Change")}</a></li>
        <li className="muted small">{v.dates}</li>
        {v.note && <li className="muted small vx-note" dir="auto">{v.note}</li>}
      </ul>
    </li>
  );
}

/** One coming visit: whether a visa is needed, for which passport, and by when to see to it. */
function Trip({ g }: { g: Going }) {
  return (
    <li className="card vx">
      <div className="vx-top">
        <h3><a href={g.url} dir="auto">{g.who ? `${g.who}: ${g.where}` : g.where}</a></h3>
        <span className={`vx-state visa-${g.status}`}>{g.status_label}</span>
      </div>
      <p className="muted small">{g.dates}{g.under_way && ` · ${t("under way")}`}{g.tentative && ` · ${t("tentative")}`}</p>
      <p><b dir="auto">{g.says}</b>{g.passport && <span className="muted"> · {g.passport}</span>}</p>
      {g.by && <p><span className={`vx-state ${g.late ? "due" : "soon"}`}>{g.late ? t("Apply now: the sensible day was {day}", { day: g.by }) : t("Apply by {day}", { day: g.by })}</span>{g.opens && <span className="muted small"> {t("not before {day}", { day: g.opens })}</span>}</p>}
      {g.no_date && <p className="small">{t("The source doesn't say how long it takes, so apply early.")}</p>}
      {g.lines.length > 0 && <ul className="vx-says">{g.lines.map((l) => <li key={l} dir="auto">{l}</li>)}</ul>}
      {g.next && <p className="small">{g.next}</p>}
      {g.checked && <p className="muted small">{t("Checked {day}", { day: g.checked })}{g.sources.length > 0 && " · "}<Sources list={g.sources} /></p>}
    </li>
  );
}

/** How far each visit may run, for one traveller. What isn't known is said, never passed as fine. */
function DaysLeft({ d }: { d: Days }) {
  return (
    <li className="card vx">
      <div className="vx-top"><h3 dir="auto">{d.name}</h3></div>
      <ul className="vx-says">
        {d.limits.map((x) => (
          <li key={x.url + x.where}>
            <a href={x.url}><b dir="auto">{x.where}</b></a> <span className="muted small">{x.dates}</span>{" "}
            {x.known && <span className={`vx-state ${x.over ? "due" : ""}`}>
              {!x.last ? t("No days left when it begins") : t("Last legal day {day}", { day: x.last })}
            </span>}
            <span className="muted small vx-note">
              {x.says}
              {x.left !== null && <> · {x.left < 0 ? tn("your plan runs {n} day past it", "your plan runs {n} days past it", -x.left) : tn("{n} day to spare after your plan", "{n} days to spare after your plan", x.left)}</>}
            </span>
          </li>
        ))}
        {d.free && <li>{t("The Schengen limit doesn't apply: a passport that may stay freely.")}</li>}
        {(d.by_source ?? []).map((s) => <li key={s.where} className="muted small">{t("{place}: up to {n} days a visit, by the official source.", { place: s.where, n: s.days })}</li>)}
        {d.no_days.length > 0 && <li className="muted small">{t("The source doesn't say for how long you may stay: {places}.", { places: d.no_days.join(", ") })}</li>}
        {d.unchecked.length > 0 && <li className="muted small">{t("Not checked, so this says nothing about: {places}.", { places: d.unchecked.join(", ") })}</li>}
        {d.no_passport && <li className="small">
          {d.limits.length > 0 || d.free
            ? (d.you ? <T text="Nothing else can be checked until <a>your nationality</a> is entered." a={<a href={d.edit} />} />
              : <T text="Nothing else can be checked until <a>their nationality</a> is entered." a={<a href={d.edit} />} />)
            : (d.you ? <T text="Nothing can be checked until <a>your nationality</a> is entered." a={<a href={d.edit} />} />
              : <T text="Nothing can be checked until <a>their nationality</a> is entered." a={<a href={d.edit} />} />)}
        </li>}
      </ul>
    </li>
  );
}

/** The visas a traveller keeps for themself and their contacts: nobody else ever sees this page. */
export default function Visas({ locked, visas, trips, days, new: add }: Props) {
  const now = visas.filter((v) => v.state !== "expired"), old = visas.filter((v) => v.state === "expired");
  return (
    <div className="narrow">
      <h1>{t("Visas")}</h1>
      <p className="lede">{t("The visas you hold, and how long you may stay.")}</p>
      <p className="muted small">{t("Private to you, whatever you share with others. The visas are encrypted before they are stored.")}</p>
      {locked ? <p className="error box" role="alert">{t("Your list can't be opened right now. Nothing is lost.")}</p> : (
        <>
          {now.length > 0 ? <ul className="vx-list">{now.map((v) => <One key={v.code} v={v} />)}</ul>
            : <p className="empty">{t("No valid visa here. Add one you hold, for you or someone you travel with.")}</p>}
          <p><a className="button" href={add}>{t("Add a visa")}</a></p>
          {old.length > 0 && <details className="past"><summary><T text="Expired ({count})" count={old.length} /></summary><ul className="vx-list">{old.map((v) => <One key={v.code} v={v} />)}</ul></details>}
          {trips.length > 0 && <><h2>{t("Trips now and coming")}</h2><ul className="vx-list">{trips.map((g) => <Trip key={g.url + g.who} g={g} />)}</ul><p className="muted small">{t("Rules change. Confirm with the official source before you apply or book.")}{!language().startsWith("en") && <>{" "}{t("Notes taken from the sources are in English, as they are shared.")}</>}</p></>}
          {days.length > 0 && <><h2>{t("Days left")}</h2><ul className="vx-list">{days.map((d) => <DaysLeft key={d.edit} d={d} />)}</ul></>}
        </>
      )}
      <p className="muted small">{t("Counted from the stays here only. Not legal advice: confirm with the official source. A last legal day you enter on a stay always wins.")}</p>
    </div>
  );
}
