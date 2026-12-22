import { expect, test } from "vitest";
import { DAY, utc } from "../lib/time";
import type { Feed, FeedStay } from "../types";
import type { FeedDecision, Option } from "./DecideTypes";
import { describe as describeLines, itinerary, layoutLines } from "./LinesLayout";

const place = (name: string, country: string) => ({ name, city: name, country, lat: 0, lng: 0 });
let n = 0;
const stay = (person: number, name: string, country: string, start: string, end: string): FeedStay => ({
  id: ++n, person, level: "details", start, end, end_exclusive: end, date_precision: "exact", dates_label: `${start} to ${end}`,
  title: name, place: place(name, country), category: "personal", status: "confirmed", url: `/stays/${n}/`, editable: true,
} as FeedStay);
const people = [{ id: 1, name: "Maya", colour: "#00f" }, { id: 2, name: "Tomas", colour: "#f0f" }];
const feed = (stays: FeedStay[]): Feed => ({ people, stays, events: [] } as Feed);
const option = (id: number, title: string, stops: [string, string, string, string][], more: Partial<Option> = {}): Option => ({
  id, title, notes: "", status: "open", reason: "", cost: null, based_on: null, edit: "",
  stops: stops.map(([name, country, start, end], i) => ({ id: id * 10 + i, place: place(name, country), nights: 1, given_nights: 1, pinned: false, start, end, dates: "" })),
  ...more,
});
const decision = (before: FeedStay, after: FeedStay, options: Option[], more: Partial<FeedDecision> = {}): FeedDecision => ({
  code: "abc", title: "Where?", status: "open", status_label: "Open", start: "2027-08-04", end: "2027-09-27", dates: "4 Aug – 27 Sep", nights: null,
  budget: null, currency: "EUR", max_flight_hours: null, notes: "", url: "/decide/abc/", person: 1, before: before.id, after: after.id, options, ...more,
});

test("a weekend away leaves the base and comes back to it", () => {
  const base = stay(1, "Tbilisi", "GE", "2027-04-15", "2027-07-31");
  const away = stay(1, "Athens", "GR", "2027-05-30", "2027-06-05");
  expect(itinerary([base, away]).map((r) => r.stay.title)).toEqual(["Tbilisi", "Athens", "Tbilisi"]);
  const l = layoutLines(feed([base, away]), [], 1);
  expect(l.runs.filter((r) => r.first).length).toBe(2);
  expect(l.runs[0].lane).toBe(l.runs[2].lane);
  expect(l.runs[1].lane).not.toBe(l.runs[0].lane);
});

test("two people in one place at one time run together and meet", () => {
  const a = stay(1, "Lisbon", "PT", "2027-01-08", "2027-02-12");
  const b = stay(2, "Lisbon", "PT", "2027-01-28", "2027-02-06");
  const c = stay(2, "London", "GB", "2027-01-03", "2027-01-20");
  const l = layoutLines(feed([a, b, c]), [], 1);
  const [ra, rb, rc] = [a, b, c].map((s) => l.runs.find((r) => r.stay === s)!);
  expect(ra.lane).toBe(rb.lane);
  expect(rc.lane).not.toBe(ra.lane);
  expect([ra.slots, ra.slot, rb.slot]).toEqual([2, 0, 1]);
  expect(l.meets).toHaveLength(1);
  expect(l.meets[0]).toMatchObject({ name: "Lisbon", from: utc("2027-01-28"), to: utc("2027-02-06"), people: [1, 2] });
  expect(describeLines(feed([a, b, c]), l)[0].lines[0]).toContain("meets Tomas in Lisbon 28 Jan – 6 Feb");
});

test("different places never share a lane at the same time", () => {
  const stays = [
    stay(1, "Lisbon", "PT", "2027-01-01", "2027-02-01"), stay(2, "London", "GB", "2027-01-10", "2027-01-20"),
    stay(1, "Porto", "PT", "2027-02-01", "2027-02-10"), stay(2, "Rome", "IT", "2027-02-03", "2027-03-01"),
  ];
  const l = layoutLines(feed(stays), [], 1);
  for (const a of l.runs) for (const b of l.runs) {
    if (a === b || a.place === b.place || a.lane !== b.lane) continue;
    expect(a.to <= b.from || b.to <= a.from).toBe(true);
  }
  expect(l.runs.find((r) => r.name === "Lisbon")!.lane).toBe(0);  // the owner's line starts at the top
});

test("options branch off the owner's line and join it again", () => {
  const before = stay(1, "Tbilisi", "GE", "2027-04-15", "2027-07-31");
  const after = stay(1, "Tokyo", "JP", "2027-10-01", "2027-10-31");
  const valencia = stay(2, "Valencia", "ES", "2027-08-12", "2027-08-24");
  const italy = option(1, "Italy", [["Bologna", "IT", "2027-08-04", "2027-08-24"], ["Turin", "IT", "2027-08-24", "2027-09-25"]]);
  const spain = option(2, "Spain", [["Valencia", "ES", "2027-08-04", "2027-08-26"], ["Granada", "ES", "2027-08-26", "2027-09-25"]]);
  const variant = option(3, "Italy, Turin first", [["Turin", "IT", "2027-08-04", "2027-09-25"]], { based_on: { id: 1, title: "Italy" } });
  const aside = option(4, "Colombia", [["Bogotá", "CO", "2027-08-04", "2027-09-25"]], { status: "aside" });
  const d = decision(before, after, [italy, spain, variant, aside]);
  const l = layoutLines(feed([before, after, valencia]), [d], 1);

  expect(l.bands).toHaveLength(1);
  expect(l.bands[0].open).toBe(3);
  expect(l.branches.map((b) => b.option.title)).toEqual(["Italy", "Italy, Turin first", "Spain"]);  // a variant next to its original
  const lanes = l.branches.map((b) => b.lane);
  expect(new Set(lanes).size).toBe(3);
  const trunk = l.runs.find((r) => r.stay === before)!.lane;
  expect(lanes).not.toContain(trunk);
  const [it, v, es] = l.branches;
  expect(it.enter).toEqual({ lane: trunk, at: utc("2027-07-31"), variant: false });
  expect(it.exit).toEqual({ lane: l.runs.find((r) => r.stay === after)!.lane, at: utc("2027-10-01") });
  expect(v.enter).toMatchObject({ lane: it.lane, variant: true });
  expect(v.enter!.at).toBeGreaterThan(it.from);
  expect(v.enter!.at).toBeLessThanOrEqual(it.from + 3 * DAY);

  // Tomas in Valencia is drawn beside the option that would meet him, and never on the owner's line.
  const his = l.runs.find((r) => r.stay === valencia)!;
  expect(his.beside).toBe(es);
  expect(his.lane).toBe(es.lane);
  expect(l.maybes).toHaveLength(1);
  expect(l.maybes[0]).toMatchObject({ name: "Valencia", from: utc("2027-08-12"), to: utc("2027-08-24") });
  expect(l.meets).toHaveLength(0);  // not a meeting until it is chosen

  // Set aside: a stub at the stay before, not a lane.
  expect(l.stubs.map((s) => [s.option.title, s.lane, s.at])).toEqual([["Colombia", trunk, utc("2027-07-31")]]);
  const text = describeLines(feed([before, after, valencia]), l)[0].lines.join("\n");
  expect(text).toContain("Undecided, 4 Aug – 27 Sep: 3 options");
  expect(text).toContain("Spain: Tomas would be in Valencia 12–24 Aug");
});

test("nobody else's stay lands on the owner's line during an undecided stretch", () => {
  const before = stay(1, "Tbilisi", "GE", "2027-04-15", "2027-07-31");
  const after = stay(1, "Tokyo", "JP", "2027-10-01", "2027-10-31");
  const other = stay(2, "Cairo", "EG", "2027-08-10", "2027-08-20");
  const d = decision(before, after, [option(1, "Italy", [["Bologna", "IT", "2027-08-04", "2027-09-25"]])]);
  const l = layoutLines(feed([before, after, other]), [d], 1);
  const lane = (s: FeedStay) => l.runs.find((r) => r.stay === s)!.lane;
  expect(lane(other)).not.toBe(lane(before));
  expect(lane(other)).not.toBe(l.branches[0].lane);
});

test("a decided or filtered-away decision draws no branches", () => {
  const before = stay(1, "Tbilisi", "GE", "2027-04-15", "2027-07-31");
  const after = stay(1, "Tokyo", "JP", "2027-10-01", "2027-10-31");
  const chosen = option(1, "Italy", [["Bologna", "IT", "2027-08-04", "2027-09-25"]], { status: "chosen" });
  const aside = option(2, "Spain", [["Madrid", "ES", "2027-08-04", "2027-09-25"]], { status: "aside" });
  const d = decision(before, after, [chosen, aside], { status: "decided" });
  const l = layoutLines(feed([before, after]), [d], 1);
  expect([l.branches.length, l.bands.length, l.stubs.length]).toEqual([0, 0, 1]);
  const others = { ...feed([]), people: [people[1]] } as Feed;
  expect(layoutLines(others, [decision(before, after, [option(1, "Italy", [["Bologna", "IT", "2027-08-04", "2027-09-25"]])])], 1).branches).toEqual([]);
});

test("nothing planned is an empty picture, not an error", () => {
  const l = layoutLines(feed([]), [], 1);
  expect([l.runs.length, l.lanes]).toEqual([0, 1]);
});
