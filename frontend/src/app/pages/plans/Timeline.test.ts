import { describe, expect, it } from "vitest";
import type { PlansFeed } from "@/components/DecideTypes";
import { nextWith } from "./Timeline";

const person = (id: number, name: string, is_me = false) => ({ id, name, colour: "#888", is_me });
const stay = (id: number, who: number, start: string, end: string, more: object = {}) => ({
  id, person: who, title: "", start, end, end_exclusive: end, date_precision: "exact", dates_label: "", category: "personal",
  status: "confirmed", url: null, editable: false, overlap: false, place: null, ...more,
});

describe("the phone timeline's first people", () => {
  const people = [person(1, "Me", true), person(2, "Abel"), person(3, "Bea"), person(4, "Cato"), person(5, "Dina")];
  const feed = {
    today: "2027-03-01", people, events: [],
    stays: [
      stay(10, 1, "2027-04-01", "2027-04-08"),
      stay(-641, 5, "2027-04-01", "2027-04-08", { joint_of: 10 }),   // Dina comes along in April
      stay(11, 4, "2027-03-10", "2027-03-14"),
      stay(-705, 1, "2027-03-10", "2027-03-14", { joint_of: 11 }),   // I come along with Cato in March
      stay(12, 3, "2027-04-02", "2027-04-05", { overlap: true }),    // Bea is near in April
      stay(13, 2, "2026-01-01", "2026-01-05", { overlap: true }),    // Abel: only in the past
    ],
  } as unknown as PlansFeed;

  it("puts whoever I am with next first, then who is near, then the rest", () => {
    expect(nextWith(feed, [1]).map((p) => p.name)).toEqual(["Cato", "Dina", "Bea", "Abel"]);
  });

  it("keeps the given order when nobody is on a coming stay", () => {
    expect(nextWith({ ...feed, stays: [] }, [1]).map((p) => p.name)).toEqual(["Abel", "Bea", "Cato", "Dina"]);
  });
});
