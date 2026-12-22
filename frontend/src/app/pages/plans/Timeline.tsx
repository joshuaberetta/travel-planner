import { useMemo } from "react";
import { FilterBar, filterFeed, useFilters } from "@/components/filters";
import { Journey } from "@/components/Journey";
import type { PlansFeed } from "@/components/DecideTypes";
import { T, t } from "../../../i18n";

export const wide = true;

export default function TimelinePage({ feed }: { feed: PlansFeed }) {
  const [filters, setFilters] = useFilters();
  const shown = useMemo(() => filterFeed(feed, filters), [feed, filters]);
  // Undecided stretches (your own only): one block each, not a bar per option.
  const blocks = useMemo(() => (feed.decisions ?? [])
    .filter((d) => d.status === "open" && shown.people.some((p) => p.id === d.person))
    .map((d) => ({ person: d.person, start: d.start, end: d.end, label: d.title, url: d.url, count: d.options.filter((o) => o.status === "open").length })),
  [feed.decisions, shown.people]);
  return (
    <>
      <h1 className="sr">{t("Timeline")}</h1>
      <FilterBar people={feed.people} filters={filters} onChange={setFilters} shown={shown.stays.length} total={feed.stays.length} />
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
