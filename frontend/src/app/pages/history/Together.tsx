/* Travelled together: the places you've been with other people, on the map,
   and who with. Worked out from group trips and the companions on stays. */
import { useMemo, useRef, useState } from "react";
import { type MapHandle, type Pin, WorldMap } from "@/components/WorldMap";
import { Icon } from "@/components/Icon";
import { Dot, PageHead, plural } from "@/components/bits";
import "../../../styles/history.css";
import "../../../styles/social.css";

export const wide = true;

interface Person { key: string; name: string; colour: string; username: string | null; places: number; countries: number; codes: string[] }
interface Place { name: string; country: string; lat: number; lng: number; people: string[]; times: { year: number; label: string }[] }
interface Props { places: Place[]; people: Person[]; countries: string[]; names: Record<string, string>; urls: { stays: string; trips: string } }

const keyOf = (p: Place) => `${p.name}|${p.country}`;

export default function Together({ places, people, names, urls }: Props) {
  const [who, setWho] = useState<string | null>(null);
  const [picked, setPicked] = useState<string | null>(null);
  const map = useRef<MapHandle>(null);
  const byKey = useMemo(() => Object.fromEntries(people.map((p) => [p.key, p])), [people]);
  const shown = useMemo(() => (who ? places.filter((p) => p.people.includes(who)) : places), [places, who]);
  const pins: Pin[] = useMemo(() => shown.map((p) => ({
    key: keyOf(p), lng: p.lng, lat: p.lat, label: p.name, count: p.people.length, className: "who",
    ring: p.people.length === 1 ? byKey[p.people[0]]?.colour : null,
    title: `${p.name}: with ${p.people.map((k) => byKey[k]?.name).join(", ")}`,
  })), [shown, byKey]);
  const place = shown.find((p) => keyOf(p) === picked) ?? null;
  const pick = (p: Place) => { setPicked(keyOf(p)); map.current?.flyTo(p.lng, p.lat); };
  const choose = (key: string | null) => { setWho(key); setPicked(null); };

  if (!places.length) {
    return (
      <div className="been">
        <PageHead title="Travelled together" />
        <p className="card been-start">
          <Icon name="people" />
          <span>
            Nothing here yet. Places appear once a trip with other people has started: a <a href={urls.trips}>group trip</a> you're on,
            or one of <a href={urls.stays}>your stays</a> where you said who you were with. To fill in the past, add a past stay and tick who came along.
          </span>
        </p>
      </div>
    );
  }

  return (
    <div className="been">
      <PageHead title="Travelled together">
        <span className="muted small">Only you see this</span>
      </PageHead>
      <ul className="social-people">
        <li><button type="button" className="been-chip" aria-pressed={who === null} onClick={() => choose(null)}>Everyone</button></li>
        {people.map((p) => (
          <li key={p.key}>
            <button type="button" className="been-chip" aria-pressed={who === p.key} onClick={() => choose(who === p.key ? null : p.key)}>
              <Dot colour={p.colour} />{p.name}<span className="muted small">{p.places}</span>
            </button>
          </li>
        ))}
      </ul>

      <div className="social-top">
        <WorldMap ref={map} key={who ?? "all"} className="social-map" pins={pins} countries={shown.map((p) => p.country)} selected={picked}
          onSelect={setPicked} label="World map of the places you've been with other people" />
        <div className="card social-side">
          {place ? (
            <>
              <h2>{place.name}</h2>
              <p className="muted small">{names[place.country] ?? place.country}</p>
              <p>With {place.people.map((k, i) => <span key={k}>{i > 0 && ", "}<Dot colour={byKey[k].colour} />{byKey[k].name}</span>)}</p>
              <ul>{place.times.map((t) => <li key={`${t.year}${t.label}`}><b>{t.year}</b> · {t.label}</li>)}</ul>
            </>
          ) : who ? (
            <>
              <h2>You and {byKey[who].name}</h2>
              <p className="muted">{plural(byKey[who].places, "place")} in {plural(byKey[who].countries, "country", "countries")} together.</p>
              <p className="muted small">{byKey[who].codes.map((c) => names[c] ?? c).join(", ")}</p>
            </>
          ) : (
            <>
              <h2>{plural(places.length, "place")} with {plural(people.length, "person", "people")}</h2>
              <p className="muted">Tap a pin to see who you were with, or a name to see only the places you shared with them.</p>
            </>
          )}
        </div>
      </div>

      <section>
        <h2>{who ? `Places with ${byKey[who].name}` : "Every place"}</h2>
        <ul className="been-chips">
          {shown.map((p) => (
            <li key={keyOf(p)}>
              <button type="button" className="been-chip" aria-pressed={picked === keyOf(p)} onClick={() => pick(p)}>
                {p.name}<span className="muted small">{names[p.country] ?? p.country} · {p.times[0].year}</span>
              </button>
            </li>
          ))}
        </ul>
        <p className="muted small">From group trips you've been on and stays where you said who you were with, once they've started.</p>
      </section>
    </div>
  );
}
