/* Travel lines: everyone's plans as lines through places, and each undecided
   stretch as branches to choose between. */
import { useMemo, useState } from "react";
import { countStays, FilterBar, filterFeed, useFilters } from "@/components/filters";
import type { PlansFeed } from "@/components/DecideTypes";
import { DecideSwitch } from "@/components/DecideSwitch";
import { LinesView } from "@/components/LinesView";
import { T, t } from "../../../i18n";

export const wide = true;

export default function LinesPage({ feed }: { feed: PlansFeed }) {
  const [filters, setFilters] = useFilters();
  const shown = useMemo(() => filterFeed(feed, filters), [feed, filters]);
  const decisions = useMemo(() => feed.decisions ?? [], [feed.decisions]);
  const [focus, setFocus] = useState<Record<string, number>>(() => {
    const asked = Number(new URLSearchParams(location.search).get("option"));
    return Object.fromEntries(decisions.map((d) => {
      const open = d.options.filter((o) => o.status === "open" && o.stops.length);
      return [d.code, (open.find((o) => o.id === asked) ?? open[0])?.id ?? 0];
    }));
  });
  const undecided = decisions.filter((d) => d.status === "open" && d.options.some((o) => o.status === "open" && o.stops.length));
  return (
    <>
      <h1 className="sr">{t("Travel lines")}</h1>
      <FilterBar people={feed.people} filters={filters} onChange={setFilters} shown={countStays(shown.stays)} total={countStays(feed.stays)} />
      {undecided.map((d) => (
        <DecideSwitch key={d.code} decision={d} options={d.options.filter((o) => o.status === "open" && o.stops.length)}
          value={focus[d.code]} onChange={(id) => setFocus({ ...focus, [d.code]: id })} />
      ))}
      <LinesView feed={shown} decisions={decisions} me={feed.me ?? null} today={feed.today} focus={focus}
        onFocus={(code, id) => setFocus({ ...focus, [code]: id })}
        empty={
          <p className="empty">
            {feed.stays.length
              ? t("Nothing matches these filters.")
              : <><T text="Nothing planned yet. <a>Add your first stay</a>, or <a2>start with a decision</a2>." a={<a href="/stays/new/" />} a2={<a href="/decide/new/" />} /></>}
          </p>
        } />
    </>
  );
}
