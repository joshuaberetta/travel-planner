import { useMemo } from "react";
import { FilterBar, NothingShown, usePlans } from "@/components/filters";
import { countStays, viewFeed } from "@/components/plansview";
import { Journey } from "@/components/Journey";
import type { PlansFeed } from "@/components/DecideTypes";
import { T, t } from "../../../i18n";

export const wide = true;

export default function TimelinePage({ feed }: { feed: PlansFeed }) {
  const plans = usePlans("timeline", feed, feed.saved);
  const { filters, ids, order } = plans;
  const { shown, hidden, total } = useMemo(() => viewFeed(feed, filters, ids, order), [feed, filters, ids, order]);
  // Undecided stretches (your own only): one block each, not a bar per option.
  // One still to come needs an answer, so it shows with ideas off too.
  const blocks = useMemo(() => (feed.decisions ?? [])
    .filter((d) => d.status === "open" && ids.has(d.person) && (filters.past || d.end >= feed.today))
    .map((d) => ({ person: d.person, start: d.start, end: d.end, label: d.title, url: d.url, count: d.options.filter((o) => o.status === "open").length })),
  [feed.decisions, feed.today, ids, filters.past]);
  return (
    <>
      <h1 className="sr">{t("Timeline")}</h1>
      <FilterBar plans={plans} hidden={hidden} shown={countStays(shown.stays)} total={total} />
      <Journey feed={shown} today={feed.today} blocks={blocks} past={filters.past} from={filters.start} to={filters.end} empty={
        <p className="empty">
          {feed.stays.length + feed.events.length
            ? <NothingShown plans={plans} hidden={hidden} />
            : <><T text="Nothing planned yet. <a>Add your first stay</a>, or ask your AI assistant to add it for you." a={<a href="/stays/new/" />} /></>}
        </p>
      } />
      <p className="muted small jr-hint">{t("Drag to move through time, pinch or use the buttons to zoom. Double-click an empty spot to add a stay there.")}</p>
    </>
  );
}
