import { useEffect, useMemo, useState } from "react";
import { countStays, FilterBar, filterFeed, useFilters } from "@/components/filters";
import { Journey } from "@/components/Journey";
import type { PlansFeed } from "@/components/DecideTypes";
import { T, t } from "../../../i18n";

export const wide = true;

const PHONE_PEOPLE = 3;

export default function TimelinePage({ feed }: { feed: PlansFeed }) {
  const [filters, setFilters] = useFilters();
  // A phone has room for about three columns: start with you and the first two
  // others, unless the address already chose. The filter bar shows the rest.
  const [narrowed, setNarrowed] = useState(false);
  useEffect(() => {
    if (location.search || feed.people.length <= PHONE_PEOPLE || !matchMedia("(max-width: 640px)").matches) return;
    const me = feed.people.filter((p) => p.is_me);
    const others = feed.people.filter((p) => !p.is_me).slice(0, PHONE_PEOPLE - me.length);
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
