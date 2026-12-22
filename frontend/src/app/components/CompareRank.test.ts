import { expect, test } from "vitest";
import { rank } from "./CompareRank";

const P = [
  { id: 1, label: "No car", weight: "must" as const },
  { id: 2, label: "Hiking", weight: "important" as const },
  { id: 3, label: "Food", weight: "nice" as const },
];

test("a weak must-have ranks below whatever else it scores", () => {
  const rows = rank(P, { 10: { 1: "weak", 2: "strong", 3: "strong" }, 20: { 1: "fine", 2: "fine", 3: "weak" } });
  expect(rows.map((r) => [r.option, r.verdict])).toEqual([[20, "Fits best"], [10, "Breaks a must-have"]]);
});

test("unknown never counts as good", () => {
  const rows = rank(P, { 10: { 2: "strong" }, 20: { 1: "fine", 2: "fine", 3: "fine" } });
  expect(rows.map((r) => r.option)).toEqual([20, 10]);
  expect(rows[1].verdict).toBe("One catch");
  expect(rows[1].unknown).toEqual(["No car", "Food"]);
});

test("changing a weight changes the order", () => {
  const ratings = { 10: { 1: "strong" as const, 2: "weak" as const, 3: "strong" as const }, 20: { 1: "fine" as const, 2: "strong" as const } };
  expect(rank(P, ratings)[0].option).toBe(10);
  const hikingFirst = [{ ...P[0], weight: "nice" as const }, { ...P[1], weight: "must" as const }, P[2]];
  const rows = rank(hikingFirst, ratings);
  expect(rows[0].option).toBe(20);
  expect(rows[1].verdict).toBe("Breaks a must-have");
});

test("skipped priorities and unrated options", () => {
  expect(rank([{ id: 1, label: "No car", weight: "skip" }], { 10: { 1: "weak" } })[0].breaks).toEqual([]);
  expect(rank(P, { 10: {} })[0].verdict).toBe("Not rated yet");
});

test("verdicts are words, never a score", () => {
  for (const r of rank(P, { 10: { 1: "strong" }, 20: { 1: "weak" } })) expect(r.verdict).not.toMatch(/\d+\s*(\/|%|points)/);
});
