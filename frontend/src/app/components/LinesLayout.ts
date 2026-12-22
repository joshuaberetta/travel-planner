/* Where everything sits in the travel lines view, worked out from the plan
   alone (no drawing here, so it can be tested).

   The picture is a metro map laid along time. A place is a station with a
   lane of its own while anyone is there; a person is a line that rests on a
   place's lane for a stay and crosses to the next one. Two people in the
   same place at the same time are on the same lane, which is how their
   lines come to run together.

   An open decision is drawn like a branch in a tree of versions: each option
   leaves the owner's line after the last fixed stay before the stretch, runs
   on a lane of its own with its stops as stations, and joins the line again
   at the next fixed stay. A variant leaves the option it was copied from. */
import { DAY, utc } from "../lib/time";
import type { Feed, FeedStay } from "../types";
import type { FeedDecision, Option } from "./DecideTypes";
import { list, monthName, msg, statusWord, t, tn } from "../../i18n";

/** A person resting at a place: part of a stay (all of it, unless a shorter trip interrupts). */
export interface Run {
  key: string; person: number; stay: FeedStay; place: string; name: string; lane: number;
  from: number; to: number;
  /** Among how many lines running together here, and which one this is. */
  slot: number; slots: number;
  /** The first run of its stay: where the station and its name go. */
  first: boolean;
  /** Someone else's stay at a place an option would stop at, at that time: drawn beside that branch. */
  beside?: Branch;
}
/** Travel from one run to the next. `gap` when there are days between with nothing planned. */
export interface Link { key: string; person: number; a: Run; b: Run; gap: boolean }
/** Two or more people in the same place at the same time. */
export interface Meet { key: string; lane: number; place: string; name: string; from: number; to: number; people: number[] }
export interface BranchStop { name: string; place: string; from: number; to: number; start: string; end: string }
/** Someone who would be there if this option were chosen. */
export interface Maybe { key: string; branch: Branch; run: Run; name: string; from: number; to: number }
export interface Branch {
  key: string; decision: FeedDecision; option: Option; lane: number; stops: BranchStop[];
  from: number; to: number;
  /** Where it leaves from: the lane of the stay before (or of the option it is a variant of). */
  enter: { lane: number; at: number; variant: boolean } | null;
  exit: { lane: number; at: number } | null;
}
/** An option that was set aside: a short stub off the line, kept so it can be brought back. */
export interface Stub { key: string; decision: FeedDecision; option: Option; lane: number; at: number; nth: number }
export interface Band { decision: FeedDecision; from: number; to: number; open: number }
export interface Layout {
  lanes: number; start: number; end: number;
  runs: Run[]; links: Link[]; meets: Meet[]; maybes: Maybe[]; branches: Branch[]; stubs: Stub[]; bands: Band[];
}

const PAD = 4 * DAY;  // room kept between different places on one lane
const AWAY = msg("Away");

export const placeKey = (s: FeedStay) =>
  s.place ? `${s.place.country}|${(s.place.city || s.place.name).toLowerCase()}` : `away|${s.person}`;
const placeName = (s: FeedStay) => (s.place ? s.place.city || s.place.name : AWAY);

interface Span { from: number; to: number }
const span = (s: FeedStay): Span => {
  const from = utc(s.start), to = utc(s.end);
  return { from, to: to > from ? to : from + DAY / 2 };
};

/** One person's stays as the line they travel: at any moment they are at the
    stay that began most recently, so a weekend away from a base leaves the
    base and comes back to it. */
export function itinerary(stays: FeedStay[]): { stay: FeedStay; from: number; to: number }[] {
  const spans = stays.map((stay) => ({ stay, ...span(stay) }));
  const cuts = [...new Set(spans.flatMap((s) => [s.from, s.to]))].sort((a, b) => a - b);
  const out: { stay: FeedStay; from: number; to: number }[] = [];
  for (let i = 0; i + 1 < cuts.length; i++) {
    const a = cuts[i], b = cuts[i + 1];
    const here = spans.filter((s) => s.from <= a && s.to >= b)
      .sort((x, y) => y.from - x.from || (x.to - x.from) - (y.to - y.from) || y.stay.id - x.stay.id)[0];
    if (!here) continue;
    const last = out[out.length - 1];
    if (last && last.stay === here.stay && last.to === a) last.to = b;
    else out.push({ stay: here.stay, from: a, to: b });
  }
  return out;
}

class Lanes {
  private taken: Span[][] = [];
  /** The first lane, from `first` on, where none of these spans meets one already there. */
  place(spans: Span[], avoid: number[] = [], first = 0): number {
    for (let lane = first; ; lane++) {
      if (avoid.includes(lane)) continue;
      const there = (this.taken[lane] ??= []);
      if (spans.every((s) => there.every((t) => s.to + PAD <= t.from || s.from >= t.to + PAD))) {
        there.push(...spans);
        return lane;
      }
    }
  }
  /** Keep a stretch of a lane clear. */
  reserve(lane: number, s: Span) { (this.taken[lane] ??= []).push(s); }
  get count() { return this.taken.length; }
}

export function layoutLines(feed: Feed, decisions: FeedDecision[] = [], me: number | null = null): Layout {
  const order = new Map(feed.people.map((p, i) => [p.id, i]));
  const mine = (id: number) => (me === null ? order.get(id) === 0 : id === me);
  const people = [...feed.people].sort((a, b) => Number(mine(b.id)) - Number(mine(a.id)));

  // Each person's line as runs, without lanes yet.
  const runs: Run[] = [];
  const byPerson = new Map<number, Run[]>();
  for (const p of people) {
    const seen = new Set<number>();
    const list = itinerary(feed.stays.filter((s) => s.person === p.id)).map((r, i): Run => {
      const first = !seen.has(r.stay.id);
      seen.add(r.stay.id);
      return {
        key: `${r.stay.id}-${i}`, person: p.id, stay: r.stay, place: placeKey(r.stay), name: placeName(r.stay),
        lane: 0, from: r.from, to: r.to, slot: 0, slots: 1, first,
      };
    });
    byPerson.set(p.id, list);
    runs.push(...list);
  }

  // Lanes: a place keeps one lane for everyone who is ever there. The
  // owner's places come first, so their line stays near the top.
  const lanes = new Lanes();
  const laneOf = new Map<string, number>();
  const assign = (list: Run[]) => {
    for (const r of [...list].sort((a, b) => a.from - b.from)) {
      if (r.beside || laneOf.has(r.place)) continue;
      const spans = runs.filter((o) => o.place === r.place && !o.beside).map((o) => ({ from: o.from, to: o.to }));
      laneOf.set(r.place, lanes.place(spans));
    }
  };
  const own = people.filter((p) => mine(p.id)).flatMap((p) => byPerson.get(p.id) ?? []);
  assign(own);

  // Options, next to the owner's line: a lane each for the ones still open.
  const branches: Branch[] = [];
  const stubs: Stub[] = [];
  const bands: Band[] = [];
  const maybes: Maybe[] = [];
  const stayRuns = new Map<number, Run[]>();
  for (const r of runs) stayRuns.set(r.stay.id, [...(stayRuns.get(r.stay.id) ?? []), r]);
  for (const d of decisions) {
    if (!feed.people.some((p) => p.id === d.person)) continue;  // the owner is filtered away
    const from = utc(d.start), to = utc(d.end);
    const before = d.before !== null ? stayRuns.get(d.before)?.at(-1) : undefined;
    const after = d.after !== null ? stayRuns.get(d.after)?.[0] : undefined;
    const open = d.options.filter((o) => o.status === "open" && o.stops.length);
    if (d.status === "open" && open.length) bands.push({ decision: d, from, to, open: open.length });
    const made = new Map<number, Branch>();
    const trunk = [before, after].filter((r): r is Run => !!r).map((r) => laneOf.get(r.place)!);
    // Nobody else's stay may sit on the owner's line while it is away on its branches.
    if (open.length) for (const lane of new Set(trunk)) lanes.reserve(lane, { from: (before?.to ?? from) + PAD, to: (after?.from ?? to) - PAD });
    // Each option, then the variants made from it, so a variant sits next to its original.
    const roots = open.filter((o) => !o.based_on || !open.some((x) => x.id === o.based_on!.id));
    const ordered = roots.flatMap((o) => [o, ...open.filter((v) => v.based_on?.id === o.id && !roots.includes(v))]);
    for (const option of ordered) {
      const stops = option.stops.map((s) => ({
        name: s.place.city || s.place.name, place: `${s.place.country}|${(s.place.city || s.place.name).toLowerCase()}`,
        from: utc(s.start), to: utc(s.end), start: s.start, end: s.end,
      }));
      const first = Math.min(from, stops[0].from), last = Math.max(to, stops[stops.length - 1].to);
      const lane = lanes.place([{ from: first, to: last }], trunk, 1);
      const parent = option.based_on ? made.get(option.based_on.id) : undefined;
      const branch: Branch = {
        key: `${d.code}-${option.id}`, decision: d, option, lane, stops, from: stops[0].from, to: stops[stops.length - 1].to,
        enter: parent ? { lane: parent.lane, at: parent.from + Math.min(3 * DAY, (parent.to - parent.from) / 6), variant: true }
          : before ? { lane: -1, at: before.to, variant: false } : null,
        exit: after ? { lane: -1, at: after.from } : null,
      };
      made.set(option.id, branch);
      branches.push(branch);
      for (const stop of stops) {
        for (const r of runs) {
          if (r.person === d.person || r.beside || r.place !== stop.place) continue;
          const a = Math.max(r.from, stop.from), z = Math.min(r.to, stop.to);
          if (z - a < DAY) continue;
          r.beside = branch;
          maybes.push({ key: `${branch.key}-${r.key}`, branch, run: r, name: stop.name, from: a, to: z });
        }
      }
    }
    d.options.filter((o) => o.status === "aside").forEach((option, nth) => {
      stubs.push({ key: `${d.code}-${option.id}`, decision: d, option, lane: -1, at: before ? before.to : from, nth });
    });
  }

  assign(runs);
  for (const r of runs) r.lane = r.beside ? r.beside.lane : laneOf.get(r.place)!;
  const trunkLane = (stayId: number | null, end: "first" | "last") => {
    const list = stayId !== null ? stayRuns.get(stayId) : undefined;
    return list?.length ? (end === "last" ? list[list.length - 1] : list[0]).lane : null;
  };
  for (const b of branches) {
    if (b.enter && !b.enter.variant) b.enter.lane = trunkLane(b.decision.before, "last") ?? b.lane;
    if (b.exit) b.exit.lane = trunkLane(b.decision.after, "first") ?? b.lane;
  }
  for (const s of stubs) s.lane = trunkLane(s.decision.before, "last") ?? 0;

  // Lines that run together, and where they meet.
  const meets: Meet[] = [];
  const byPlace = new Map<string, Run[]>();
  for (const r of runs) byPlace.set(r.place, [...(byPlace.get(r.place) ?? []), r]);
  for (let [place, list] of byPlace) {  // eslint-disable-line prefer-const
    if (place.startsWith("away|")) continue;
    list = list.filter((r) => !r.beside);
    for (const r of list) {
      const together = list.filter((o) => o.from < r.to && o.to > r.from);
      const who = [...new Set(together.map((o) => o.person))].sort((a, b) => order.get(a)! - order.get(b)!);
      r.slots = who.length;
      r.slot = who.indexOf(r.person);
    }
    const found: Meet[] = [];
    for (let i = 0; i < list.length; i++) {
      for (let j = i + 1; j < list.length; j++) {
        const a = list[i], b = list[j];
        if (a.person === b.person) continue;
        const from = Math.max(a.from, b.from), to = Math.min(a.to, b.to);
        if (from >= to) continue;
        const same = found.find((m) => m.from < to && m.to > from);
        if (same) {
          same.from = Math.min(same.from, from);
          same.to = Math.max(same.to, to);
          same.people = [...new Set([...same.people, a.person, b.person])];
        } else found.push({ key: `${place}-${from}`, lane: a.lane, place, name: a.name, from, to, people: [a.person, b.person] });
      }
    }
    meets.push(...found);
  }

  const links: Link[] = [];
  for (const list of byPersonSorted(byPerson)) {
    for (let i = 0; i + 1 < list.length; i++) {
      const a = list[i], b = list[i + 1];
      links.push({ key: `${a.key}>${b.key}`, person: a.person, a, b, gap: b.from - a.to > 3 * DAY });
    }
  }

  const times = [...runs.flatMap((r) => [r.from, r.to]), ...branches.flatMap((b) => [b.from, b.to]), ...bands.flatMap((b) => [b.from, b.to])];
  return {
    lanes: Math.max(1, lanes.count), runs, links, meets, maybes, branches, stubs, bands,
    start: times.length ? Math.min(...times) : 0, end: times.length ? Math.max(...times) : 0,
  };
}

function byPersonSorted(map: Map<number, Run[]>): Run[][] {
  return [...map.values()].map((list) => [...list].sort((a, b) => a.from - b.from));
}

const day = (ms: number) => { const d = new Date(ms); return `${d.getUTCDate()} ${monthName(d.getUTCMonth())}`; };
export const span_ = (from: number, to: number) => {
  const a = new Date(from), b = new Date(to);
  return a.getUTCMonth() === b.getUTCMonth() && a.getUTCFullYear() === b.getUTCFullYear()
    ? `${a.getUTCDate()}–${day(to)}` : `${day(from)} – ${day(to)}`;
};

/** The same picture as sentences, for a screen reader or anyone who prefers a list. */
export function describe(feed: Feed, layout: Layout): { person: string; lines: string[] }[] {
  const name = new Map(feed.people.map((p) => [p.id, p.name]));
  return feed.people.map((p) => {
    const items: { at: number; text: string }[] = [];
    for (const s of feed.stays.filter((x) => x.person === p.id)) {
      const where = s.place ? s.place.city || s.place.name : t(AWAY);
      const status = s.status && s.status !== "confirmed" ? ` (${statusWord(s.status)})` : "";
      const met = layout.meets.filter((m) => s.place && m.place === placeKey(s) && m.people.includes(p.id) && m.from < utc(s.end) + DAY && m.to > utc(s.start))
        .map((m) => t("meets {people} in {place} {dates}", { people: list(m.people.filter((x) => x !== p.id).map((x) => name.get(x)!)), place: m.name, dates: span_(m.from, m.to) }));
      items.push({ at: utc(s.start), text: [`${where}, ${s.dates_label}${status}`, ...met].join("; ") });
    }
    for (const b of layout.bands.filter((x) => x.decision.person === p.id)) {
      const titles = layout.branches.filter((x) => x.decision === b.decision).map((x) => {
        const there = layout.maybes.filter((m) => m.branch === x).map((m) => t("{who} would be in {place} {dates}", { who: name.get(m.run.person), place: m.name, dates: span_(m.from, m.to) }));
        return there.length ? `${x.option.title}: ${there.join(", ")}` : x.option.title;
      });
      items.push({ at: b.from, text: tn("Undecided, {dates}: {n} option ({titles})", "Undecided, {dates}: {n} options ({titles})", titles.length, { dates: b.decision.dates, titles: titles.join("; ") }) });
    }
    return { person: p.name, lines: items.sort((a, b) => a.at - b.at).map((i) => i.text) };
  });
}
