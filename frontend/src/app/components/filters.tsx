/* The filters shared by the timeline, lines, map and list. They work in the
   browser, on what the server already sent, so a change shows at once. The
   choice lives in the address (?person=3&category=work), so it survives a
   reload, moves with you between the views, and can be bookmarked.

   The chips double as the legend: each shows how its kind of stay is drawn. */
import { useCallback, useEffect, useMemo, useState } from "react";
import type { Feed, FeedPerson } from "../types";
import { Icon } from "./Icon";
import { locale, msg, t, tn } from "../../i18n";

export interface Filters {
  person: number[];
  category: string[];
  status: string[];
  start: string;
  end: string;
  overlapping: boolean;
  /** Words to find in a stay's title or place. */
  q: string;
}

const CATEGORIES: [string, string][] = [["work", msg("Work")], ["personal", msg("Personal")], ["joint", msg("Joint")]];
const STATUSES: [string, string][] = [["confirmed", msg("Confirmed")], ["tentative", msg("Tentative")], ["idea", msg("Idea")]];
const ISO = /^\d{4}-\d{2}-\d{2}$/;

export function readFilters(search: string): Filters {
  const q = new URLSearchParams(search);
  const date = (key: string) => (ISO.test(q.get(key) ?? "") ? q.get(key)! : "");
  return {
    person: q.getAll("person").map(Number).filter(Number.isInteger),
    category: q.getAll("category").filter((c) => CATEGORIES.some(([v]) => v === c)),
    status: q.getAll("status").filter((s) => STATUSES.some(([v]) => v === s)),
    start: date("start"),
    end: date("end"),
    overlapping: q.has("overlapping"),
    q: (q.get("q") ?? "").slice(0, 80),
  };
}

export function writeFilters(f: Filters): string {
  const q = new URLSearchParams();
  f.person.forEach((p) => q.append("person", String(p)));
  f.category.forEach((c) => q.append("category", c));
  f.status.forEach((s) => q.append("status", s));
  if (f.start) q.set("start", f.start);
  if (f.end) q.set("end", f.end);
  if (f.overlapping) q.set("overlapping", "on");
  if (f.q.trim()) q.set("q", f.q.trim());
  const text = q.toString();
  return text ? `?${text}` : "";
}

export const countFilters = (f: Filters) =>
  f.person.length + f.category.length + f.status.length + (f.start || f.end ? 1 : 0) + (f.overlapping ? 1 : 0) + (f.q.trim() ? 1 : 0);

interface Dated { person: number; start: string; end: string; category?: string; status?: string | null; text?: string }

const plain = (text: string) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/** Every word typed is somewhere in the text, whatever the accents or case. */
export const finds = (q: string, text: string) => {
  const hay = plain(text);
  return plain(q).split(/\s+/).filter(Boolean).every((word) => hay.includes(word));
};

/** Whether a stay passes. A filter never matches what the viewer's level hides:
    a stay shown only as "Away" has no category or status to match. */
export function passes(f: Filters, s: Dated & { overlap?: boolean }): boolean {
  if (f.person.length && !f.person.includes(s.person)) return false;
  if (f.category.length && !f.category.includes(s.category ?? "")) return false;
  if (f.status.length && !f.status.includes(s.status ?? "")) return false;
  if (f.overlapping && !s.overlap) return false;
  if (f.start && s.end < f.start) return false;
  if (f.end && s.start > f.end) return false;
  if (f.q.trim() && !finds(f.q, s.text ?? "")) return false;
  return true;
}

const placeText = (p: { name: string; city: string; country: string } | null) => (p ? `${p.name} ${p.city} ${p.country}` : "");

export function filterFeed(feed: Feed, f: Filters): Feed {
  const stays = feed.stays.filter((s) => passes(f, { ...s, text: `${s.title} ${placeText(s.place)}` }));
  const found = new Set(stays.map((s) => s.id));
  const overlapping = new Set(feed.stays.filter((s) => s.overlap).map((s) => s.id));
  const events = feed.events.filter((e) => {
    if (f.person.length && !f.person.includes(e.person)) return false;
    if (f.category.length && !f.category.includes(e.category)) return false;
    // An event has no status of its own: it follows its stay, if it has one.
    if (f.status.length && e.stay !== null && !f.status.includes(e.status)) return false;
    if (f.overlapping && !(e.stay !== null && overlapping.has(e.stay))) return false;
    if (f.start && e.end < f.start) return false;
    if (f.end && e.start > f.end) return false;
    // An event is found by its own words, or by its stay's.
    if (f.q.trim() && !finds(f.q, e.title) && !(e.stay !== null && found.has(e.stay))) return false;
    return true;
  });
  // People left out by name lose their column or row too, so the rest get the room.
  let people = f.person.length ? feed.people.filter((p) => f.person.includes(p.id)) : feed.people;
  // A search, or "overlaps only", is for the stays it finds: whoever has none of them gives up their row.
  if (f.q.trim() || f.overlapping) {
    const has = new Set([...stays.map((s) => s.person), ...events.map((e) => e.person)]);
    people = people.filter((p) => has.has(p.id));
  }
  return { ...feed, people, stays, events };
}

/** Stays as a person counts them: a joint stay once, not once per person on it. */
export const countStays = (stays: { joint_of?: number }[]) => stays.filter((s) => !s.joint_of).length;

export function useFilters() {
  const [filters, setFilters] = useState(() => readFilters(location.search));
  const change = useCallback((next: Filters) => {
    setFilters(next);
    history.replaceState(history.state, "", location.pathname + writeFilters(next) + location.hash);
  }, []);
  return [filters, change] as const;
}

const toggle = <T,>(list: T[], value: T) => (list.includes(value) ? list.filter((v) => v !== value) : [...list, value]);

function Chip({ on, onClick, children, label }: { on: boolean; onClick: () => void; children: React.ReactNode; label?: string }) {
  return (
    <button type="button" className={`chip${on ? " on" : ""}`} aria-pressed={on} aria-label={label} onClick={onClick}>
      {children}
    </button>
  );
}

const day = (d: Date) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const short = (iso: string) => new Date(`${iso}T00:00`).toLocaleDateString(locale(), { day: "numeric", month: "short", year: "2-digit" });

export function FilterBar({ people, filters, onChange, shown, total }: {
  people: FeedPerson[]; filters: Filters; onChange: (f: Filters) => void;
  /** How many stays pass, of how many: said aloud and shown when filtering. */
  shown: number; total: number;
}) {
  const [dates, setDates] = useState(false);
  const active = countFilters(filters);
  const set = (part: Partial<Filters>) => onChange({ ...filters, ...part });
  const dated = !!(filters.start || filters.end);
  const dateLabel = !dated ? t("Dates")
    : filters.start && filters.end ? `${short(filters.start)} – ${short(filters.end)}`
    : filters.start ? t("From {date}", { date: short(filters.start) }) : t("Until {date}", { date: short(filters.end) });
  const now = useMemo(() => new Date(), []);
  const presets: [string, string, string][] = [
    [t("From today"), day(now), ""],
    [t("Next 3 months"), day(now), day(new Date(now.getFullYear(), now.getMonth() + 3, now.getDate()))],
    [`${now.getFullYear()}`, `${now.getFullYear()}-01-01`, `${now.getFullYear()}-12-31`],
    [`${now.getFullYear() + 1}`, `${now.getFullYear() + 1}-01-01`, `${now.getFullYear() + 1}-12-31`],
  ];
  useEffect(() => {
    if (!dates) return;
    const onKey = (ev: KeyboardEvent) => { if (ev.key === "Escape") setDates(false); };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [dates]);

  return (
    <section className="filterbar" aria-label={t("Filters")}>
      <div className="chips" role="group" aria-label={t("Show only")}>
        {/* First here, so a phone's sideways strip starts with them; wide screens show them last. */}
        <input type="search" className="filter-search" value={filters.q} placeholder={t("Search stays…")} aria-label={t("Search stays by title or place")}
          onChange={(ev) => set({ q: ev.target.value })} />
        {active > 0 && (
          <button type="button" className="chip clear" onClick={() => { onChange(readFilters("")); setDates(false); }}>
            <Icon name="close" />{t("Clear")}
          </button>
        )}
        {people.length > 1 && (
          <>
            {people.map((p) => (
              <Chip key={p.id} on={filters.person.includes(p.id)} onClick={() => set({ person: toggle(filters.person, p.id) })}>
                <span className="dot" style={{ background: p.colour }} />{p.name}
              </Chip>
            ))}
            <span className="chip-gap" />
          </>
        )}
        {CATEGORIES.map(([value, label]) => (
          <Chip key={value} on={filters.category.includes(value)} onClick={() => set({ category: toggle(filters.category, value) })}>
            <span className={`swatch cat-${value}`} />{t(label)}
          </Chip>
        ))}
        <span className="chip-gap" />
        {STATUSES.map(([value, label]) => (
          <Chip key={value} on={filters.status.includes(value)} onClick={() => set({ status: toggle(filters.status, value) })}>
            <span className={`swatch status-${value}`} />{t(label)}
          </Chip>
        ))}
        <span className="chip-gap" />
        <Chip on={filters.overlapping} onClick={() => set({ overlapping: !filters.overlapping })}>
          <span className="swatch has-overlap" />{t("Overlaps")}
        </Chip>
        <button type="button" className={`chip${dated ? " on" : ""}`} aria-expanded={dates} aria-controls="filter-dates"
          onClick={() => setDates(!dates)}>
          <Icon name="calendar" />{dateLabel}
        </button>
      </div>
      {dates && (
        <div className="filter-dates" id="filter-dates">
          <label>{t("From")}{" "}<input type="date" value={filters.start} max={filters.end || undefined} onChange={(ev) => set({ start: ev.target.value })} /></label>
          <label>{t("To")}{" "}<input type="date" value={filters.end} min={filters.start || undefined} onChange={(ev) => set({ end: ev.target.value })} /></label>
          <span className="presets">
            {presets.map(([label, start, end]) => (
              <button key={label} type="button" className="link" onClick={() => set({ start, end })}>{label}</button>
            ))}
            {dated && <button type="button" className="link" onClick={() => set({ start: "", end: "" })}>{t("Any time")}</button>}
          </span>
        </div>
      )}
      <p className={active ? "filter-count" : "sr"} role="status">
        {active ? tn("Showing {shown} of {n} stay", "Showing {shown} of {n} stays", total, { shown }) : ""}
      </p>
    </section>
  );
}
