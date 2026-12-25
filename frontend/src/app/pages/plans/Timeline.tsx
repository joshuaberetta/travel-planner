import { useEffect, useMemo, useState } from "react";
import { countStays, FilterBar, filterFeed, useFilters } from "@/components/filters";
import { Journey } from "@/components/Journey";
import type { PlansFeed } from "@/components/DecideTypes";
import { T, t } from "../../../i18n";

export const wide = true;

const PHONE_PEOPLE = 3;

const NEAR_KM = 150;
function apart(a: { lat: number; lng: number }, b: { lat: number; lng: number }) {
  const rad = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lng - a.lng) * rad) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
}

/** The others, soonest company first: whoever is on your current or coming
 *  stays (or you on theirs), then whoever's own stay crosses one of yours
 *  nearby, then the rest in the order given. Read from the stays themselves
 *  (who is named as coming along, the dates, the places), not from marks that
 *  only some rows carry. */
export function nextWith(feed: PlansFeed, mine: number[]): PlansFeed["people"] {
  const coming = feed.stays.filter((s) => s.end >= feed.today);
  const own = coming.filter((s) => mine.includes(s.person));
  const first = new Map<number, string>();
  const note = (person: number | undefined, day: string) => {
    if (person === undefined || mine.includes(person)) return;
    const had = first.get(person);
    if (!had || day < had) first.set(person, day);
  };
  for (const s of coming) {
    const along = (s.companions ?? []).map((c) => c.id);
    if (mine.includes(s.person)) {
      // Mine: everyone named on it. A copy of someone's stay I'm on: its owner.
      for (const id of along) note(id, `0${s.start}`);
      if (s.joint_of) note(feed.stays.find((x) => x.id === s.joint_of)?.person, `0${s.start}`);
      continue;
    }
    const whose = s.joint_of ? feed.stays.find((x) => x.id === s.joint_of)?.person : undefined;
    if (along.some((id) => mine.includes(id)) || (whose !== undefined && mine.includes(whose))) { note(s.person, `0${s.start}`); continue; }
    // Their own stay: with me if it crosses one of mine in the same place, near if close by.
    for (const m of own) {
      if (m.start > s.end || s.start > m.end) continue;
      if (!m.place || !s.place) { if (s.overlap) note(s.person, `1${s.start}`); continue; }
      const km = apart(m.place, s.place);
      if (km <= NEAR_KM) note(s.person, `${km <= 15 ? 0 : 1}${s.start > m.start ? s.start : m.start}`);
    }
  }
  const others = feed.people.filter((p) => !mine.includes(p.id));
  return [...others].sort((a, b) => (first.get(a.id) ?? "9").localeCompare(first.get(b.id) ?? "9") || others.indexOf(a) - others.indexOf(b));
}

export default function TimelinePage({ feed }: { feed: PlansFeed }) {
  const [filters, setFilters] = useFilters();
  // A phone has room for about three columns: start with you and the two people
  // you'll be with next, unless the address already chose. The filter bar shows the rest.
  const [narrowed, setNarrowed] = useState(false);
  useEffect(() => {
    if (location.search || feed.people.length <= PHONE_PEOPLE || !matchMedia("(max-width: 640px)").matches) return;
    // The feed says who you are by id (`me`); its people carry no mark of their own.
    const me = feed.people.filter((p) => p.id === feed.me || p.is_me);
    const others = nextWith(feed, me.map((p) => p.id)).slice(0, PHONE_PEOPLE - me.length);
    setFilters({ ...filters, person: [...me, ...others].map((p) => p.id) });
    setNarrowed(true);
    // Once, when the page opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  const shown = useMemo(() => filterFeed(feed, filters), [feed, filters]);
  // Undecided stretches (your own only): one block each, not a bar per option.
  const blocks = useMemo(() => (feed.decisions ?? [])
    .filter((d) => d.status === "open" && shown.people.some((p) => p.id === d.person))
    .map((d) => ({ person: d.person, start: d.start, end: d.end, label: d.title, url: d.url, count: d.options.filter((o) => o.status === "open").length })),
  [feed.decisions, shown.people]);
  return (
    <>
      <h1 className="sr">{t("Timeline")}</h1>
      <FilterBar people={feed.people} filters={filters} onChange={setFilters} shown={countStays(shown.stays)} total={countStays(feed.stays)} />
      {narrowed && filters.person.length > 0 && (
        <p className="muted small">
          {t("Showing {shown} of {total} people to fit this screen.", { shown: filters.person.length, total: feed.people.length })}{" "}
          <button type="button" className="link" onClick={() => { setFilters({ ...filters, person: [] }); setNarrowed(false); }}>{t("Show everyone")}</button>
        </p>
      )}
      <Journey feed={shown} today={feed.today} blocks={blocks} empty={
        <p className="empty">
          {feed.stays.length + feed.events.length
            ? t("Nothing matches these filters.")
            : <><T text="Nothing planned yet. <a>Add your first stay</a>, or ask your AI assistant to add it for you." a={<a href="/stays/new/" />} /></>}
        </p>
      } />
      <p className="muted small jr-hint">{t("Drag to move through time, pinch or use the buttons to zoom. Double-click an empty spot to add a stay there.")}</p>
    </>
  );
}
