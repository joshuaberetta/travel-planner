import { describe, expect, it } from "vitest";
import type { PlansFeed } from "@/components/DecideTypes";
import { nextWith } from "./Timeline";

// As the server sends them: no mark for "you" on a person; the feed names you by id.
const person = (id: number, name: string) => ({ id, name, colour: "#888" });
const stay = (id: number, who: number, start: string, end: string, more: object = {}) => ({
  id, person: who, title: "", start, end, end_exclusive: end, date_precision: "exact", dates_label: "", category: "personal",
  status: "confirmed", url: null, editable: false, overlap: false, place: null, ...more,
});

describe("the phone timeline's first people", () => {
  const people = [person(1, "Me"), person(2, "Abel"), person(3, "Bea"), person(4, "Cato"), person(5, "Dina")];
  const feed = {
    today: "2027-03-01", me: 1, people, events: [],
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

  it("reads who comes along from the stay itself, with no copied row and no overlap mark", () => {
    // As on a real account: the partner is named on my stay and has her own stay
    // entered too, so there is no copied row; nothing is marked as an overlap.
    const here = { name: "P", city: "Tartu", country: "EE", lat: 58.38, lng: 26.72 };
    const far = { name: "Q", city: "Riga", country: "EE", lat: 56.95, lng: 24.11 };
    const real = {
      today: "2027-03-01", me: 1, events: [],
      people: [person(1, "Me"), person(2, "Abel"), person(3, "Bea"), person(4, "Tessa"), person(5, "Omar")],
      stays: [
        stay(10, 1, "2027-02-20", "2027-03-10", { place: here, companions: [{ id: 4, name: "Tessa" }] }),
        stay(11, 4, "2027-02-20", "2027-03-10", { place: here }),
        stay(12, 3, "2027-02-25", "2027-03-05", { place: far }),                                   // Bea: same dates, another city
        stay(13, 1, "2027-04-01", "2027-04-09", { place: far }),
        stay(14, 5, "2027-04-03", "2027-04-06", { place: { ...far, lat: 56.65, lng: 23.72 } }),   // Omar: near me in April
      ],
    } as unknown as PlansFeed;
    expect(nextWith(real, [1]).map((p) => p.name)).toEqual(["Tessa", "Omar", "Abel", "Bea"]);
  });

  it("keeps the given order when nobody is on a coming stay", () => {
    expect(nextWith({ ...feed, stays: [] }, [1]).map((p) => p.name)).toEqual(["Abel", "Bea", "Cato", "Dina"]);
  });
});
