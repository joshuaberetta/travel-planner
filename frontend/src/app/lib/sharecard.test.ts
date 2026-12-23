import { describe, expect, it } from "vitest";
import { fitList, mapView } from "./sharecard";
import { HEIGHT, WIDTH } from "./world";

const width = (s: string) => s.length;  // one unit a letter
const more = (n: number) => `and ${n} more`;

describe("fitList", () => {
  it("puts everything on the lines when it fits", () => {
    expect(fitList(["Peru", "Chile", "Japan"], 2, 14, width, more)).toEqual(["Peru · Chile", "Japan"]);
  });
  it("says how many are left over, inside the width", () => {
    const lines = fitList(["Peru", "Chile", "Japan", "Kenya", "Nepal", "Italy"], 2, 24, width, more);
    expect(lines).toHaveLength(2);
    expect(lines[1]).toMatch(/and \d more$/);
    expect(lines.every((l) => l.length <= 24)).toBe(true);
    const named = lines.join(" · ").split(" · ").filter((s) => !s.startsWith("and ")).length;
    expect(named + Number(lines[1].match(/and (\d)/)![1])).toBe(6);
  });
  it("is empty for no names", () => {
    expect(fitList([], 3, 20, width, more)).toEqual([]);
  });
});

describe("mapView", () => {
  it("shows the whole world when nothing is filled in", () => {
    const v = mapView([], 900, 700);
    expect(v.scale).toBeCloseTo(900 / WIDTH);
    expect(v.height).toBeCloseTo(HEIGHT * v.scale);
  });
  it("moves in on a small area without leaving the world", () => {
    const v = mapView([[480, 150], [520, 180]], 900, 700);
    expect(v.scale).toBeGreaterThan(900 / WIDTH);
    expect(v.x).toBeLessThanOrEqual(0);
    expect(v.x).toBeGreaterThanOrEqual(900 - WIDTH * v.scale);
    expect(v.y).toBeLessThanOrEqual(0);
    expect(v.height).toBeLessThanOrEqual(700);
  });
});
