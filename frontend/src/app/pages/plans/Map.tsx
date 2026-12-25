/* The map: a pin per place (fill = category, ring = person) and an arc per
   person joining their stays in date order. Beside it, the same stays as an
   itinerary; on a phone that is a strip to swipe through, and the map follows.

   Two more things live here. "Play" runs the dates forward: each person is a
   marker that rests where they are staying and travels along the arcs in
   between. And an undecided stretch can be looked at one option at a time
   (?decide=<code>&option=<id>): that option's route is drawn dotted, joined to
   the fixed stays either side of it. */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { countStays, FilterBar, filterFeed, useFilters } from "@/components/filters";
import { Icon } from "@/components/Icon";
import { DecideSwitch } from "@/components/DecideSwitch";
import type { PlansFeed } from "@/components/DecideTypes";
import { itinerary } from "@/components/LinesLayout";
import { type Arc, type MapHandle, type Mover, type Pin, WorldMap } from "@/components/WorldMap";
import { visit } from "@/lib/router";
import { DAY, utc } from "@/lib/time";
import { arcPoint } from "@/lib/world";
import type { FeedStay } from "@/types";
import { categoryWord, list as names, monthName, statusWord, t, T, tn } from "../../../i18n";

export const wide = true;

type Placed = FeedStay & { place: NonNullable<FeedStay["place"]> };
// The town, as the list and timeline say it, rather than the venue's own name.
const named = (s: Placed) => s.place.city || s.place.name;
const placeKey = (s: Placed) => `${s.place.lat},${s.place.lng}`;
const only = <T,>(list: T[]) => (new Set(list).size === 1 ? list[0] : null);
const phone = () => matchMedia("(max-width: 760px)").matches;
const calm = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
const sayDay = (ms: number) => { const d = new Date(ms); return `${d.getUTCDate()} ${monthName(d.getUTCMonth())} ${d.getUTCFullYear()}`; };
const TRAVEL = 3 * DAY;   // how long a marker takes over a journey, when there is that long between stays

/** Where someone you know is based, from your private notes. */
interface Base { id: number; name: string; where: string; lat: number; lng: number; colour: string; url: string }

export default function MapPage({ feed, bases = [] }: { feed: PlansFeed; bases?: Base[] }) {
  const [withBases, setWithBases] = useState(true);
  const [filters, setFilters] = useFilters();
  const shown = useMemo(() => filterFeed(feed, filters), [feed, filters]);
  const people = useMemo(() => new Map(feed.people.map((p) => [p.id, p])), [feed.people]);
  const stays = useMemo(
    () => shown.stays.filter((s): s is Placed => !!s.place).sort((a, b) => a.start.localeCompare(b.start) || a.id - b.id),
    [shown.stays]);

  const [selected, setSelected] = useState<number | null>(null);
  const [playing, setPlaying] = useState(false);
  /** The day being shown while the dates are played or dragged; null when not. */
  const [day, setDay] = useState<number | null>(null);

  // An undecided stretch, one option at a time.
  const asked = useMemo(() => new URLSearchParams(location.search), []);
  const deciding = useMemo(() => (feed.decisions ?? []).find((d) => d.code === asked.get("decide") && d.status === "open") ?? null, [feed.decisions, asked]);
  const choices = useMemo(() => deciding?.options.filter((o) => o.status === "open" && o.stops.length) ?? [], [deciding]);
  const [optionId, setOptionId] = useState(() => Number(asked.get("option")));
  const option = choices.find((o) => o.id === optionId) ?? choices[0] ?? null;
  const [listOpen, setListOpen] = useState(true);
  const map = useRef<MapHandle>(null);
  const list = useRef<HTMLOListElement>(null);
  const panel = useRef<HTMLElement>(null);
  const [inset, setInset] = useState<{ left: number; top?: number; bottom: number } | null>(null);
  const current = stays.find((s) => s.id === selected) ?? null;

  const span = useMemo(() => (stays.length
    ? { from: Math.min(...stays.map((s) => utc(s.start))), to: Math.max(...stays.map((s) => utc(s.end))) } : null), [stays]);
  const lines = useMemo(() => shown.people.map((p) => ({ person: p, runs: itinerary(stays.filter((s) => s.person === p.id)) as { stay: Placed; from: number; to: number }[] }))
    .filter((l) => l.runs.length), [shown.people, stays]);
  // Where everyone is on the day shown.
  const { movers, nowStays } = useMemo(() => {
    const movers: Mover[] = [];
    const nowStays = new Set<number>();
    if (day === null) return { movers, nowStays };
    for (const { person, runs } of lines) {
      const at = (s: Placed): [number, number] => [s.place.lng, s.place.lat];
      const mark = (x: number, y: number, moving: boolean) => movers.push({ key: String(person.id), x, y, colour: person.colour, label: person.name.slice(0, 1), moving });
      for (let i = 0; i < runs.length; i++) {
        const r = runs[i], next = runs[i + 1];
        // A journey takes up to three days: the gap before the next stay if there is one, else a day borrowed from each side.
        const gap = next ? next.from - r.to : 0;
        const leave = next ? (gap >= DAY ? Math.max(r.to, next.from - TRAVEL) : r.to - DAY) : Infinity;
        const arrive = next ? (gap >= DAY ? next.from : next.from + DAY) : Infinity;
        if (day >= r.from && day < leave) { nowStays.add(r.stay.id); mark(...arcPoint(at(r.stay), at(r.stay), 0), false); break; }
        if (next && day >= leave && day < arrive) {
          const same = placeKey(r.stay) === placeKey(next.stay);
          mark(...arcPoint(at(r.stay), at(next.stay), same ? 0 : (day - leave) / (arrive - leave)), !same);
          break;
        }
        if (!next && day >= r.from && day <= r.to + DAY) { nowStays.add(r.stay.id); mark(...arcPoint(at(r.stay), at(r.stay), 0), false); }
      }
    }
    return { movers, nowStays };
  }, [day, lines]);

  const { pins, arcs } = useMemo(() => {
    const places = new Map<string, Placed[]>();
    for (const s of stays) places.set(placeKey(s), [...(places.get(placeKey(s)) ?? []), s]);
    const pins: Pin[] = [...places.entries()].map(([key, all]) => {
      // A joint stay is one stay with two people, not two: count it once.
      const here = all.some((s) => !s.joint_of) ? all.filter((s) => !s.joint_of) : all;
      const category = only(here.map((s) => s.category));
      const status = (["confirmed", "tentative", "idea"] as const).find((x) => here.some((s) => s.status === x)) ?? "confirmed";
      const who = only(here.map((s) => s.person));
      return {
        key, lng: here[0].place.lng, lat: here[0].place.lat, label: named(here[0]), count: here.length,
        title: `${named(here[0])}: ${tn("{n} stay", "{n} stays", here.length)}`,
        className: `status-${status} ${category ? `cat-${category}` : "cat-mixed"}${here.some((s) => nowStays.has(s.id)) ? " now" : ""}`,
        ring: who === null ? null : people.get(who)?.colour,
        halo: here.some((s) => s.overlap),
      };
    });
    const last = new Map<number, Placed>();
    const arcs: Arc[] = [];
    for (const s of stays) {
      const from = last.get(s.person);
      last.set(s.person, s);
      if (!from || placeKey(from) === placeKey(s)) continue;
      arcs.push({
        key: `${from.id}-${s.id}`, from: [from.place.lng, from.place.lat], to: [s.place.lng, s.place.lat],
        colour: people.get(s.person)?.colour ?? "#b9b09b", tentative: s.status !== "confirmed",
        active: selected !== null && (from.id === selected || s.id === selected),
      });
    }
    // The option in focus: its stops as hollow pins, its route dotted from the stay before to the stay after.
    if (deciding && option) {
      const colour = people.get(deciding.person)?.colour ?? "#b9b09b";
      const fixed = (id: number | null) => feed.stays.find((s): s is Placed => s.id === id && !!s.place)?.place;
      const points = [fixed(deciding.before), ...option.stops.map((s) => s.place), fixed(deciding.after)].filter((p): p is NonNullable<typeof p> => !!p);
      option.stops.forEach((s, i) => {
        const key = `${s.place.lat},${s.place.lng}`;
        if (pins.some((p) => p.key === key)) return;
        pins.push({ key, lng: s.place.lng, lat: s.place.lat, label: s.place.city || s.place.name, title: `${option.title}, stop ${i + 1}: ${s.place.name}, ${s.dates}`, className: "status-tentative cat-option", ring: colour });
      });
      for (let i = 0; i + 1 < points.length; i++) {
        const a = points[i], b = points[i + 1];
        if (a.lat === b.lat && a.lng === b.lng) continue;
        arcs.push({ key: `option-${option.id}-${i}`, from: [a.lng, a.lat], to: [b.lng, b.lat], colour, tentative: true, active: true });
      }
    }
    if (withBases && !(deciding && option)) {
      const spots = new Map<string, Base[]>();
      for (const b of bases) spots.set(`${b.lat.toFixed(1)},${b.lng.toFixed(1)}`, [...(spots.get(`${b.lat.toFixed(1)},${b.lng.toFixed(1)}`) ?? []), b]);
      for (const here of spots.values()) {
        // In a town with a stay of its own the stay's pin and number come first:
        // the base sits just beside it instead of on top.
        const taken = pins.some((p) => Math.abs(p.lat - here[0].lat) < 0.15 && Math.abs(p.lng - here[0].lng) < 0.15);
        pins.push({
          key: `base:${here[0].id}`, lng: here[0].lng + (taken ? 0.6 : 0), lat: here[0].lat + (taken ? 0.45 : 0), aside: true,
          label: here.length > 1 ? `${here[0].name} +${here.length - 1}` : here[0].name,
          title: t("{names}: based in {where}", { names: here.map((b) => b.name).join(", "), where: here[0].where }),
          className: "base", ring: here.length === 1 ? here[0].colour : null,
        });
      }
    }
    return { pins, arcs };
  }, [stays, people, selected, nowStays, deciding, option, feed.stays, bases, withBases]);

  // Bring the option in focus into view, with the stays either side of it.
  useEffect(() => {
    if (!deciding || !option) return;
    const keys = [...option.stops.map((s) => `${s.place.lat},${s.place.lng}`),
      ...(phone() ? [] : [deciding.before, deciding.after].map((id) => stays.find((s) => s.id === id)).filter((s): s is Placed => !!s).map(placeKey))];
    const timer = setTimeout(() => map.current?.fit(true, keys), 120);
    const url = new URL(location.href);
    url.searchParams.set("option", String(option.id));
    history.replaceState(history.state, "", url);
    return () => clearTimeout(timer);
  }, [deciding, option]);  // eslint-disable-line react-hooks/exhaustive-deps -- only when the option changes

  const select = useCallback((id: number | null, from: "map" | "list" | "strip" | "play" = "list") => {
    setSelected(id);
    if (from !== "play") setPlaying(false);
    const stay = stays.find((s) => s.id === id);
    if (!stay) return;
    if (from !== "map") map.current?.flyTo(stay.place.lng, stay.place.lat, 3.2);
    if (from !== "strip") {
      const card = list.current?.querySelector<HTMLElement>(`[data-stay="${id}"]`);
      card?.scrollIntoView({ block: "nearest", inline: "center", behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
    }
  }, [stays]);

  // A pin stands for a place: pick its next stay, or its last one if all are past.
  const selectPin = (key: string | null) => {
    if (key === null) { select(null, "map"); return; }
    if (key.startsWith("base:")) {
      const b = bases.find((x) => `base:${x.id}` === key);
      if (!b) return;
      // One pin can stand for several people: then the list of everyone by place, not the first one's page.
      const here = bases.filter((x) => x.lat.toFixed(1) === b.lat.toFixed(1) && x.lng.toFixed(1) === b.lng.toFixed(1));
      visit(here.length > 1 ? "/people/#by-place" : b.url);
      return;
    }
    const here = stays.filter((s) => placeKey(s) === key);
    if (current && placeKey(current) === key && here.length > 1) {
      select(here[(here.indexOf(current) + 1) % here.length].id, "map");  // tap again for the next stay here
    } else {
      select((here.find((s) => s.end >= feed.today) ?? here[here.length - 1]).id, "map");
    }
  };

  // What was picked may be filtered away.
  useEffect(() => { if (selected !== null && !current) setSelected(null); }, [selected, current]);

  // Play: run the dates forward, a year in about twenty seconds. With reduced motion, a week at a time.
  useEffect(() => {
    if (!playing || !span) return;
    const stop = () => setPlaying(false);
    const step = (by: number) => setDay((d) => {
      const next = (d ?? span.from) + by;
      if (next >= span.to) { stop(); return span.to; }
      return next;
    });
    if (calm()) {
      const item = setInterval(() => step(7 * DAY), 900);
      return () => clearInterval(item);
    }
    let frame = 0, last = performance.now();
    const tick = (now: number) => {
      step(Math.min(now - last, 100) * ((365 * DAY) / 20_000));
      last = now;
      frame = requestAnimationFrame(tick);
    };
    frame = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(frame);
  }, [playing, span]);
  const play = () => {
    if (!span) return;
    setSelected(null);
    if (day === null || day >= span.to) { setDay(span.from); map.current?.fit(true); }
    setPlaying(true);
  };
  // The list keeps step: the stay someone has just arrived at comes into view.
  const lead = stays.find((s) => nowStays.has(s.id))?.id;
  useEffect(() => {
    if (lead === undefined) return;
    list.current?.querySelector<HTMLElement>(`[data-stay="${lead}"]`)?.scrollIntoView({ block: "nearest", inline: "center", behavior: calm() ? "auto" : "smooth" });
  }, [lead]);

  // On a phone the strip is swiped: the card that comes to rest in the middle is the one picked.
  useEffect(() => {
    const el = list.current;
    if (!el) return;
    let item = 0;
    const settle = () => {
      if (!phone()) return;
      const mid = el.scrollLeft + el.clientWidth / 2;
      let best: HTMLElement | null = null, gap = Infinity;
      for (const card of el.querySelectorAll<HTMLElement>("[data-stay]")) {
        const d = Math.abs(card.offsetLeft + card.offsetWidth / 2 - mid);
        if (d < gap) { gap = d; best = card; }
      }
      const id = Number(best?.dataset.stay);
      if (best && id !== selectedNow.current) select(id, "strip");
    };
    const onScroll = () => { clearTimeout(item); item = window.setTimeout(settle, 140); };
    el.addEventListener("scroll", onScroll, { passive: true });
    return () => { clearTimeout(item); el.removeEventListener("scroll", onScroll); };
  }, [select]);
  const selectedNow = useRef(selected);
  selectedNow.current = selected;

  // Keep the middle of the map clear of the itinerary.
  useEffect(() => {
    const measure = () => {
      const el = panel.current;
      const top = document.querySelector<HTMLElement>(".dswitch.glass")?.offsetHeight ?? 0;  // the option switcher lies over the top
      if (!el || !listOpen || !stays.length) { setInset({ left: 0, top, bottom: phone() ? 90 : 0 }); return; }
      setInset({ left: 0, top, bottom: phone() ? el.offsetHeight + 90 : 0 });
    };
    measure();
    addEventListener("resize", measure);
    return () => removeEventListener("resize", measure);
  }, [listOpen, stays.length]);

  // Filters changed what is on the map: show all of it again.
  const first = useRef(true);
  useEffect(() => {
    if (first.current) { first.current = false; return; }
    map.current?.fit(true);
  }, [filters]);

  const years = new Set<number>();
  return (
    <>
      <h1 className="sr">{t("Map")}</h1>
      <FilterBar people={feed.people} filters={filters} onChange={setFilters} shown={countStays(shown.stays)} total={countStays(feed.stays)} />
      <div className={`mapview${listOpen && stays.length ? " with-list" : ""}${day !== null ? " scrubbing" : ""}${deciding && option ? " deciding" : ""}`}>
        <WorldMap ref={map} pins={pins} arcs={arcs} movers={movers} countries={[...stays.map((s) => s.place.country), ...(option?.stops.map((s) => s.place.country) ?? [])]} inset={inset ?? undefined} hold={inset === null}
          selected={current ? placeKey(current) : null} onSelect={selectPin} label={t("Map of stays")}>
          <div className="map-controls">
            {bases.length > 0 && (
              <button type="button" aria-pressed={withBases} aria-label={t("Where people are based")} title={t("Where people are based (only you see this)")} onClick={() => setWithBases(!withBases)}><Icon name="home" /></button>
            )}
            <button type="button" aria-label={t("Zoom in")} title={t("Zoom in")} onClick={() => map.current?.zoomBy(1.8)}><Icon name="plus" /></button>
            <button type="button" aria-label={t("Zoom out")} title={t("Zoom out")} onClick={() => map.current?.zoomBy(1 / 1.8)}><Icon name="minus" /></button>
            <button type="button" aria-label={t("Show all stays")} title={t("Show all stays")} onClick={() => { select(null); map.current?.fit(true); }}><Icon name="fit" /></button>
          </div>
          {deciding && option && (
            <DecideSwitch decision={deciding} options={choices} value={option.id} onChange={setOptionId} glass>
              <p className="dswitch-foot">
                <span>{option.stops.map((s) => `${s.place.city || s.place.name} ${s.dates.replace(/ \d{4}$/, "")}`).join(" · ")}</span>
                <a href={`${deciding.url}?option=${option.id}`}>{t("Open it")}</a>
              </p>
            </DecideSwitch>
          )}
          {day !== null && span && (
            <div className="map-scrub map-glass" role="group" aria-label={t("Play the dates")}>
              <button type="button" className="map-scrub-play" aria-label={playing ? t("Pause") : t("Play")} onClick={() => (playing ? setPlaying(false) : play())}>
                <Icon name={playing ? "pause" : "play"} />
              </button>
              <label className="sr" htmlFor="map-day">{t("Date")}</label>
              <input id="map-day" type="range" min={span.from} max={span.to} step={DAY} value={day}
                aria-valuetext={sayDay(day)} onChange={(ev) => { setPlaying(false); setDay(Number(ev.target.value)); }} />
              <output htmlFor="map-day">{sayDay(day)}</output>
              <button type="button" className="map-scrub-close" aria-label={t("Stop playing the dates")} title={t("Close")} onClick={() => { setPlaying(false); setDay(null); }}><Icon name="close" /></button>
            </div>
          )}
          {stays.length > 1 && (
            <div className="map-tools">
              {day === null && (
                <button type="button" className="map-tool" onClick={play}><Icon name="play" />{t("Play the year")}</button>
              )}
              <button type="button" className="map-tool list-toggle" aria-pressed={listOpen} onClick={() => setListOpen(!listOpen)}>
                <Icon name="list" />{listOpen ? t("Hide list") : t("List")}
              </button>
            </div>
          )}
          {stays.length === 0 && (
            <div className="map-note">
              <p><strong>{feed.stays.length ? t("No stays match these filters.") : t("Nothing on the map yet.")}</strong></p>
              {feed.stays.length
                ? <button type="button" className="button secondary small" onClick={() => setFilters({ person: [], category: [], status: [], start: "", end: "", overlapping: false, q: "" })}>{t("Clear filters")}</button>
                : <a className="button small" href="/stays/new/">{t("Add your first stay")}</a>}
            </div>
          )}
        </WorldMap>
        {stays.length > 0 && (
          <aside ref={panel} className="map-list" aria-label={t("Stays in date order")} hidden={!listOpen}>
            <ol ref={list}>
              {stays.filter((s) => !s.joint_of || !stays.some((o) => o.id === s.joint_of)).map((s, i) => {
                const year = +s.start.slice(0, 4);
                const head = !years.has(year);
                years.add(year);
                const who = people.get(s.person);
                const on = s.id === selected;
                const past = s.end < feed.today;
                return (
                  <li key={s.id} data-stay={s.id} className={`stop${on ? " on" : ""}${past ? " past" : ""}${nowStays.has(s.id) ? " now" : ""}`}>
                    {head && <span className="stop-year">{year}</span>}
                    <button type="button" className={`stop-card cat-${s.category} status-${s.status ?? "confirmed"}`} aria-pressed={on}
                      onClick={() => select(on ? null : s.id)}>
                      <span className="stop-n" style={{ borderColor: who?.colour }}>{i + 1}</span>
                      <span className="stop-text">
                        <strong>{s.place.name}{s.place.country && s.place.name !== s.place.country ? <small> {s.place.country}</small> : null}</strong>
                        <span>{s.dates_label}</span>
                        <span className="muted">
                          {(feed.people.length > 1 || !!s.companions?.length) && <>{names([who?.name ?? "", ...(s.companions ?? []).map((c) => c.name)].filter(Boolean))} · </>}
                          {s.category !== "hidden" && categoryWord(s.category)}{s.status && s.status !== "confirmed" ? ` · ${statusWord(s.status)}` : ""}
                          {s.overlap && <em className="hot"> · {t("overlap")}</em>}
                        </span>
                      </span>
                    </button>
                    {on && s.url && <a className="stop-open" href={s.url}><T text="Open<span> {title}</span>" span={<span className="sr" />} title={s.title} />{" "}<Icon name="chevron" /></a>}
                  </li>
                );
              })}
            </ol>
          </aside>
        )}
      </div>
    </>
  );
}
