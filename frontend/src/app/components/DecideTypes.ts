/* Undecided plans as the server sends them (travel/pagedata_decide.py). */
import type { Kept } from "./plansview";
import type { Feed, Place } from "../types";
import { monthName, msg, number } from "../../i18n";

export type Weight = "must" | "important" | "nice" | "skip";
export type Rating = "strong" | "fine" | "weak" | "unknown";

export interface Priority { id: number; label: string; weight: Weight; note: string }
export interface Stop {
  id: number; place: Place; nights: number; given_nights: number | null; pinned: boolean;
  start: string; end: string; dates: string;
}
export interface RatingRow { rating: Rating; note: string; by: string; sources: { title: string; url: string }[]; checked: string }
export interface Meeting { name: string; colour: string; place: string; where: "here" | "nearby" | "country"; km: number | null; start: string; end: string; dates: string; kind: "plans" | "lives" }
export interface Checks {
  nights: number; wanted_nights: number; ends: string | null; runs_over: boolean; km: number; countries: string[];
  schengen: { days: number; limit: number; over: boolean; close: boolean; by: string | null; known_nationality: boolean } | null;
  people: Meeting[]; friend_days: number;
  clashes: { kind: string; nights: number; place: string; with: string; dates: string }[];
  cost: string | null; over_budget: boolean;
  longest_hop: { km: number; between: string; hours: number | null } | null; over_flight: boolean;
}
export interface Order { ids: number[]; names: string[]; km: number; friend_days: number; reason: string; current: boolean }
export interface Option {
  id: number; title: string; notes: string; status: "open" | "chosen" | "aside"; reason: string; cost: string | null;
  based_on: { id: number; title: string } | null; stops: Stop[]; edit: string;
  ratings?: Record<string, RatingRow>; checks?: Checks; orders?: Order[];
}
export interface DecisionHead {
  code: string; title: string; status: "open" | "decided" | "dropped"; status_label: string; start: string; end: string;
  dates: string; nights: number | null; budget: string | null; currency: string; max_flight_hours: number | null;
  notes: string; url: string;
}
export interface FeedDecision extends DecisionHead { person: number; before: number | null; after: number | null; options: Option[] }
export type PlansFeed = Feed & { today: string; me?: number | null; decisions?: FeedDecision[]; saved?: Kept | null };
export interface FixedStay { id: number; title: string; place: Place; start: string; end: string; dates: string; url: string }
export interface Ranked { option: number; points: number; breaks: string[]; catches: string[]; unknown: string[]; rated: number; verdict: string }
export interface Version { number: number; summary: string; by: string; when: string; url: string }

export const WEIGHT_WORDS: Record<Weight, string> = { must: msg("Must have"), important: msg("Important"), nice: msg("Nice to have"), skip: msg("Skip") };
export const RATING_WORDS: Record<Rating, string> = { strong: msg("Strong"), fine: msg("Fine"), weak: msg("Weak"), unknown: msg("Not known") };
/** A mark for each rating, so it never rests on colour alone. */
/** "4 Aug" from 2027-08-04. */
export const shortDay = (iso: string) => `${+iso.slice(8, 10)} ${monthName(+iso.slice(5, 7) - 1)}`;
export const shortSpan = (start: string, end: string) => {
  const sameMonth = start.slice(0, 7) === end.slice(0, 7);
  return `${sameMonth ? +start.slice(8, 10) : shortDay(start)}–${shortDay(end)}`;
};
export const money = (amount: string | null, currency: string) =>
  amount === null ? "" : `${currency ? `${currency} ` : ""}${number(Number(amount), { minimumFractionDigits: Number(amount) % 1 ? 2 : 0, maximumFractionDigits: 2, useGrouping: "always" } as Intl.NumberFormatOptions)}`;
