import { describe, expect, it } from "vitest";
import { DAY, axis, clampView, iso, lanes, utc, zoomView } from "./time";

describe("time", () => {
  it("reads and writes days without a time zone", () => {
    expect(iso(utc("2027-03-28"))).toBe("2027-03-28");
    expect(utc("2027-03-29") - utc("2027-03-28")).toBe(DAY);
  });

  it("keeps the date under the pointer when zooming", () => {
    const v = { start: utc("2027-01-01"), end: utc("2027-05-01") };
    const z = zoomView(v, 0.5, 0.25);
    expect(z.start + (z.end - z.start) * 0.25).toBe(v.start + (v.end - v.start) * 0.25);
    expect(z.end - z.start).toBe((v.end - v.start) / 2);
  });

  it("won't zoom in past a week or out past three years", () => {
    const tiny = clampView({ start: 0, end: DAY });
    expect(tiny.end - tiny.start).toBe(7 * DAY);
    const huge = zoomView({ start: 0, end: 900 * DAY }, 10);
    expect(huge.end - huge.start).toBe(3 * 366 * DAY);
  });

  it("labels months under years when zoomed out, days under months when in", () => {
    const year = axis({ start: utc("2027-01-01"), end: utc("2027-12-31") }, 1000);
    expect(year.unit).toBe("month");
    expect(year.minor.map((t) => t.label).slice(0, 3)).toEqual(["Jan", "Feb", "Mar"]);
    expect(year.major[0].label).toBe("2027");
    const fortnight = axis({ start: utc("2027-03-01"), end: utc("2027-03-15") }, 1000);
    expect(fortnight.unit).toBe("day");
    expect(fortnight.major[0].label).toBe("Mar 2027");
  });

  it("starts weeks on a Monday", () => {
    const weeks = axis({ start: utc("2027-03-03"), end: utc("2027-05-30") }, 1000);
    expect(weeks.unit).toBe("week");
    expect(new Date(weeks.minor[0].at).getUTCDay()).toBe(1);
  });

  it("stacks spans that touch and reuses a row once it is free", () => {
    const spans = [{ s: 0, e: 10 }, { s: 5, e: 15 }, { s: 10, e: 20 }, { s: 30, e: 40 }];
    const rows = lanes(spans, (x) => x.s, (x) => x.e);
    expect(spans.map((x) => rows.get(x))).toEqual([0, 1, 0, 0]);
  });
});
