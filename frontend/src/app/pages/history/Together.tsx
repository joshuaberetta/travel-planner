/* Travelled together: the places you've been with other people, on the map,
   and who with. Worked out from group trips and the companions on stays. */
import { useMemo, useRef, useState } from "react";
import { type MapHandle, type Pin, WorldMap } from "@/components/WorldMap";
import { Icon } from "@/components/Icon";
import { Dot, PageHead } from "@/components/bits";
import { ShareCard } from "@/components/ShareCard";
import { INK } from "@/lib/sharecard";
import { list, T, t, tn } from "../../../i18n";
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
    title: t("{place}: with {people}", { place: p.name, people: list(p.people.map((k) => byKey[k]?.name ?? "")) }),
  })), [shown, byKey]);
  const place = shown.find((p) => keyOf(p) === picked) ?? null;
  const pick = (p: Place) => { setPicked(keyOf(p)); map.current?.flyTo(p.lng, p.lat); };
  const choose = (key: string | null) => { setWho(key); setPicked(null); };

  // The picture to post: the places with whoever is picked, in all the years or one of them.
  const years = useMemo(() => [...new Set(shown.flatMap((p) => p.times.map((when) => when.year)))].sort((a, b) => b - a), [shown]);
  const card = (choice: string | null) => {
    const year = choice && choice !== "all" ? Number(choice) : null;
    const there = year ? shown.filter((p) => p.times.some((when) => when.year === year)) : shown;
    const lands = [...new Set(there.map((p) => p.country))];
    const span = years.length > 1 ? `${years[years.length - 1]}–${years[0]}` : String(years[0] ?? "");
    return {
      kicker: who ? t("With {name}", { name: byKey[who].name }) : t("Travelled together"),
      title: year ? t("Where we went in {year}", { year }) : t("Everywhere we've been together"),
      numbers: [
        [String(there.length), tn("place", "places", there.length)],
        [String(lands.length), tn("country", "countries", lands.length)],
        year ? [String(year), t("the year")] : [span, t("the years")],
      ] as [string, string][],
      fills: Object.fromEntries(lands.map((c) => [c, INK.been])),
      pins: there.map((p) => ({ lng: p.lng, lat: p.lat })),
      items: there.map((p) => p.name),
      more: (n: number) => t("and {n} more", { n }),
    };
  };

  if (!places.length) {
    return (
      <div className="been">
        <PageHead title={t("Travelled together")} />
        <p className="card been-start">
          <Icon name="people" />
          <span>
            <T text="Nothing here yet. Places appear once a trip with other people has started: a <a>group trip</a> you're on, or one of <b>your stays</b> where you said who you were with. To fill in the past, add a past stay and tick who came along."
              a={<a href={urls.trips} />} b={<a href={urls.stays} />} />
          </span>
        </p>
      </div>
    );
  }

  return (
    <div className="been">
      <PageHead title={t("Travelled together")}>
        <span className="muted small">{t("Only you see this")}</span>
        <ShareCard key={who ?? "all"} filename="travelled-together" build={card} choices={[{ key: "all", label: t("All the years") }, ...years.map((y) => ({ key: String(y), label: String(y) }))]} />
      </PageHead>
      <ul className="social-people">
        <li><button type="button" className="been-chip" aria-pressed={who === null} onClick={() => choose(null)}>{t("Everyone")}</button></li>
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
          onSelect={setPicked} label={t("World map of the places you've been with other people")} />
        <div className="card social-side">
          {place ? (
            <>
              <h2>{place.name}</h2>
              <p className="muted small">{names[place.country] ?? place.country}</p>
              <p><T text="With {people}" people={<>{place.people.map((k) => <span key={k} className="social-who"><Dot colour={byKey[k].colour} />{byKey[k].name}</span>)}</>} /></p>
              <ul>{place.times.map((when) => <li key={`${when.year}${when.label}`}><b>{when.year}</b> · {when.label}</li>)}</ul>
            </>
          ) : who ? (
            <>
              <h2><T text="You and {name}" name={byKey[who].name} /></h2>
              <p className="muted">{t("{places} in {countries} together.", { places: tn("{n} place", "{n} places", byKey[who].places), countries: tn("{n} country", "{n} countries", byKey[who].countries) })}</p>
              <p className="muted small">{list(byKey[who].codes.map((c) => names[c] ?? c))}</p>
            </>
          ) : (
            <>
              <h2>{t("{places} with {people}", { places: tn("{n} place", "{n} places", places.length), people: tn("{n} person", "{n} people", people.length) })}</h2>
              <p className="muted">{t("Tap a pin to see who you were with, or a name to see only the places you shared with them.")}</p>
            </>
          )}
        </div>
      </div>

      <section>
        <h2>{who ? <T text="Places with {name}" name={byKey[who].name} /> : t("Every place")}</h2>
        <ul className="been-chips">
          {shown.map((p) => (
            <li key={keyOf(p)}>
              <button type="button" className="been-chip" aria-pressed={picked === keyOf(p)} onClick={() => pick(p)}>
                {p.name}<span className="muted small">{names[p.country] ?? p.country} · {p.times[0].year}</span>
              </button>
            </li>
          ))}
        </ul>
        <p className="muted small">{t("From group trips you've been on and stays where you said who you were with, once they've started.")}</p>
      </section>
    </div>
  );
}
