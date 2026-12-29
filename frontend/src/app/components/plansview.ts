/* What the timeline, lines, map and list show: whose plans, which kinds, and
   what is left out. Pure functions, no drawing (that is filters.tsx).

   The choice lives in the address, so it survives a reload, moves between the
   views and can be bookmarked. What the address doesn't say comes from the
   user's own default (travel/plans_view.py), or else the standard view: only
   the user, without ideas or what is over. So an empty address is "my
   default", and "everyone" has a form of its own (?who=all). */
import type { Feed, FeedPerson } from "../types";

export type Group = "me" | "near" | "everyone";
/** A group, or the people ticked one by one. */
export type People = Group | number[];

export interface Filters {
  people: People;
  /** Stays that are only ideas, and what is over: left out unless on. */
  ideas: boolean;
  past: boolean;
  category: string[];
  status: string[];
  start: string;
  end: string;
  overlapping: boolean;
  /** Words to find in a stay's title or place. */
  q: string;
}
/** What a default can hold: never dates or search words. */
export type Kept = Pick<Filters, "people" | "ideas" | "past" | "category" | "status">;
export type Page = "timeline" | "lines" | "map" | "list";

export const CATEGORY_KEYS = ["work", "personal", "joint"];
export const STATUS_KEYS = ["confirmed", "tentative", "idea"];
const ISO = /^\d{4}-\d{2}-\d{2}$/;
const WHO: Record<string, Group> = { me: "me", near: "near", all: "everyone" };
const OURS = ["who", "person", "ideas", "past", "category", "status", "start", "end", "overlapping", "q"];

/** One order for the same people, so two choices can be told apart by what they say. */
const byNumber = (ids: number[]) => [...new Set(ids)].sort((a, b) => a - b);

/** Where a page starts. Lines are there to compare people, so they begin with company. */
export const baseFor = (page: Page, saved?: Kept | null): Kept =>
  saved ? { ...saved, people: Array.isArray(saved.people) ? byNumber(saved.people) : saved.people } : { people: page === "lines" ? "near" : "me", ideas: false, past: false, category: [], status: [] };

export function readFilters(search: string, base: Kept): Filters {
  const q = new URLSearchParams(search);
  const date = (key: string) => (ISO.test(q.get(key) ?? "") ? q.get(key)! : "");
  const flag = (key: "ideas" | "past") => (q.has(key) ? q.get(key) !== "0" : base[key]);
  const some = (key: "category" | "status", all: string[]) => (q.has(key) ? all.filter((v) => q.getAll(key).includes(v)) : base[key]);
  const ids = q.getAll("person").map(Number).filter((n) => Number.isInteger(n) && n > 0);
  const overlapping = q.has("overlapping");
  return {
    people: ids.length ? byNumber(ids) : WHO[q.get("who") ?? ""] ?? (overlapping ? "everyone" : base.people),
    ideas: flag("ideas"),
    past: flag("past"),
    category: some("category", CATEGORY_KEYS),
    status: some("status", STATUS_KEYS),
    start: date("start"),
    end: date("end"),
    overlapping,
    q: (q.get("q") ?? "").slice(0, 80),
  };
}

const same = (a: unknown, b: unknown) => JSON.stringify(a) === JSON.stringify(b);

/** The address for a choice: only what differs from where the page starts.
    `now` is the address as it is, whose other parts are kept. */
export function writeFilters(f: Filters, base: Kept, now = ""): string {
  const q = new URLSearchParams(now);
  OURS.forEach((key) => q.delete(key));
  const start = f.overlapping ? "everyone" : base.people;
  if (!same(f.people, start)) {
    if (Array.isArray(f.people)) f.people.forEach((p) => q.append("person", String(p)));
    else q.set("who", f.people === "everyone" ? "all" : f.people);
  }
  if (f.ideas !== base.ideas) q.set("ideas", f.ideas ? "1" : "0");
  if (f.past !== base.past) q.set("past", f.past ? "1" : "0");
  for (const key of ["category", "status"] as const) {
    if (same(f[key], base[key])) continue;
    if (f[key].length) f[key].forEach((v) => q.append(key, v));
    else q.set(key, "any");
  }
  if (f.start) q.set("start", f.start);
  if (f.end) q.set("end", f.end);
  if (f.overlapping) q.set("overlapping", "on");
  if (f.q.trim()) q.set("q", f.q.trim());
  const text = q.toString();
  return text ? `?${text}` : "";
}

/** What is on in the Filters menu (people and search have places of their own). */
export const countFilters = (f: Filters) =>
  f.category.length + f.status.length + (f.ideas ? 1 : 0) + (f.past ? 1 : 0) + (f.start || f.end ? 1 : 0) + (f.overlapping ? 1 : 0);

/** Whether fewer of the chosen people's stays show than there are to show. */
export const narrows = (f: Filters) => !!(f.category.length || f.status.length || f.start || f.end || f.overlapping || f.q.trim());

const plain = (text: string) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/** Every word typed is somewhere in the text, whatever the accents or case. */
export const finds = (q: string, text: string) => {
  const hay = plain(text);
  return plain(q).split(/\s+/).filter(Boolean).every((word) => hay.includes(word));
};

interface Dated { start: string; end: string; category?: string; status?: string | null; text?: string; overlap?: boolean }

/** Whether a stay is what was asked for. A filter never matches what the viewer's
    level hides: a stay shown only as "Away" has no category or status to match. */
export function passes(f: Filters, s: Dated): boolean {
  if (f.category.length && !f.category.includes(s.category ?? "")) return false;
  if (f.status.length && !f.status.includes(s.status ?? "")) return false;
  if (f.overlapping && !s.overlap) return false;
  if (f.start && s.end < f.start) return false;
  if (f.end && s.start > f.end) return false;
  if (f.q.trim() && !finds(f.q, s.text ?? "")) return false;
  return true;
}

/** Why something that passes is left out all the same, or null. An idea that is
    over counts as over until the past is shown, so nothing is counted twice. */
export function leftOut(f: Filters, today: string, s: Dated): "past" | "ideas" | null {
  // Asking for dates that are gone is asking for the past.
  const past = f.past || (!!f.start && f.start < today) || (!!f.end && f.end < today);
  if (!past && s.end < today) return "past";
  // A rough stay that is part of an overlap is what "overlaps" asks for.
  if (s.status === "idea" && !f.ideas && !f.status.includes("idea") && !f.overlapping) return "ideas";
  return null;
}

/* --- Whose plans --- */

interface At { lat: number; lng: number }
interface Going { id: number; person: number; start: string; end: string; status?: string | null; overlap: boolean; place: At | null; companions?: { id: number }[]; joint_of?: number }
export interface Source { people: FeedPerson[]; stays: Going[]; me?: number | null; today: string }

const NEAR_KM = 150;
/** Kilometres between two places. */
export function apart(a: At, b: At) {
  const rad = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lng - a.lng) * rad) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
}

/** The people the user will be near, and how soon: whoever is on their current
 *  or coming stays (or they on theirs), then whoever's own stay crosses one of
 *  theirs nearby. Read from the stays themselves (who is named as coming
 *  along, the dates, the places), not from marks that only some rows carry. */
export function company({ stays, me, today }: Source, ideas = true): Map<number, string> {
  const coming = stays.filter((s) => s.end >= today && (ideas || s.status !== "idea"));
  const byId = new Map(stays.map((s) => [s.id, s]));
  const own = coming.filter((s) => s.person === me);
  const first = new Map<number, string>();
  const note = (person: number | undefined, day: string) => {
    if (person === undefined || person === me) return;
    const had = first.get(person);
    if (!had || day < had) first.set(person, day);
  };
  for (const s of coming) {
    const along = (s.companions ?? []).map((c) => c.id);
    const whose = s.joint_of ? byId.get(s.joint_of)?.person : undefined;
    if (s.person === me) {
      // Mine: everyone named on it. A copy of someone's stay I'm on: its owner.
      for (const id of along) note(id, `0${s.start}`);
      note(whose, `0${s.start}`);
      continue;
    }
    if (along.some((id) => id === me) || (whose !== undefined && whose === me)) { note(s.person, `0${s.start}`); continue; }
    // Their own stay: with me if it crosses one of mine in the same place, near if close by.
    for (const m of own) {
      if (m.start > s.end || s.start > m.end) continue;
      if (!m.place || !s.place) { if (s.overlap) note(s.person, `1${s.start}`); continue; }
      const km = apart(m.place, s.place);
      if (km <= NEAR_KM) note(s.person, `${km <= 15 ? 0 : 1}${s.start > m.start ? s.start : m.start}`);
    }
  }
  return first;
}

/** Everyone, the user first, then soonest company, then by name. */
export function inOrder(people: FeedPerson[], me: number | null | undefined, near: Map<number, string>): FeedPerson[] {
  const rank = (p: FeedPerson) => (p.id === me ? "" : near.get(p.id) ?? "9");
  return people.map((p) => (p.id === me ? { ...p, is_me: true } : p))
    .sort((a, b) => rank(a).localeCompare(rank(b)) || a.name.localeCompare(b.name));
}

/** The ids shown. People who are gone drop out; with nobody left it is only the user. */
export function chosen(people: People, order: FeedPerson[], near: Map<number, string>, me?: number | null): Set<number> {
  const mine = order.filter((p) => p.id === me).map((p) => p.id);
  if (people === "everyone") return new Set(order.map((p) => p.id));
  if (people === "me") return new Set(mine);
  if (people === "near") return new Set([...mine, ...order.filter((p) => near.has(p.id)).map((p) => p.id)]);
  const there = order.filter((p) => people.includes(p.id)).map((p) => p.id);
  return new Set(there.length ? there : mine);
}

/** The shortest way to say these people: a group where one fits. */
export function asPeople(ids: number[], order: FeedPerson[], me?: number | null): People {
  if (!ids.length || (ids.length === 1 && ids[0] === me)) return "me";
  return ids.length === order.length ? "everyone" : byNumber(ids);
}

/* --- The feed, with only what is shown --- */

export interface Hidden { ideas: number; past: number; people: number }

const placeText = (p: { name: string; city: string; country: string } | null) => (p ? `${p.name} ${p.city} ${p.country}` : "");
/** A joint stay is one stay, whoever's line it is drawn on. */
const oneStay = (s: { id: number; joint_of?: number }) => s.joint_of ?? s.id;
export const countStays = (stays: { id: number; joint_of?: number }[]) => new Set(stays.map(oneStay)).size;

export function viewFeed<F extends Feed & { today: string }>(feed: F, f: Filters, ids: Set<number>, order: FeedPerson[]): { shown: F; hidden: Hidden; total: number } {
  const past = new Set<string>(), ideas = new Set<string>();
  const theirs = feed.stays.filter((s) => ids.has(s.person));
  const found = new Set<number>(), drawn = new Set<number>();
  const stays = theirs.filter((s) => {
    if (!passes(f, { ...s, text: `${s.title} ${placeText(s.place)}` })) return false;
    found.add(s.id);
    const out = leftOut(f, feed.today, s);
    if (out) { (out === "past" ? past : ideas).add(`s${oneStay(s)}`); return false; }
    drawn.add(s.id);
    return true;
  });
  const stayOf = new Map(feed.stays.map((s) => [s.id, s]));
  const events = feed.events.filter((e) => {
    if (!ids.has(e.person)) return false;
    const stay = e.stay === null ? undefined : stayOf.get(e.stay);
    // An event has no status of its own: it follows its stay, if it has one. It is found by its own words, or by its stay's.
    if (!passes({ ...f, status: e.stay === null ? [] : f.status }, { ...e, overlap: !!stay?.overlap, text: stay && found.has(stay.id) ? `${e.title} ${f.q}` : e.title })) return false;
    // It goes with its stay: one that is left out was counted already.
    if (stay && found.has(stay.id) && !drawn.has(stay.id)) return false;
    const out = leftOut(f, feed.today, { ...e, status: e.stay === null ? null : e.status });
    if (out) (out === "past" ? past : ideas).add(`e${e.id}`);
    return !out;
  });
  let people = order.filter((p) => ids.has(p.id));
  // A search, or "overlaps only", is for the stays it finds: whoever has none of them gives up their row.
  if (f.q.trim() || f.overlapping) {
    const has = new Set([...stays.map((s) => s.person), ...events.map((e) => e.person)]);
    people = people.filter((p) => has.has(p.id));
  }
  return {
    shown: { ...feed, people, stays, events },
    hidden: { ideas: ideas.size, past: past.size, people: order.length - ids.size },
    total: countStays(theirs),
  };
}
