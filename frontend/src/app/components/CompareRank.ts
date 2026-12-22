/* Options in order of fit, by plain arithmetic on the ratings. The same
   rules as travel/decide.py `rank`, run here so that changing a weight
   reorders the page at once:
   - "unknown" never counts as good;
   - a must-have rated weak is said out loud, and puts the option below
     every option without one, whatever else it scores;
   - the answer is in words, not a number that looks more exact than it is. */
import type { Priority, Rating, Ranked, Weight } from "./DecideTypes";
import { msg, t, tn } from "../../i18n";

const WEIGHT_POINTS: Record<Weight, number> = { must: 3, important: 2, nice: 1, skip: 0 };
const RATING_POINTS: Record<Rating, number> = { strong: 1, fine: 0.5, weak: 0, unknown: 0 };

export function rank(priorities: Pick<Priority, "id" | "label" | "weight">[], ratings: Record<number, Record<string, Rating | undefined>>): Ranked[] {
  const rows: Ranked[] = Object.entries(ratings).map(([option, mine]) => {
    const row: Ranked = { option: Number(option), points: 0, breaks: [], catches: [], unknown: [], rated: 0, verdict: "" };
    for (const p of priorities) {
      if (p.weight === "skip") continue;
      const rating = mine[String(p.id)] ?? "unknown";
      row.points += WEIGHT_POINTS[p.weight] * RATING_POINTS[rating];
      if (rating === "unknown") {
        row.unknown.push(p.label);
        if (p.weight === "must") row.catches.push(t("{label}: not known yet", { label: p.label }));
        continue;
      }
      row.rated += 1;
      if (rating === "weak" && p.weight === "must") row.breaks.push(p.label);
      else if (rating === "weak" && p.weight === "important") row.catches.push(t("{label}: weak", { label: p.label }));
    }
    return row;
  });
  // A stable sort: options that tie keep the order they were given in.
  const sorted = rows.map((r, i) => ({ r, i })).sort((a, b) =>
    Number(b.r.breaks.length === 0) - Number(a.r.breaks.length === 0)
    || b.r.points - a.r.points || a.r.unknown.length - b.r.unknown.length || a.i - b.i).map((x) => x.r);
  let led = false;
  for (const r of sorted) {
    if (r.breaks.length) r.verdict = "Breaks a must-have";
    else if (!r.rated) r.verdict = "Not rated yet";
    else if (r.catches.length === 1) r.verdict = "One catch";
    else if (r.catches.length) r.verdict = `${r.catches.length} catches`;
    else if (!led) { r.verdict = "Fits best"; led = true; }
    else r.verdict = "Fits well";
  }
  return sorted;
}

/** A verdict in the reader's language. The code above and below compares the English. */
export function verdictText(verdict: string): string {
  const catches = /^(\d+) catches$/.exec(verdict);
  return catches ? tn("One catch", "{n} catches", +catches[1]) : t(verdict);
}
msg("Fits best"); msg("Fits well"); msg("Breaks a must-have"); msg("Not rated yet"); msg("One catch");

/** How a verdict is shown: a tone for the chip, and a mark that says the same without colour. */
export function verdictLook(verdict: string): { tone: "good" | "ok" | "warn" | "bad" | "none"; mark: string } {
  if (verdict === "Fits best") return { tone: "good", mark: "★" };
  if (verdict === "Fits well") return { tone: "ok", mark: "✓" };
  if (verdict === "Breaks a must-have") return { tone: "bad", mark: "✕" };
  if (verdict === "Not rated yet") return { tone: "none", mark: "?" };
  return { tone: "warn", mark: "!" };
}
