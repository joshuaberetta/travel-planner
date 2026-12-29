import { expect, test } from "vitest";
import cases from "./amounts.json";
import { readAmount } from "./CostForm";

// The same list is read by travel/tests/test_amounts.py.
test("an amount is read as the server reads it", () => {
  for (const [typed, meant] of cases) expect(readAmount(typed ?? ""), typed ?? "").toBe(Number(meant ?? 0));
});
