import { describe, expect, it } from "vitest";
import type { FeedEvent, FeedStay } from "../types";
import { DAY, utc } from "../lib/time";
import { bunches, countMarks, firstNamed, initialView, meetLabel, meetings, nights, titledMarks } from "./Journey";

const stay = (id: number, person: number, start: string, end: string, lat: number, lng: number, overlap = true): FeedStay => ({
  id, person, level: "full", start, end, end_exclusive: end, date_precision: "exact", dates_label: "", title: "", category: "personal",
  status: "confirmed", url: null, editable: false, overlap, place: { name: "P", city: "Lisbon", country: "PT", lat, lng },
});

describe("timeline", () => {
  it("leaves the name off a month whose last days are too short for it", () => {
    const months = [utc("2026-12-01"), utc("2027-01-01"), utc("2027-02-01")];
    const from = (day: string, px: number) => (ms: number) => Math.max(0, ((ms - utc(day)) / DAY) * px);
    expect(firstNamed(months, from("2026-12-29", 6))).toBe(1);
    expect(firstNamed(months, from("2026-12-15", 6))).toBe(0);
    expect(firstNamed(months.slice(0, 1), from("2026-12-29", 6))).toBe(0);
  });

  it("counts nights", () => {
    expect(nights({ start: "2027-01-08", end: "2027-02-12" })).toBe(35);
    expect(nights({ start: "2027-03-01", end: "2027-03-01" })).toBe(0);
  });

  it("finds when two people are in the same place", () => {
    const found = meetings([
      stay(1, 1, "2027-01-08", "2027-02-12", 38.72, -9.14),
      stay(2, 2, "2027-01-28", "2027-02-06", 38.7, -9.2),
      stay(3, 3, "2027-01-28", "2027-02-06", 52.5, 13.4),            // same dates, another city
      stay(4, 2, "2027-03-01", "2027-03-05", 38.72, -9.14),          // same city, other dates
      stay(5, 1, "2027-01-10", "2027-01-12", 38.72, -9.14),          // the same person twice
      stay(6, 3, "2027-01-28", "2027-02-06", 38.72, -9.14, false),   // not marked as an overlap
    ]);
    expect(found.map((m) => [m.a, m.b, m.place])).toEqual([[1, 2, "Lisbon"]]);
    expect(new Date(found[0].start).toISOString().slice(0, 10)).toBe("2027-01-28");
  });

  it("groups marks that would sit on top of each other", () => {
    // A van and a flight on one day, then something three weeks on.
    const at = [100, 104, 330, 331, 345, 500];
    expect(bunches(at, (n) => n).map((b) => b.length)).toEqual([2, 3, 1]);
    expect(bunches([500, 100], (n) => n)).toEqual([[100], [500]]);
  });
});

describe("marks under a person's stays", () => {
  const mark = (id: number, day: number, title: string, more: object = {}) => ({
    id, person: 1, stay: 1, title, start: `2027-01-${String(day).padStart(2, "0")}`, end: "", end_exclusive: "", date_precision: "exact",
    dates_label: "", category: "personal", status: "confirmed", url: null, place: null, ...more,
  }) as FeedEvent;
  const at = (px: number) => (e: FeedEvent) => +e.start.slice(8) * px;

  it("keeps every title when two rows hold them", () => {
    const marks = titledMarks([mark(1, 1, "Dinner"), mark(2, 1, "Talk")], at(10));
    expect(marks.map((m) => [m.row, m.said])).toEqual([[0, "Dinner"], [1, "Talk"]]);
  });

  it("never takes more than two rows, and loses nothing", () => {
    const events = Array.from({ length: 15 }, (_, i) => mark(i + 1, i + 1, `A thing to go to ${i + 1}`));
    const marks = titledMarks(events, at(20));
    expect(Math.max(...marks.map((m) => m.row))).toBe(1);
    expect(marks.flatMap((m) => m.events.map((e) => e.id)).sort((a, b) => a - b)).toEqual(events.map((e) => e.id));
    // No two in a row touch.
    for (const row of [0, 1]) {
      const line = marks.filter((m) => m.row === row).sort((a, b) => a.x - b.x);
      for (let i = 1; i < line.length; i++) expect(line[i].x - line[i - 1].x).toBeGreaterThan(80);
    }
  });

  it("folds checking in and out before a flight", () => {
    const day = [mark(1, 5, "Check in: Sample Hotel 15:00", { booking: true, handover: true }), mark(2, 5, "Old town walk"), mark(3, 5, "LIS to OPO 09:00", { booking: true })];
    const marks = titledMarks(day, at(10));
    expect(marks.map((m) => [m.row, m.said])).toEqual([[0, "LIS to OPO 09:00"], [1, "+2 more"]]);
  });

  it("is one count a stay when far out", () => {
    const events = [mark(1, 1, "a"), mark(2, 3, "b"), mark(3, 20, "c", { stay: 2 })];
    expect(countMarks(events, [], at(10), 2, true).map((m) => m.said)).toEqual(["2 things", "1 thing"]);
    expect(countMarks(events, [], at(10), 1, false).map((m) => m.said)).toEqual(["+2", "+1"]);
    // Too close for a count each: the next stay's join the one before.
    expect(countMarks(events, [], at(1), 1, false).map((m) => m.said)).toEqual(["+3"]);
  });
});

describe("where the timeline opens", () => {
  const today = "2027-03-01";
  const one = (start: string, end: string) => ({ stays: [stay(1, 1, start, end, 0, 0)], events: [] });
  it("runs from a week ago to about four months ahead", () => {
    const view = initialView(one("2027-02-01", "2027-03-09"), today);
    expect([(utc(today) - view.start) / DAY, (view.end - utc(today)) / DAY]).toEqual([7, 120]);
  });
  it("goes to the first plan when it is later than that, and to the dates asked for", () => {
    expect(initialView(one("2027-10-01", "2027-10-09"), today).start).toBe(utc("2027-09-24"));
    const asked = initialView(one("2027-10-01", "2027-10-09"), today, "2026-01-01", "2026-12-31");
    expect(asked.start).toBeLessThan(utc("2026-01-01"));
    expect(asked.end).toBeGreaterThan(utc("2026-12-31"));
  });
});

describe("the label of days with a friend", () => {
  const heads = [{ top: 100, text: 58 }, { top: 400, text: 40 }];
  it("hangs on the lower edge where it covers no name", () => {
    expect(meetLabel(150, 300, heads, false)).toBe("bottom");
  });
  it("moves to the upper edge, or stays away, rather than cover one", () => {
    expect(meetLabel(250, 410, heads, false)).toBe("top");
    expect(meetLabel(110, 410, heads, false)).toBeNull();
    expect(meetLabel(110, 300, heads, true)).toBeNull();
  });
});
