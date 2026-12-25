import { describe, expect, it } from "vitest";
import { finds, passes, readFilters, writeFilters } from "./filters";

describe("searching the plans", () => {
  it("finds every word, whatever the accents or case", () => {
    expect(finds("malaga summit", "Tech Summit Málaga ES")).toBe(true);
    expect(finds("malaga porto", "Tech Summit Málaga ES")).toBe(false);
    expect(finds("  ", "anything")).toBe(true);
  });
  it("is one more filter, kept in the address", () => {
    const f = readFilters("?q=lisbon&person=3");
    expect(f.q).toBe("lisbon");
    expect(writeFilters(f)).toBe("?person=3&q=lisbon");
    const stay = { person: 3, start: "2027-01-01", end: "2027-01-05" };
    expect(passes(f, { ...stay, text: "Flat in Lisbon PT" })).toBe(true);
    expect(passes(f, { ...stay, text: "Porto PT" })).toBe(false);
  });
});
