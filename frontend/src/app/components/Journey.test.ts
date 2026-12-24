import { describe, expect, it } from "vitest";
import type { FeedStay } from "../types";
import { bunches, meetings, nights } from "./Journey";

const stay = (id: number, person: number, start: string, end: string, lat: number, lng: number, overlap = true): FeedStay => ({
  id, person, level: "full", start, end, end_exclusive: end, date_precision: "exact", dates_label: "", title: "", category: "personal",
  status: "confirmed", url: null, editable: false, overlap, place: { name: "P", city: "Lisbon", country: "PT", lat, lng },
});

describe("timeline", () => {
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
