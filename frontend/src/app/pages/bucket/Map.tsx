/* Adventures on a map: every adventure with a place, yours and
   friends', with its country filled in. The ones without a place are listed
   below, so nothing goes missing. */
import { useMemo, useState } from "react";
import { Avatar, type Card, type Filter, joining, length, TagFilter, When } from "@/components/BucketBits";
import { Icon } from "@/components/Icon";
import { type Pin, WorldMap } from "@/components/WorldMap";
import { Dot, Empty, PageHead } from "@/components/bits";
import { useShared } from "@/lib/router";
import { list, T, t, tn } from "../../../i18n";
import "../../../styles/bucket.css";

export const wide = true;

interface Props { placed: Card[]; unplaced: Card[]; filter: Filter; urls: { new: string; list: string } }

function Picked({ card }: { card: Card }) {
  const yes = joining(card);
  return (
    <>
      {!card.own && <p className="bl-by"><Avatar who={card.owner} /><span className="small">{t("One of {name}'s adventures", { name: card.owner.name })}</span></p>}
      <h2><a href={card.url}>{card.title}</a></h2>
      <p className="bl-meta">
        <span><Icon name="pin" />{card.place!.country_name && card.place!.country_name !== card.place!.name ? t("{city}, {country}", { city: card.place!.name, country: card.place!.country_name }) : card.place!.name}</span>
        {length(card) && <span>{length(card)}</span>}
      </p>
      <When card={card} />
      {yes.length > 0 && <p className="small">{tn("{names} would join", "{names} would join", yes.length, { names: list(yes.map((p) => p.name)) })}</p>}
      {card.fits[0] && <p className="small"><T text="Room for it: <b>{dates}</b>" b={<b />} dates={card.fits[0].label} /></p>}
      <p><a className="button secondary small" href={card.url}>{t("Open")}</a></p>
    </>
  );
}

export default function BucketMap({ placed, unplaced, filter, urls }: Props) {
  const me = useShared().user!;
  const [picked, setPicked] = useState<string | null>(null);
  const pins: Pin[] = useMemo(() => placed.flatMap((c) => c.places.map((p, i) => ({
    key: i ? `${c.code}:${i}` : c.code, lng: p.lng, lat: p.lat, label: c.title,
    title: c.own ? t("{title}: {place}", { title: c.title, place: p.name }) : t("{name}: {title}", { name: c.owner.name, title: c.title }),
    className: c.own ? "who me" : "who", ring: c.own ? me.colour : c.owner.colour,
  }))), [placed, me.colour]);
  const card = placed.find((c) => c.code === picked);
  const friends = [...new Map(placed.filter((c) => !c.own).map((c) => [c.owner.username, c.owner])).values()];

  return (
    <div className="bucket been">
      <PageHead title={t("Adventures map")}>
        <a className="button" href={urls.new}><Icon name="plus" /> {t("Add an adventure")}</a>
      </PageHead>
      <TagFilter filter={filter}>
        {filter.active && <a className="link small" href={urls.list}>{t("See these as a list")}</a>}
      </TagFilter>
      {filter.active && <p className="muted small">{t("Only your own adventures carry tags, so friends' are left out while one is picked.")}</p>}
      {filter.active && placed.length + unplaced.length === 0
        ? <Empty><T text="Nothing still to do has all the tags you picked. <a>Show them all</a>" a={<a href={filter.clear} />} /></Empty>
        : placed.length > 0 ? (
        <div className="social-top">
          <WorldMap className="social-map bl-bigmap" group pins={pins} countries={placed.flatMap((c) => c.places.flatMap((p) => (p.country ? [p.country] : [])))}
            selected={picked} onSelect={(key) => setPicked(key ? key.split(":")[0] : null)} label={t("World map of your adventures")} />
          <div className="card social-side bl-card">
            {card ? <Picked card={card} /> : (
              <>
                <h2>{tn("{n} adventure on the map", "{n} adventures on the map", placed.length)}</h2>
                <p className="muted small">{t("Tap a pin to see the adventure. Countries with one are filled in.")}</p>
                <ul className="bl-legend">
                  <li><Dot colour={me.colour} />{t("Your adventures")}</li>
                  {friends.slice(0, 8).map((f) => <li key={f.username}><Dot colour={f.colour} />{f.name}</li>)}
                  {friends.length > 8 && <li className="muted">{tn("and {n} more", "and {n} more", friends.length - 8)}</li>}
                </ul>
              </>
            )}
          </div>
        </div>
      ) : <Empty><T text="No adventure has a place yet. Give one a country or a city and it shows up here; the ones without stay on <a>the list</a>." a={<a href={urls.list} />} /></Empty>}

      {unplaced.length > 0 && (
        <section>
          <h2>{t("Not on the map")}</h2>
          <p className="muted small">{t("Ideas with a region alone, or that could happen anywhere. Add a country or a place to one and it goes on the map.")}</p>
          <ul className="bl-done">
            {unplaced.map((c) => <li key={c.code}><Icon name="compass" /><a href={c.url}>{c.title}</a>{c.region && <span className="muted small"> · {c.region}</span>}{!c.own && <span className="muted small"> · {c.owner.name}</span>}</li>)}
          </ul>
        </section>
      )}
    </div>
  );
}
