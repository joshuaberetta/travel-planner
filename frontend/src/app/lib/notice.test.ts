// @vitest-environment jsdom
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { firstTime, wrote } from "./notice";

beforeEach(() => { localStorage.clear(); vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

test("once a day, for each person", () => {
  vi.setSystemTime(new Date(2027, 0, 2, 9));
  expect(firstTime(1)).toBe(true);
  expect([wrote(1), wrote(1), firstTime(1)]).toEqual([true, false, false]);
  expect([firstTime(2), wrote(2)]).toEqual([true, true]);
  vi.setSystemTime(new Date(2027, 0, 2, 23, 59));
  expect(wrote(1)).toBe(false);
  vi.setSystemTime(new Date(2027, 0, 3, 0, 1));
  expect([wrote(1), wrote(1)]).toEqual([true, false]);
});
