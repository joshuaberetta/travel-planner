import { describe, expect, it } from "vitest";
import type { PlansFeed } from "./DecideTypes";
import { asPeople, baseFor, chosen, company, countStays, finds, inOrder, type Kept, passes, readFilters, viewFeed, writeFilters } from "./plansview";
import { sayWho } from "./PeoplePicker";

const TODAY = "2027-03-01";
const HERE = { name: "P", city: "Tartu", country: "EE", lat: 58.38, lng: 26.72 };
const FAR = { name: "Q", city: "Riga", country: "LV", lat: 56.95, lng: 24.11 };
// As the server sends them: no mark for "you" on a person; the feed names you by id.
const person = (id: number, name: string) => ({ id, name, colour: "#888" });
const stay = (id: number, who: number, start: string, end: string, more: object = {}) => ({
  id, person: who, title: "", start, end, end_exclusive: end, date_precision: "exact", dates_label: "", category: "personal",
  status: "confirmed", url: null, editable: false, overlap: false, place: null, ...more,
});
const event = (id: number, who: number, inStay: number | null, day: string, more: object = {}) => ({
  id, person: who, stay: inStay, title: `Event ${id}`, start: day, end: day, end_exclusive: day, date_precision: "exact", dates_label: "",
  category: "personal", status: "confirmed", url: null, place: null, ...more,
});
const people = [person(1, "Me"), person(2, "Abel"), person(3, "Bea"), person(4, "Cato"), person(5, "Dina")];

/** The page as it opens at this address, with this default. */
function open(feed: PlansFeed, search = "", saved: Kept | null = null, page: "timeline" | "lines" = "timeline") {
  const base = baseFor(page, saved);
  const f = readFilters(search, base);
  const near = company(feed, f.ideas);
  const order = inOrder(feed.people, feed.me, near);
  const ids = chosen(f.people, order, near, feed.me);
  return { ...viewFeed(feed, f, ids, order), f, base, ids, order };
}
const ids = (rows: { id: number }[]) => rows.map((r) => r.id);

const feed = {
  today: TODAY, me: 1, people,
  stays: [
    stay(10, 1, "2027-02-20", "2027-03-10", { place: HERE }),                                          // where I am now
    stay(11, 1, "2027-05-01", "2027-05-09", { place: FAR, overlap: true }),
    stay(12, 1, "2027-06-01", "2027-06-09", { place: FAR, status: "idea" }),
    stay(13, 1, "2026-06-01", "2026-06-09", { place: FAR }),
    stay(14, 1, "2026-07-01", "2026-07-09", { place: FAR, status: "idea" }),                           // over, and only ever an idea
    stay(20, 3, "2027-05-04", "2027-05-20", { place: FAR, status: "tentative", overlap: true }),       // Bea crosses my May
    stay(21, 3, "2027-09-04", "2027-09-20", { place: HERE }),
    stay(22, 4, "2027-05-02", "2027-05-03", { place: { ...FAR, lat: 10, lng: 10 } }),                  // Cato: same dates, elsewhere
    stay(23, 5, "2027-04-01", "2027-04-08", { place: HERE, companions: [{ id: 1 }] }),                 // I come along with Dina
    stay(-(23 * 64), 1, "2027-04-01", "2027-04-08", { place: HERE, joint_of: 23 }),
  ],
  events: [
    event(1, 1, 10, "2027-02-22"), event(2, 1, 10, "2027-03-04"), event(3, 1, 12, "2027-06-02", { status: "idea" }),
    event(4, 1, 13, "2026-06-02"), event(-5, 1, null, "2027-02-21", { booking: true }), event(6, 3, 20, "2027-05-05", { status: "tentative" }),
  ],
} as unknown as PlansFeed;

describe("the standard view", () => {
  it("is only me, without ideas or what is over; the stay I'm in stays, less its finished events", () => {
    const { shown } = open(feed);
    expect(ids(shown.people)).toEqual([1]);
    expect(shown.people[0].is_me).toBe(true);
    expect(ids(shown.stays)).toEqual([10, 11, -(23 * 64)]);
    expect(ids(shown.events)).toEqual([2]);
  });

  it("says what is left out, each thing once", () => {
    // Past: two stays (one of them an idea), a finished event and a finished booking. The past stay's event goes with it.
    expect(open(feed).hidden).toEqual({ ideas: 1, past: 4, people: 4 });
    expect(open(feed, "?past=1").hidden).toEqual({ ideas: 2, past: 0, people: 4 });
    expect(open(feed, "?ideas=1").hidden).toEqual({ ideas: 0, past: 4, people: 4 });
    // An idea that is over shows only with both on.
    expect(ids(open(feed, "?past=1").shown.stays)).not.toContain(14);
    expect(ids(open(feed, "?past=1&ideas=1").shown.stays)).toContain(14);
  });

  it("counts a joint stay once, on however many lines", () => {
    const { shown } = open(feed, "?who=all");
    expect(shown.stays.filter((s) => s.id === 23 || s.joint_of === 23)).toHaveLength(2);
    expect(countStays(shown.stays)).toBe(shown.stays.length - 1);
    // And it still counts when only my line of it is there.
    expect(countStays(open(feed).shown.stays)).toBe(3);
  });

  it("is the people I'll be near on Lines, or only me with nobody near", () => {
    expect(ids(open(feed, "", null, "lines").shown.people)).toEqual([1, 5, 3]);
    const alone = { ...feed, stays: feed.stays.filter((s) => s.person === 1 && !s.joint_of) };
    expect([...open(alone, "", null, "lines").ids]).toEqual([1]);
  });
});

describe("the address, then the user's default, then the standard view", () => {
  const saved: Kept = { people: [3], ideas: true, past: false, category: [], status: ["confirmed", "tentative"] };

  it("starts at the default when the address says nothing", () => {
    const { f, shown } = open(feed, "", saved);
    expect(f).toMatchObject({ people: [3], ideas: true, status: ["confirmed", "tentative"] });
    expect(ids(shown.people)).toEqual([3]);
  });

  it("lets the address win, and goes back and forth", () => {
    for (const search of ["?who=me", "?who=all", "?who=near", "?person=2&person=4", "?ideas=0", "?past=1", "?status=any", "?status=idea", "?category=work", "?start=2026-01-01&q=riga"]) {
      const base = baseFor("timeline", saved);
      const f = readFilters(search, base);
      expect(writeFilters(f, base)).toBe(search);
      expect(readFilters(writeFilters(f, base), base)).toEqual(f);
    }
    expect(open(feed, "?who=all", saved).shown.people).toHaveLength(5);
    expect(writeFilters(readFilters("", baseFor("timeline", saved)), baseFor("timeline", saved))).toBe("");
  });

  it("drops someone who is gone, and with nobody left it is only me", () => {
    expect([...open(feed, "", { ...saved, people: [3, 99] }).ids]).toEqual([3]);
    expect([...open(feed, "", { ...saved, people: [99] }).ids]).toEqual([1]);
  });

  it("keeps what else the address says", () => {
    const base = baseFor("map");
    expect(writeFilters(readFilters("?decide=abc&past=1", base), base, "?decide=abc&ideas=1")).toBe("?decide=abc&past=1");
  });
});

describe("links from elsewhere", () => {
  it("shows me and whoever the overlaps are with, rough stays too", () => {
    const { shown, f } = open(feed, "?overlapping=on");
    expect(ids(shown.people)).toEqual([1, 3]);
    expect(ids(shown.stays)).toEqual([11, 20]);
    expect(writeFilters(f, baseFor("timeline"))).toBe("?overlapping=on");
    const rough = { ...feed, stays: feed.stays.map((s) => (s.id === 20 ? { ...s, status: "idea" as const } : s)) };
    expect(ids(open(rough, "?overlapping=on").shown.stays)).toEqual([11, 20]);
  });

  it("still reads an old bookmark for one person", () => {
    const { shown } = open(feed, "?person=3");
    expect(ids(shown.people)).toEqual([3]);
    expect(ids(shown.stays)).toEqual([20, 21]);
  });

  it("shows the past when the dates asked for are over", () => {
    expect(ids(open(feed, "?start=2026-05-01&end=2026-06-30").shown.stays)).toEqual([13]);
  });
});

describe("who I'll be near", () => {
  const names = (f: PlansFeed) => inOrder(f.people, f.me, company(f)).map((p) => p.name);

  it("puts whoever I am with next first, then who is near, then the rest by name", () => {
    const f = {
      ...feed, events: [],
      stays: [
        stay(10, 1, "2027-04-01", "2027-04-08"),
        stay(-641, 5, "2027-04-01", "2027-04-08", { joint_of: 10 }),   // Dina comes along in April
        stay(11, 4, "2027-03-10", "2027-03-14"),
        stay(-705, 1, "2027-03-10", "2027-03-14", { joint_of: 11 }),   // I come along with Cato in March
        stay(12, 3, "2027-04-02", "2027-04-05", { overlap: true }),    // Bea is near in April
        stay(13, 2, "2026-01-01", "2026-01-05", { overlap: true }),    // Abel: only in the past
      ],
    } as unknown as PlansFeed;
    expect(names(f)).toEqual(["Me", "Cato", "Dina", "Bea", "Abel"]);
    expect(names({ ...f, stays: [] })).toEqual(["Me", "Abel", "Bea", "Cato", "Dina"]);
  });

  it("reads who comes along from the stay itself, with no copied row and no overlap mark", () => {
    // As on a real account: the partner is named on my stay and has her own stay
    // entered too, so there is no copied row; nothing is marked as an overlap.
    const f = {
      today: TODAY, me: 1, events: [],
      people: [person(1, "Me"), person(2, "Abel"), person(3, "Bea"), person(4, "Tessa"), person(5, "Omar")],
      stays: [
        stay(10, 1, "2027-02-20", "2027-03-10", { place: HERE, companions: [{ id: 4, name: "Tessa" }] }),
        stay(11, 4, "2027-02-20", "2027-03-10", { place: HERE }),
        stay(12, 3, "2027-02-25", "2027-03-05", { place: FAR }),                                   // Bea: same dates, another city
        stay(13, 1, "2027-04-01", "2027-04-09", { place: FAR }),
        stay(14, 5, "2027-04-03", "2027-04-06", { place: { ...FAR, lat: 56.65, lng: 23.72 } }),    // Omar: near me in April
      ],
    } as unknown as PlansFeed;
    expect(names(f)).toEqual(["Me", "Tessa", "Omar", "Abel", "Bea"]);
    expect([...company(f).keys()].sort()).toEqual([4, 5]);
  });

  it("counts nobody as near for the sake of an idea while ideas are off", () => {
    const f = { ...feed, stays: feed.stays.map((s) => (s.id === 20 ? { ...s, status: "idea" as const } : s)) };
    expect([...company(f, false).keys()]).toEqual([5]);
    expect([...company(f, true).keys()].sort()).toEqual([3, 5]);
  });
});

describe("the button that says who", () => {
  const order = inOrder(people, 1, new Map());
  it("is a few words however many there are", () => {
    expect(sayWho(new Set([1]), order)).toBe("Only you");
    expect(sayWho(new Set([1, 3]), order)).toBe("You and Bea");
    expect(sayWho(new Set([1, 3, 4, 5]), order)).toBe("You + 3");
    expect(sayWho(new Set([3]), order)).toBe("Bea");
    expect(sayWho(new Set([1, 2, 3, 4, 5]), order)).toBe("Everyone (5)");
  });
  it("turns ticks into a group where one fits", () => {
    expect(asPeople([1], order, 1)).toBe("me");
    expect(asPeople([], order, 1)).toBe("me");
    expect(asPeople([5, 1, 2, 3, 4], order, 1)).toBe("everyone");
    expect(asPeople([4, 1], order, 1)).toEqual([1, 4]);
  });
});

describe("searching the plans", () => {
  it("finds every word, whatever the accents or case", () => {
    expect(finds("malaga summit", "Tech Summit Málaga ES")).toBe(true);
    expect(finds("malaga porto", "Tech Summit Málaga ES")).toBe(false);
    expect(finds("  ", "anything")).toBe(true);
  });
  it("is one more filter, kept in the address", () => {
    const base = baseFor("timeline");
    const f = readFilters("?q=lisbon&person=3", base);
    expect(f.q).toBe("lisbon");
    expect(writeFilters(f, base)).toBe("?person=3&q=lisbon");
    const one = { start: "2027-01-01", end: "2027-01-05" };
    expect(passes(f, { ...one, text: "Flat in Lisbon PT" })).toBe(true);
    expect(passes(f, { ...one, text: "Porto PT" })).toBe(false);
  });
});

describe("speed", () => {
  it("sifts 60 people and 500 stays well within a frame or two", () => {
    const many = Array.from({ length: 60 }, (_, i) => person(i + 1, `Person ${i + 1}`));
    const stays = Array.from({ length: 500 }, (_, i) => {
      const start = new Date(Date.UTC(2027, 0, 1 + ((i * 7) % 700))), end = new Date(+start + 6 * 86_400_000);
      return stay(i + 1, (i % 60) + 1, start.toISOString().slice(0, 10), end.toISOString().slice(0, 10), { place: i % 2 ? HERE : FAR });
    });
    const big = { today: TODAY, me: 1, people: many, stays, events: [] } as unknown as PlansFeed;
    open(big, "?who=all");
    const from = performance.now();
    for (let i = 0; i < 10; i++) open(big, "?who=all&ideas=1&past=1");
    expect((performance.now() - from) / 10).toBeLessThan(60);
  });
});
