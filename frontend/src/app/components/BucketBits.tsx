/* Pieces shared by the bucket list's pages. */
import { list, monthName, t, tn } from "../../i18n";

export interface Who { name: string; username: string; colour: string }
export interface Fit { start: string; end: string; label: string; days: number; after: string; before: string }
export interface Card {
  code: string; url: string; title: string; notes: string; link: string;
  place: { name: string; country: string; country_name: string; lat: number; lng: number } | null;
  months: number[]; days: number | null; year: number | null;
  status: "someday" | "planned" | "done"; open: boolean; own: boolean; owner: Who;
  /** The invite link, when the owner has one out. */
  share_url?: string;
  people: (Who & { id: number; me: boolean; status: "invited" | "in" | "declined"; note: string })[];
  answer: "" | "invited" | "in" | "declined"; fits: Fit[];
  trip: { title: string; url: string } | null;
}

const LETTERS = "JFMAMJJASOND";

/** The twelve months as a strip, with the ones that suit filled in. */
export function Months({ months }: { months: number[] }) {
  if (!months.length) return null;
  const on = new Set(months);
  const names = months.map((m) => monthName(m - 1, "long"));
  return (
    <ol className="bl-year" aria-label={t("Best in {months}", { months: list(names) })}>
      {[...LETTERS].map((letter, i) => (
        <li key={i} className={on.has(i + 1) ? "on" : ""} title={monthName(i, "long")} aria-hidden="true">{letter}</li>
      ))}
    </ol>
  );
}

export function Avatar({ who }: { who: Who }) {
  return <span className="avatar" style={{ "--c": who.colour } as React.CSSProperties} title={who.name}>{who.name.slice(0, 1).toUpperCase()}</span>;
}

/** "About 3 weeks · aiming for 2028", whichever is known. */
export function length(card: Pick<Card, "days" | "year">): string {
  const bits = [];
  if (card.days) bits.push(card.days % 7 === 0 && card.days >= 14 ? tn("about {n} week", "about {n} weeks", card.days / 7) : tn("about {n} day", "about {n} days", card.days));
  if (card.year) bits.push(t("aiming for {year}", { year: card.year }));
  return bits.join(" · ");
}

/** Where a free stretch sits among the plans: "after Lisbon, before Cape Town". */
export function around(fit: Fit): string {
  if (fit.after && fit.before) return t("between {after} and {before}", { after: fit.after, before: fit.before });
  if (fit.after) return t("after {after}", { after: fit.after });
  if (fit.before) return t("before {before}", { before: fit.before });
  return t("nothing planned then");
}

export const joining = (card: Card) => card.people.filter((p) => p.status === "in");

/* The assistant (paid plans): what the server says about it, the research
   on one adventure, and how much of the month's research is used. */
export interface Assistant { on: boolean; has: boolean; blocked: string; usage: { percent: number; extra: boolean; left: boolean; can_buy: boolean } | null }
export interface Research {
  data: {
    summary: string; best_months: number[]; season: string; days_min: number; days_max: number;
    cost_low: number; cost_high: number; cost_currency: string; cost_note: string;
    contacts: { name: string; kind: string; note: string; url: string }[];
    steps: string[]; paperwork: string; risks: string; sources: { title: string; url: string }[];
  } | null;
  when: string; pending: boolean; error: string;
}

export function Usage({ assistant, pricing }: { assistant: Assistant; pricing: string }) {
  const u = assistant.usage;
  if (!u) return null;
  return (
    <p className="muted small bl-usage">
      <span className="bl-meter" role="img" aria-label={t("{n}% of this month's research used", { n: u.percent })}><span style={{ width: `${u.percent}%` }} /></span>
      {t("{n}% of this month's research used", { n: u.percent })}
      {u.extra && <> · {t("extra research in hand")}</>}
      {u.can_buy && <> · <a href={`${pricing}#more`}>{t("Get more")}</a></>}
    </p>
  );
}
