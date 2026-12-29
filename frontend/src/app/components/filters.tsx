/* The bar shared by the timeline, lines, map and list: a search, whose plans,
   and one Filters menu. It works in the browser, on what the server already
   sent, so a change shows at once. What it all means is in plansview.ts.

   The menu doubles as the legend: each choice shows how its stays are drawn. */
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { FeedPerson } from "../types";
import { visit } from "../lib/router";
import { Icon } from "./Icon";
import { PeoplePicker } from "./PeoplePicker";
import { Popup } from "./Popup";
import { baseFor, chosen, company, countFilters, type Filters, type Hidden, inOrder, type Kept, narrows, type Page, readFilters, type Source, writeFilters } from "./plansview";
import { locale, msg, t, tn } from "../../i18n";

const CATEGORIES: [string, string][] = [["work", msg("Work")], ["personal", msg("Personal")], ["joint", msg("Joint")]];
const STATUSES: [string, string][] = [["confirmed", msg("Confirmed")], ["tentative", msg("Tentative")], ["idea", msg("Idea")]];

export interface Plans {
  page: Page;
  filters: Filters;
  change: (part: Partial<Filters>) => void;
  /** Back to where the page starts: the user's default, or the standard view. */
  clear: () => void;
  changed: boolean;
  base: Kept;
  saved: Kept | null;
  /** Everyone there is, the user first, then soonest company. */
  order: FeedPerson[];
  ids: Set<number>;
  /** How many people the user will be near. */
  near: number;
}

/** The choice for one of the plans views, kept in the address. */
export function usePlans(page: Page, source: Source, saved: Kept | null = null): Plans {
  const kept = JSON.stringify(saved);
  const base = useMemo(() => baseFor(page, JSON.parse(kept) as Kept | null), [page, kept]);
  const [filters, setFilters] = useState(() => readFilters(location.search, base));
  const write = useCallback((next: Filters) => {
    setFilters(next);
    history.replaceState(history.state, "", location.pathname + writeFilters(next, base, location.search) + location.hash);
  }, [base]);
  // A default just saved, or given up: the page is where it now starts. Dates and words stay.
  const last = useRef(base);
  useEffect(() => {
    if (last.current === base) return;
    last.current = base;
    write({ ...readFilters("", base), start: filters.start, end: filters.end, q: filters.q });
  }, [base, filters, write]);
  const near = useMemo(() => company(source, filters.ideas), [source, filters.ideas]);
  const order = useMemo(() => inOrder(source.people, source.me, near), [source, near]);
  const ids = useMemo(() => chosen(filters.people, order, near, source.me), [filters.people, order, near, source.me]);
  return {
    page, filters, base, saved, order, ids, near: near.size,
    change: (part) => write({ ...filters, ...part }),
    clear: () => write(readFilters("", base)),
    changed: writeFilters(filters, base) !== "",
  };
}

const toggle = <T,>(list: T[], value: T) => (list.includes(value) ? list.filter((v) => v !== value) : [...list, value]);

function Chip({ on, onClick, children }: { on: boolean; onClick: () => void; children: ReactNode }) {
  return <button type="button" className={`chip${on ? " on" : ""}`} aria-pressed={on} onClick={onClick}>{children}</button>;
}

const day = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const short = (iso: string) => new Date(`${iso}T00:00`).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "2-digit" });

function Dates({ filters, change }: Pick<Plans, "filters" | "change">) {
  const now = useMemo(() => new Date(), []);
  const presets: [string, string, string][] = [
    [t("From today"), day(now), ""],
    [t("Next 3 months"), day(now), day(new Date(now.getFullYear(), now.getMonth() + 3, now.getDate()))],
    [`${now.getFullYear()}`, `${now.getFullYear()}-01-01`, `${now.getFullYear()}-12-31`],
    [`${now.getFullYear() + 1}`, `${now.getFullYear() + 1}-01-01`, `${now.getFullYear() + 1}-12-31`],
  ];
  return (
    <div className="filter-dates">
      <label>{t("From")}{" "}<input type="date" value={filters.start} max={filters.end || undefined} onChange={(ev) => change({ start: ev.target.value })} /></label>
      <label>{t("To")}{" "}<input type="date" value={filters.end} min={filters.start || undefined} onChange={(ev) => change({ end: ev.target.value })} /></label>
      <span className="presets">
        {presets.map(([label, start, end]) => (
          <button key={label} type="button" className="link" onClick={() => change({ start, end })}>{label}</button>
        ))}
        {(filters.start || filters.end) && <button type="button" className="link" onClick={() => change({ start: "", end: "" })}>{t("Any time")}</button>}
      </span>
    </div>
  );
}

function FilterMenu({ plans }: { plans: Plans }) {
  const { filters, change, base, saved, page } = plans;
  const on = countFilters(filters);
  // Looking at overlaps brings in the people they are with; leaving them goes back.
  const overlaps = () => change(filters.overlapping
    ? { overlapping: false, ...(filters.people === "everyone" ? { people: base.people } : {}) }
    : { overlapping: true, ...(Array.isArray(filters.people) ? {} : { people: "everyone" as const }) });
  const keep = (data: Record<string, string>) => void visit("/plans-default/", { method: "post", keepScroll: true, data: { ...data, next: location.pathname } });
  const view: Kept = { people: filters.overlapping && filters.people === "everyone" ? base.people : filters.people, ideas: filters.ideas, past: filters.past, category: filters.category, status: filters.status };
  const isBase = JSON.stringify(view) === JSON.stringify({ people: base.people, ideas: base.ideas, past: base.past, category: base.category, status: base.status });
  return (
    <Popup className={on ? "on" : ""} title={t("Filters")} panelClass="filter-menu"
      label={<><Icon name="filter" />{t("Filters")}{on > 0 && <b className="chip-count">{on}</b>}</>}>
      <fieldset>
        <legend>{t("Also show")}</legend>
        <Chip on={filters.ideas} onClick={() => change({ ideas: !filters.ideas })}><span className="swatch status-idea" />{t("Ideas")}</Chip>
        {/* The list folds what is over away by itself. */}
        {page !== "list" && <Chip on={filters.past} onClick={() => change({ past: !filters.past })}>{t("What is over")}</Chip>}
      </fieldset>
      <fieldset>
        <legend>{t("Only these")}</legend>
        {CATEGORIES.map(([value, label]) => (
          <Chip key={value} on={filters.category.includes(value)} onClick={() => change({ category: CATEGORIES.map(([v]) => v).filter((v) => toggle(filters.category, value).includes(v)) })}>
            <span className={`swatch cat-${value}`} />{t(label)}
          </Chip>
        ))}
        <span className="chip-break" />
        {STATUSES.map(([value, label]) => (
          <Chip key={value} on={filters.status.includes(value)} onClick={() => change({ status: STATUSES.map(([v]) => v).filter((v) => toggle(filters.status, value).includes(v)) })}>
            <span className={`swatch status-${value}`} />{t(label)}
          </Chip>
        ))}
        <span className="chip-break" />
        <Chip on={filters.overlapping} onClick={overlaps}><span className="swatch has-overlap" />{t("Overlaps")}</Chip>
      </fieldset>
      <fieldset>
        <legend>{t("Dates")}</legend>
        <Dates filters={filters} change={change} />
      </fieldset>
      {(!isBase || saved) && (
        <div className="filter-keep">
          {!isBase && <button type="button" className="link" onClick={() => keep({ view: JSON.stringify(view) })}>{t("Make this my default")}</button>}
          {saved && <button type="button" className="link" onClick={() => keep({ do: "forget" })}>{t("Back to the standard view")}</button>}
          <span className="muted small">{t("People, ideas, what is over and kinds are kept, on all your devices. Dates and searches are not.")}</span>
        </div>
      )}
    </Popup>
  );
}

/** One quiet line: how much is shown when narrowed, and what is left out, each part a tap away. */
function LeftOut({ plans, hidden, shown, total }: { plans: Plans; hidden: Hidden; shown: number; total: number }) {
  const { filters, change } = plans;
  const parts: [string, string, () => void][] = [];
  if (hidden.ideas) parts.push(["ideas", tn("{n} idea", "{n} ideas", hidden.ideas), () => change({ ideas: true })]);
  if (hidden.past) parts.push(["past", t("{n} past", { n: hidden.past }), () => change({ past: true })]);
  if (hidden.people) parts.push(["people", tn("{n} person", "{n} people", hidden.people), () => change({ people: "everyone" })]);
  const dates = filters.start && filters.end ? `${short(filters.start)} – ${short(filters.end)}`
    : filters.start ? t("From {date}", { date: short(filters.start) }) : filters.end ? t("Until {date}", { date: short(filters.end) }) : "";
  if (!parts.length && !narrows(filters)) return null;
  return (
    <p className="filter-count">
      <span role="status">{narrows(filters) && <>{tn("Showing {shown} of {n} stay", "Showing {shown} of {n} stays", total, { shown })}{dates && ` (${dates})`}{parts.length > 0 && ". "}</>}</span>
      {parts.length > 0 && (
        <>
          {t("Hidden:")}{" "}
          {parts.map(([key, label, show], i) => (
            <span key={key}>{i > 0 && " · "}<button type="button" className="link" title={t("Show")} aria-label={t("Show {what}", { what: label })} onClick={show}>{label}</button></span>
          ))}
        </>
      )}
    </p>
  );
}

export function FilterBar({ plans, hidden, shown, total }: {
  plans: Plans; hidden: Hidden;
  /** How many stays pass, of how many of the people shown. */
  shown: number; total: number;
}) {
  const { filters, change, order, ids, near } = plans;
  return (
    <section className="filterbar" aria-label={t("Filters")}>
      <div className="planbar">
        <input type="search" className="filter-search" value={filters.q} placeholder={t("Search stays…")} aria-label={t("Search stays by title or place")}
          onChange={(ev) => change({ q: ev.target.value })} />
        {order.length > 1 && <PeoplePicker people={order} value={filters.people} ids={ids} near={near} onChange={(people) => change({ people })} />}
        <FilterMenu plans={plans} />
        {plans.changed && (
          <button type="button" className="chip clear" onClick={plans.clear} aria-label={t("Clear")}>
            <Icon name="close" /><span className="wide-only">{t("Clear")}</span>
          </button>
        )}
      </div>
      <LeftOut plans={plans} hidden={hidden} shown={shown} total={total} />
    </section>
  );
}

/** For a view with nothing to draw though there are plans: what is left out, and a way to it. */
export function NothingShown({ plans, hidden }: { plans: Plans; hidden: Hidden }) {
  const { change, changed, clear } = plans;
  return (
    <>
      {t("Nothing to show with these choices.")}{" "}
      {hidden.ideas > 0 && <button type="button" className="link" onClick={() => change({ ideas: true })}>{tn("Show {n} idea", "Show {n} ideas", hidden.ideas)}</button>}{" "}
      {hidden.past > 0 && <button type="button" className="link" onClick={() => change({ past: true })}>{t("Show {n} past", { n: hidden.past })}</button>}{" "}
      {hidden.people > 0 && <button type="button" className="link" onClick={() => change({ people: "everyone" })}>{t("Show everyone")}</button>}{" "}
      {changed && <button type="button" className="link" onClick={clear}>{t("Clear filters")}</button>}
    </>
  );
}
