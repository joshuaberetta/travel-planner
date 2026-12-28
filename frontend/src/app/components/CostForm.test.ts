import { expect, test } from "vitest";
import { readAmount } from "./CostForm";

test("an amount is read as the server reads it", () => {
  const cases: [string, number][] = [
    ["12,50", 12.5], ["12.50", 12.5], ["1,200", 1200], ["1.200", 1200], ["1 200", 1200],
    ["1.500,50", 1500.5], ["1,500.50", 1500.5], ["\u0661\u0662\u066b\u0665\u0660", 12.5], ["", 0], ["abc", 0],
  ];
  for (const [typed, meant] of cases) expect(readAmount(typed), typed).toBe(meant);
});
