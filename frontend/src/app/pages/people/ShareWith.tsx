import { useState } from "react";
import { Form } from "@/lib/router";
import { t, T, tn } from "../../../i18n";

interface Item { kind: "stay" | "event"; id: number; title: string; url: string; dates: string; shown: "" | "private" | "people" | "friends" }
interface Props {
  name: string;
  items: Item[];
  level: string;
  levels: [string, string][];
  trips: { id: number; title: string; pot: boolean }[];
  copy: number;
  urls: { back: string; people: string };
}

const shown = (item: Item, follows: boolean) => !follows && (item.shown === "friends" || item.shown === "people") ? t("They'll see it once they follow you")
  : item.shown === "friends" ? t("Already shown to everyone you let follow you")
  : item.shown === "people" ? t("Already shown to the people on it")
  : t("Shown to a group of yours: change it on its own page");

/** After linking a contact to an account: which plans that person may see. Nothing is ticked beforehand. */
export default function ShareWith({ name, items, level, levels, trips, copy, urls }: Props) {
  const [trip, setTrip] = useState("");
  const open = items.filter((i) => !i.shown);
  const rest = items.filter((i) => i.shown);
  return (
    <>
      <h1><T text="Share plans with {name}" name={name} /></h1>
      <p className="muted narrow">{t("Your private plans stay private until you choose them here. You can skip this and come back from their page.")}</p>
      {!level && <p className="narrow"><T text="{name} doesn't follow you yet, so they see nothing until they ask and you let them. <a>People</a>" name={name} a={<a href={urls.people} />} /></p>}
      <Form className="card narrow form">
        <h2>{t("Your plans with them")}</h2>
        {items.length === 0 && <p className="muted small">{t("None of your coming stays or events has them on it. Add them as going with you, then come back here.")}</p>}
        {open.length > 0 && (
          <fieldset className="field checks plans-with">
            <legend className="small">{t("What you tick is shown only to the people on it, at the level each of them has.")}</legend>
            {open.map((i) => (
              <label key={`${i.kind}-${i.id}`} className="check">
                <input type="checkbox" name={i.kind} value={i.id} /> <span>{i.title}<span className="muted small">{i.dates}</span></span>
              </label>
            ))}
          </fieldset>
        )}
        {rest.length > 0 && (
          <ul className="plain plans-with">
            {rest.map((i) => <li key={`${i.kind}-${i.id}`}><a href={i.url}>{i.title}</a><span className="muted small">{i.dates} · {shown(i, Boolean(level))}</span></li>)}
          </ul>
        )}
        {level && (
          <>
          <h2>{t("How much they see")}</h2>
          <div className="field">
            <label htmlFor="share-level"><T text="What {name} sees of any plan you show them" name={name} /></label>
            <select id="share-level" name="level" defaultValue={level}>
              {levels.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
            <small className="muted">{t("What things cost is never shown.")}</small>
          </div>
          </>
        )}
        {trips.length > 0 && (
          <>
            <h2>{t("Invite them to a pot or group trip")}</h2>
            <div className="field">
              <label htmlFor="share-trip">{t("Pot or group trip")}</label>
              <select id="share-trip" name="trip" value={trip} onChange={(ev) => setTrip(ev.target.value)}>
                <option value="">{t("No invitation")}</option>
                {trips.map((x) => <option key={x.id} value={x.id}>{x.pot ? t("{title} (pot)", { title: x.title }) : x.title}</option>)}
              </select>
              <small className="muted">{t("This sends them an email in your name. They see it once they accept.")}</small>
            </div>
          </>
        )}
        {copy > 0 && (
          <>
            <h2>{t("Stays you noted for them")}</h2>
            <div className="field checks">
              <label className="check">
                <input type="checkbox" name="copy" /> <span>{tn("Offer them a copy of the {n} plan you noted", "Offer them a copy of the {n} plans you noted", copy)}</span>
              </label>
              <small className="muted">{tn("Dates, place and title, never your notes. They keep or discard it. This can't be taken back.", "Dates, places and titles, never your notes. They keep or discard each one. This can't be taken back.", copy)}</small>
            </div>
          </>
        )}
        <div className="form-actions">
          <button type="submit" className="button">{t("Share what I chose")}</button>
          <a href={urls.back}>{t("Skip for now")}</a>
        </div>
      </Form>
    </>
  );
}
