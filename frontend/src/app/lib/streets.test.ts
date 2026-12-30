import { describe, expect, it, vi } from "vitest";
import { fan, middle, reach, settled, together } from "./groups";
import { arcPath, arcPoint, flat, scaleOf, unflat, zoomOf } from "./world";

vi.mock("maplibre-gl", () => ({ Map: class {}, setWorkerUrl: () => {} }));

describe("the flat map", () => {
  it("lines up with street maps", () => {
    // Null Island is in the middle, and zoom 0 is a world 512 px wide.
    expect(flat([0, 0])).toEqual([500, 500]);
    expect(zoomOf(0.512)).toBeCloseTo(0);
    expect(zoomOf(scaleOf(15))).toBeCloseTo(15);
  });
  it("finds a place again to within a step", () => {
    const [lng, lat] = unflat(flat([-9.13941, 38.71392]));
    expect(lng).toBeCloseTo(-9.13941, 6);
    expect(lat).toBeCloseTo(38.71392, 6);
  });
  it("keeps the poles on it", () => {
    expect(Number.isFinite(flat([0, -90])[1])).toBe(true);
  });
  it("starts and ends an arc at its places", () => {
    const a: [number, number] = [2, 48], b: [number, number] = [12, 41];
    expect(arcPoint(a, b, 0)).toEqual(flat(a));
    expect(arcPath(a, b).startsWith("M")).toBe(true);
  });
});

describe("pins that cover each other", () => {
  const dot = (key: string, sx: number, sy = 0) => ({ key, r: 7, sx, sy });
  it("go together, and come apart closer in", () => {
    const far = [dot("a", 0), dot("b", 10), dot("c", 200)];
    expect(together(far).map((g) => g.map((d) => d.key))).toEqual([["a", "b"], ["c"]]);
    expect(together(far.map((d) => ({ ...d, sx: d.sx * 4 }))).length).toBe(3);
  });
  it("are grouped again until no number touches a pin", () => {
    // The number for a and b is drawn between them, over c, which neither of them touched.
    const near = [dot("a", 0), dot("b", 17), dot("c", 8.5, 20)];
    expect(together(near).length).toBe(2);
    expect(settled(near, 11).length).toBe(1);
    const many = Array.from({ length: 80 }, (_, i) => dot(`p${i}`, (i * 37) % 211, (i * 53) % 193));
    const drawn = settled(many, 11).map((these) => ({ r: these.length > 1 ? 11 : 7, at: middle(these) }));
    expect(drawn.length).toBeGreaterThan(1);
    drawn.forEach((a, i) => drawn.slice(i + 1).forEach((b) => {
      expect(Math.hypot(a.at[0] - b.at[0], a.at[1] - b.at[1])).toBeGreaterThanOrEqual(a.r + b.r);
    }));
  });
  it("never take a tap on another pin", () => {
    expect(reach([dot("a", 0), dot("b", 23), dot("c", 200)], () => 20)).toEqual([16, 16, 20]);
  });
  it("fan out clear of each other", () => {
    for (const n of [2, 5, 12]) {
      const spots = Array.from({ length: n }, (_, i) => fan(i, n));
      const gap = Math.hypot(spots[0][0] - spots[1][0], spots[0][1] - spots[1][1]);
      expect(gap).toBeGreaterThan(22);
    }
  });
});

describe("the streets' colours", () => {
  it("asks for the right square", async () => {
    const { tileAt } = await import("./streets");
    expect(tileAt([0.01, 0.01], 1)).toBe("/map-tiles/planet/latest/1/1/0.pbf");
    expect(tileAt([-9.1394, 38.7139], 16.4)).toBe("/map-tiles/planet/latest/14/7776/6278.pbf");
  });
  it("mixes two", async () => {
    const { blend, streetStyle } = await import("./streets");
    expect(blend("#000000", "#ffffff", 0.5)).toBe("#808080");
    const style = streetStyle(() => "#112233", "fr", "https://example.org");
    expect(JSON.stringify(style)).toContain("name:fr");
    // Only our own server is asked for anything.
    expect(JSON.stringify(style).match(/https?:\/\/[^/"]+/g)!.every((u) => u === "https://example.org")).toBe(true);
  });
});
