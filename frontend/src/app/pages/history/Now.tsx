/* Where friends are right now: the city each one chooses to show, and what
   you show of your own. Off until switched on; only ever a city. */
import { useMemo, useState } from "react";
import { type Pin, WorldMap } from "@/components/WorldMap";
import { FormErrors, PlacePicker, type DjangoForm } from "@/components/Form";
import { Icon } from "@/components/Icon";
import { Dot, Linked, PageHead, plural } from "@/components/bits";
import { Form, PostButton, notify, visit } from "@/lib/router";
import "../../../styles/history.css";
import "../../../styles/social.css";

export const wide = true;

interface Spot { city: string; country: string; country_name: string; lat: number; lng: number; source: "stay" | "home" | "set"; since: string | null; until: string | null; note: string }
interface Friend extends Spot { name: string; username: string; colour: string; reach_out: string; email: string }
interface Props {
  me: { name: string; colour: string; mode: "off" | "plans" | "manual"; note: string; spot: Spot | null };
  audience: number; friends: Friend[]; days: { default: number; max: number }; city_form: DjangoForm; has_home: boolean;
  urls: { people: string; profile: string };
}

const day = (iso: string) => new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { day: "numeric", month: "short" });
const how = (s: Spot) => s.source === "home" ? "at home"
  : s.source === "stay" ? (s.until ? `until ${day(s.until)}` : "travelling")
  : s.since ? `said ${day(s.since)}` : "";

export default function Now({ me, audience, friends, days, city_form, has_home, urls }: Props) {
  const [picked, setPicked] = useState<string | null>(null);
  const [setting, setSetting] = useState(me.mode === "manual" || !!city_form.errors?.length);
  const [length, setLength] = useState(days.default);
  const [note, setNote] = useState(me.note);
  const [finding, setFinding] = useState(false);

  const pins: Pin[] = useMemo(() => {
    const out: Pin[] = friends.map((f) => ({
      key: f.username, lng: f.lng, lat: f.lat, label: `${f.name} · ${f.city}`, title: `${f.name} is in ${f.city}`, className: "who", ring: f.colour,
    }));
    if (me.spot) out.push({ key: "", lng: me.spot.lng, lat: me.spot.lat, label: `You · ${me.spot.city}`, title: `You: ${me.spot.city}`, className: "who me", ring: me.colour });
    return out;
  }, [friends, me]);

  const locate = () => {
    if (!navigator.geolocation) { notify("This browser can't tell where it is. Search for your city instead."); return; }
    setFinding(true);
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        setFinding(false);
        // Rounded here, to about ten kilometres, before it leaves the device.
        void visit("", { method: "post", keepScroll: true, data: { do: "locate", lat: pos.coords.latitude.toFixed(1), lng: pos.coords.longitude.toFixed(1), days: length, note } });
      },
      () => { setFinding(false); notify("Couldn't get a position. Search for your city instead."); },
      { enableHighAccuracy: false, maximumAge: 600000, timeout: 15000 },
    );
  };

  return (
    <div className="been">
      <PageHead title="Where friends are now">
        <span className="muted small">{me.mode === "off" ? "Nobody sees where you are" : `Your city is shown to ${plural(audience, "person", "people")}`}</span>
      </PageHead>

      {pins.length > 0 && (
        <WorldMap className="social-map" pins={pins} countries={[...friends.map((f) => f.country), ...(me.spot ? [me.spot.country] : [])]}
          selected={picked} onSelect={setPicked} label="World map of where your friends are now" />
      )}

      <section>
        <h2>Friends</h2>
        {friends.length > 0 ? (
          <ul className="social-rows">
            {friends.map((f) => (
              <li key={f.username} className="card social-row">
                <span className="avatar" style={{ background: f.colour }}>{f.name[0]}</span>
                <span className="social-row-main">
                  <b>{f.name}</b>
                  <span>{f.city}{f.country_name && `, ${f.country_name}`} <span className="muted small">· {how(f)}</span></span>
                  {f.note && <span className="muted small">“{f.note}”</span>}
                </span>
                <span className="muted small">
                  {f.reach_out && <Linked text={f.reach_out} />}
                  {f.reach_out && f.email && " · "}
                  {f.email && <a href={`mailto:${f.email}`} data-native>Email</a>}
                </span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="muted">
            Nobody you follow is showing where they are. It's each person's own choice, off to begin with: you'll see them here
            when they switch it on and let you see their locations. Find people on <a href={urls.people}>People</a>.
          </p>
        )}
      </section>

      <section>
        <h2>What you show</h2>
        <div className="card">
          <p className="muted small">
            Your choice, and off until you say so. Only ever a city, never an address, and only to people you let follow you at Location level or
            above{audience === 0 ? " (nobody yet)" : `: ${plural(audience, "person", "people")} now`}. Seeing theirs doesn't depend on showing yours.
          </p>
          {me.spot
            ? <p className="now-showing"><Dot colour={me.colour} />{me.spot.city}{me.spot.country_name && `, ${me.spot.country_name}`} <span className="muted small">· {how(me.spot)}</span></p>
            : me.mode !== "off" && <p className="muted">{me.mode === "manual" ? "The city you set has run out: nothing is shown." : has_home ? "Nothing to show today." : <>No stay today and no home base on your <a href={urls.profile} data-native>profile</a>: nothing is shown.</>}</p>}
          <div className="now-modes">
            <PostButton to="" data={{ do: "off" }} className={me.mode === "off" ? "button" : "button secondary"} aria-pressed={me.mode === "off"}>Don't show</PostButton>
            <PostButton to="" data={{ do: "plans" }} className={me.mode === "plans" ? "button" : "button secondary"} aria-pressed={me.mode === "plans"}>Follow my plans</PostButton>
            <button type="button" className={me.mode === "manual" ? "button" : "button secondary"} aria-expanded={setting} onClick={() => setSetting(!setting)}>Set a city</button>
          </div>
          <p className="muted small">
            <b>Follow my plans</b> shows the confirmed stay you're in today, to each follower only if they're allowed to see where that stay is,
            and your home base between stays. <b>Set a city</b> shows one city for a number of days, then stops by itself.
          </p>
          {setting && (
            <Form className="form now-set" keepScroll>
              <input type="hidden" name="do" value="city" />
              <FormErrors form={city_form} />
              <PlacePicker form={city_form} label="City" />
              <div className="now-inline">
                <label>Show it for
                  <select name="days" value={length} onChange={(e) => setLength(Number(e.target.value))}>
                    {[1, 3, 7, 14, 30].filter((d) => d <= days.max).map((d) => <option key={d} value={d}>{plural(d, "day")}</option>)}
                  </select>
                </label>
                <label>A line beside it (optional)<input name="note" maxLength={120} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Here till Friday, coffee?" /></label>
              </div>
              <div className="form-actions">
                <button type="submit" className="button">Show this city</button>
                <button type="button" className="button secondary" onClick={locate} disabled={finding}><Icon name="pin" /> {finding ? "Finding…" : "Use my approximate location"}</button>
              </div>
              <p className="muted small">“Use my approximate location” rounds your position to about ten kilometres on this device, sends that, and keeps only the name of the nearest city.</p>
            </Form>
          )}
        </div>
      </section>
    </div>
  );
}
