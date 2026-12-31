import { T, t, tn } from "../../../i18n";

interface Held { code: string; who: string; area: string; state: string; says: string; dates: string; facts: string[]; note: string; url: string }
interface Limit { where: string; dates: string; url: string; last: string; says: string; over: boolean; left: number | null }
interface Days { name: string; you: boolean; limits: Limit[]; free: boolean; no_passport: boolean; edit: string; unchecked: string[] }
interface Props { locked: boolean; visas: Held[]; days: Days[]; new: string }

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

/** How far each visit may run, for one traveller. What isn't known is said, never passed as fine. */
function DaysLeft({ d }: { d: Days }) {
  return (
    <li className="card vx">
      <div className="vx-top"><h3 dir="auto">{d.name}</h3></div>
      <ul className="vx-says">
        {d.limits.map((x) => (
          <li key={x.url + x.where}>
            <a href={x.url}><b dir="auto">{x.where}</b></a> <span className="muted small">{x.dates}</span>{" "}
            <span className={`vx-state ${x.over ? "due" : ""}`}>
              {!x.last ? t("No days left when it begins") : t("Last legal day {day}", { day: x.last })}
            </span>
            <span className="muted small vx-note">
              {x.says}
              {x.left !== null && <> · {x.left < 0 ? tn("your plan runs {n} day past it", "your plan runs {n} days past it", -x.left) : tn("{n} day to spare after your plan", "{n} days to spare after your plan", x.left)}</>}
            </span>
          </li>
        ))}
        {d.free && <li>{t("The Schengen limit doesn't apply: a passport that may stay freely.")}</li>}
        {d.unchecked.length > 0 && <li className="muted small">{t("Not checked, so this says nothing about: {places}.", { places: d.unchecked.join(", ") })}</li>}
        {d.no_passport && <li className="small">
          {d.you ? <T text="Nothing can be checked until <a>your nationality</a> is entered." a={<a href={d.edit} />} />
            : <T text="Nothing can be checked until <a>their nationality</a> is entered." a={<a href={d.edit} />} />}
        </li>}
      </ul>
    </li>
  );
}

/** The visas a traveller keeps for themself and their contacts: nobody else ever sees this page. */
export default function Visas({ locked, visas, days, new: add }: Props) {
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
          {days.length > 0 && <><h2>{t("Days left")}</h2><ul className="vx-list">{days.map((d) => <DaysLeft key={d.edit} d={d} />)}</ul></>}
        </>
      )}
      <p className="muted small">{t("Counted from the stays here only. Not legal advice: confirm with the official source. A last legal day you enter on a stay always wins.")}</p>
    </div>
  );
}
