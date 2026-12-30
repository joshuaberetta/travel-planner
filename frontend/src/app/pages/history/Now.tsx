/* Where friends are right now: the city each one chooses to show, and what
   you show of your own. Off until switched on; only ever a city. */
import { useMemo, useState } from "react";
import { type Pin, WorldMap } from "@/components/WorldMap";
import { FormErrors, PlacePicker, type DjangoForm } from "@/components/Form";
import { Icon } from "@/components/Icon";
import { useSome } from "@/components/some";
import { apart } from "@/components/plansview";
import { Dot, Linked, PageHead } from "@/components/bits";
import { copyLink } from "@/components/LinkShare";
import { ShareCard } from "@/components/ShareCard";
import { INK } from "@/lib/sharecard";
import { Form, PostButton, notify, visit } from "@/lib/router";
import { locale, T, t, tn } from "../../../i18n";
import "../../../styles/history.css";
import "../../../styles/social.css";

export const wide = true;

interface Spot { city: string; country: string; country_name: string; lat: number; lng: number; source: "stay" | "home" | "set"; since: string | null; until: string | null; note: string }
interface Friend extends Spot { name: string; username: string; colour: string; reach_out: string; email: string }
interface Notes {
  people: { id: number; name: string; email: string; status: "asked" | "yes" | "stopped" }[];
  most: number; auto: boolean; before: boolean; city: string;
  recent: { text: string; at: string; to: number; kind: string }[];
}
interface Props {
  me: { name: string; colour: string; mode: "off" | "plans" | "manual"; note: string; spot: Spot | null };
  audience: number; friends: Friend[]; notes: Notes; days: { default: number; max: number }; city_form: DjangoForm; has_home: boolean; link: string; tell_me: { country: boolean; near: boolean };
  urls: { people: string; profile: string; link: string };
}

const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(locale(), { day: "numeric", month: "short" });
const how = (s: Spot) => s.source === "home" ? t("at home")
  : s.source === "stay" ? (s.until ? t("until {date}", { date: day(s.until) }) : t("travelling"))
  : s.since ? t("said {date}", { date: day(s.since) }) : "";
const moment = (iso: string) => new Date(iso).toLocaleString(locale(), { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
const where = (s: Spot) => (s.country_name ? t("{city}, {country}", { city: s.city, country: s.country_name }) : s.city);

/** Under the picture of where you are: your follow link, to add to the story as its link. */
function FollowLine({ link, to }: { link: string; to: string }) {
  if (!link) {
    return (
      <div className="share-link">
        <p className="small muted">{t("Add a link so people who see it can ask to follow you. You approve each one.")}</p>
        <PostButton to={to} data={{ do: "on", next: location.pathname }} className="button secondary small">{t("Make my follow link")}</PostButton>
      </div>
    );
  }
  return (
    <div className="share-link">
      <p className="small"><strong>{t("Your follow link")}</strong> <span className="muted">{t("Add it to the story as its link, or paste it under the picture in a chat.")}</span></p>
      <div className="link-share-go">
        <input readOnly value={link} dir="ltr" aria-label={t("Your follow link")} onFocus={(e) => e.currentTarget.select()} />
        <button type="button" className="button secondary small" onClick={() => copyLink(link)}>{t("Copy link")}</button>
      </div>
    </div>
  );
}

export default function Now({ me, audience, friends, notes, days, city_form, has_home, link, tell_me, urls }: Props) {
  const spot = me.spot;
  const card = () => ({
    kicker: t("Right now"), title: spot ? t("I'm in {city}", { city: spot.city }) : "",
    numbers: (spot?.country_name ? [[spot.country_name, t("is where I am now")]] : []) as [string, string][], fills: spot?.country ? { [spot.country]: INK.accent } : {},
    pins: spot ? [{ lng: spot.lng, lat: spot.lat }] : [], items: [t("Follow my travels on Vagemo")],
    more: (n: number) => tn("and {n} more", "and {n} more", n),
  });
  // Whoever is in the same country first, then the nearest; without a city of your own, by name.
  const near = useMemo(() => [...friends].sort((a, b) => (spot
    ? Number(b.country === spot.country) - Number(a.country === spot.country) || apart(spot, a) - apart(spot, b) : 0) || a.name.localeCompare(b.name)), [friends, spot]);
  const some = useSome(near, (f) => `${f.name} ${f.city} ${f.country_name}`, 8, 9);
  const [picked, setPicked] = useState<string | null>(null);
  const [setting, setSetting] = useState(me.mode === "manual" || !!city_form.errors?.length);
  const [length, setLength] = useState(days.default);
  const [note, setNote] = useState(me.note);
  const [finding, setFinding] = useState(false);

  const pins: Pin[] = useMemo(() => {
    const out: Pin[] = friends.map((f) => ({
      key: f.username, lng: f.lng, lat: f.lat, label: `${f.name} · ${f.city}`, title: t("{name} is in {city}", { name: f.name, city: f.city }), className: "who", ring: f.colour,
    }));
    if (me.spot) out.push({ key: "", lng: me.spot.lng, lat: me.spot.lat, label: t("You · {city}", { city: me.spot.city }), title: t("You: {city}", { city: me.spot.city }), className: "who me", ring: me.colour });
    return out;
  }, [friends, me]);

  const locate = () => {
    if (!navigator.geolocation) { notify(t("This browser can't tell where it is. Search for your city instead.")); return; }
    setFinding(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setFinding(false);
        // Rounded here, to about ten kilometres, before it leaves the device.
        void visit("", { method: "post", keepScroll: true, data: { do: "locate", lat: pos.coords.latitude.toFixed(1), lng: pos.coords.longitude.toFixed(1), days: length, note } });
      },
      () => { setFinding(false); notify(t("Couldn't get a position. Search for your city instead.")); },
      { enableHighAccuracy: false, maximumAge: 600000, timeout: 15000 },
    );
  };

  return (
    <div className="been">
      <PageHead title={t("Where friends are now")}>
        <span className="muted small">{me.mode === "off" ? t("Nobody sees where you are") : tn("Your city is shown to {n} person", "Your city is shown to {n} people", audience)}</span>
      </PageHead>

      {pins.length > 0 && (
        <WorldMap className="social-map" group pins={pins} countries={[...friends.map((f) => f.country), ...(me.spot ? [me.spot.country] : [])]}
          selected={picked} onSelect={setPicked} label={t("World map of where your friends are now")} />
      )}

      <section>
        <h2>{t("Friends")}</h2>
        {friends.length > 0 ? (
          <>{some.search}
          <ul className="social-rows">
            {some.rows.map((f) => (
              <li key={f.username} className="card social-row">
                <span className="avatar" style={{ background: f.colour }}>{f.name[0]}</span>
                <span className="social-row-main">
                  <b>{f.name}</b>
                  <span>{where(f)} <span className="muted small">· {how(f)}</span></span>
                  {f.note && <span className="muted small">“{f.note}”</span>}
                </span>
                <span className="muted small">
                  {f.reach_out && <Linked text={f.reach_out} />}
                  {f.reach_out && f.email && " · "}
                  {f.email && <a href={`mailto:${f.email}`} data-native>{t("Email")}</a>}
                </span>
              </li>
            ))}
          </ul>
          {some.more}</>
        ) : (
          <p className="muted">
            <T text="Nobody you follow is showing where they are. It's each person's own choice, off to begin with: you'll see them here when they switch it on and let you see their locations. Find people on <a>People</a>."
              a={<a href={urls.people} />} />
          </p>
        )}
      </section>

      <section>
        <h2>{t("Tell me by email")}</h2>
        <div className="card note-switches">
          <Switch on={tell_me.country} name="friend_country" label={t("When someone I follow reaches another country")} />
          <Switch on={tell_me.near} name="friend_near" label={t("When someone I follow is in the same country as me, or not far")} />
          <p className="muted small">{t("Only for people who show you the city they're in. People who follow you get the same about you, when you show yours.")}</p>
        </div>
      </section>

      <section>
        <h2>{t("What you show")}</h2>
        <div className="card">
          <p className="muted small">
            {t("Your choice, and off until you say so. Only ever a city, never an address, and only to people you let follow you at Location level or above.")}{" "}
            {audience === 0 ? t("Nobody is at that level yet.") : tn("That is {n} person now.", "That is {n} people now.", audience)}{" "}
            {t("Seeing theirs doesn't depend on showing yours.")}
          </p>
          {me.spot
            ? <p className="now-showing"><Dot colour={me.colour} />{where(me.spot)} <span className="muted small">· {how(me.spot)}</span></p>
            : me.mode !== "off" && (
              <p className="muted">
                {me.mode === "manual" ? t("The city you set has run out: nothing is shown.")
                  : has_home ? t("Nothing to show today.")
                  : <T text="No stay today and no home base on your <a>profile</a>: nothing is shown." a={<a href={urls.profile} data-native />} />}
              </p>
            )}
          {me.spot && (
            <div className="now-share">
                <ShareCard filename="where-i-am" label={t("Share where I am")} build={card}
                  note={t("This picture goes wherever you post it, to whoever can see that. It shows the city, nothing closer.")}>
                  <FollowLine link={link} to={urls.link} />
                </ShareCard>
            </div>
          )}
          <div className="now-modes">
            <PostButton to="" data={{ do: "off" }} className={me.mode === "off" ? "button" : "button secondary"} aria-pressed={me.mode === "off"}>{t("Don't show")}</PostButton>
            <PostButton to="" data={{ do: "plans" }} className={me.mode === "plans" ? "button" : "button secondary"} aria-pressed={me.mode === "plans"}>{t("Follow my plans")}</PostButton>
            <button type="button" className={me.mode === "manual" ? "button" : "button secondary"} aria-expanded={setting} onClick={() => setSetting(!setting)}>{t("Set a city")}</button>
          </div>
          <p className="muted small">
            <T text="<b>Follow my plans</b> shows the confirmed stay you're in today, to each follower only if they're allowed to see where that stay is, and your home base between stays." b={<b />} />{" "}
            <T text="<b>Set a city</b> shows one city for a number of days, then stops by itself." b={<b />} />
          </p>
          {setting && (
            <Form className="form now-set" keepScroll>
              <input type="hidden" name="do" value="city" />
              <FormErrors form={city_form} />
              <PlacePicker form={city_form} label={t("City")} />
              <div className="now-inline">
                <label>{t("Show it for")}
                  <select name="days" value={length} onChange={(e) => setLength(Number(e.target.value))}>
                    {[1, 3, 7, 14, 30].filter((d) => d <= days.max).map((d) => <option key={d} value={d}>{tn("{n} day", "{n} days", d)}</option>)}
                  </select>
                </label>
                <label>{t("A line beside it (optional)")}<input name="note" maxLength={120} value={note} onChange={(e) => setNote(e.target.value)} placeholder={t("Here till Friday, coffee?")} /></label>
              </div>
              <div className="form-actions">
                <button type="submit" className="button">{t("Show this city")}</button>
                <button type="button" className="button secondary" onClick={locate} disabled={finding}><Icon name="pin" /> {finding ? t("Finding…") : t("Use my approximate location")}</button>
              </div>
              <p className="muted small">{t("“Use my approximate location” rounds your position to about ten kilometres on this device, sends that, and keeps only the name of the nearest city.")}</p>
            </Form>
          )}
        </div>
      </section>

      <TravelDays notes={notes} />
    </div>
  );
}

/** Notes to people the traveller chose, on the days they travel. Those people
    need no account: they are asked once by email and can stop it themselves. */
function TravelDays({ notes }: { notes: Notes }) {
  const listening = notes.people.filter((p) => p.status === "yes").length;
  const status = { asked: t("Asked, no answer yet"), yes: t("Gets your notes"), stopped: t("Said no") };
  return (
    <section id="travel-days">
      <h2>{t("On travel days")}</h2>
      <div className="card">
        <p className="muted small">
          {t("A short email to the people you choose: when a flight, train or bus you've booked is due to leave, and when you say you've arrived. They don't need an account. Each is asked once and gets nothing more until they say yes.")}
        </p>
        {notes.people.length > 0 && (
          <ul className="social-rows note-people">
            {notes.people.map((p) => (
              <li key={p.id} className="social-row">
                <span className="social-row-main"><b>{p.name}</b><span className="muted small">{p.email}</span></span>
                <span className={p.status === "yes" ? "small note-yes" : "muted small"}>{status[p.status]}</span>
                <PostButton to="" data={{ do: "note_remove", person: p.id }} className="button secondary small" keepScroll>{t("Remove")}</PostButton>
              </li>
            ))}
          </ul>
        )}
        {notes.people.length < notes.most && (
          <Form className="form now-set note-add" keepScroll>
            <input type="hidden" name="do" value="note_add" />
            <div className="now-inline">
              <label>{t("Name")}<input name="name" maxLength={80} required autoComplete="off" /></label>
              <label>{t("Their email")}<input name="email" type="email" required autoComplete="off" /></label>
              <button type="submit" className="button secondary">{t("Ask them")}</button>
            </div>
          </Form>
        )}

        <h3>{t("I've arrived")}</h3>
        {listening > 0 ? (
          <Form className="form now-set" keepScroll>
            <input type="hidden" name="do" value="note_arrived" />
            <div className="now-inline">
              <label>{t("Where (optional)")}<input name="city" maxLength={120} defaultValue={notes.city} /></label>
              <button type="submit" className="button">{tn("Tell {n} person", "Tell {n} people", listening)}</button>
            </div>
          </Form>
        ) : <p className="muted small">{t("Nobody has said yes yet, so there is nobody to tell.")}</p>}

        <div className="note-switches">
          <Switch on={notes.auto} name="note_auto" label={t("Send a note by itself when a booked journey is due to leave")} />
          <Switch on={notes.before} name="note_before" label={t("Email me the day before a trip: what's booked, what's still to do and notes on the place")} />
        </div>
        <p className="muted small">
          {t("A note gives the journey's places and booked times, never the booking reference, seat or price. Vagemo doesn't follow the journey itself, and the note says so.")}
        </p>

        {notes.recent.length > 0 && (
          <>
            <h3>{t("Sent lately")}</h3>
            <ul className="note-sent">
              {notes.recent.map((n) => (
                <li key={n.at}><span>{n.text}</span> <span className="muted small">· {moment(n.at)} · {tn("to {n} person", "to {n} people", n.to)}</span></li>
              ))}
            </ul>
          </>
        )}
      </div>
    </section>
  );
}

function Switch({ on, name, label }: { on: boolean; name: string; label: string }) {
  return (
    <label className="note-switch">
      <input type="checkbox" checked={on} onChange={() => void visit("", { method: "post", keepScroll: true, data: { do: name, on: on ? "0" : "1" } })} />
      <span>{label}</span>
    </label>
  );
}
