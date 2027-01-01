/* Pieces shared by the pages of Adventures. */
import { type ReactNode, useState } from "react";
import { list, monthName, t, tn } from "../../i18n";

export interface Who { name: string; username: string; colour: string }
export interface Fit { start: string; end: string; label: string; days: number; after: string; before: string }
export interface Card {
  code: string; url: string; title: string; notes: string; link: string;
  place: { name: string; country: string; country_name: string; lat: number; lng: number } | null;
  /** Every place in order, the first one first; `where` says them (or the region) in words. */
  places: { name: string; country: string; lat: number; lng: number }[]; region: string; where: string;
  months: number[]; season: string; days: number | null; days_max: number | null; year: number | null;
  /** The owner's own tags; empty for anyone else. */
  tags: string[];
  /** The ready-made tag, if the owner gave it one; empty for anyone else. */
  size: "" | "micro" | "grand";
  /** Why no dates are suggested, when a length is all that's missing. */
  needs_length: boolean;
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
export function length(card: Pick<Card, "days" | "year"> & { days_max?: number | null }): string {
  const bits = [];
  const weeks = (n: number) => n % 7 === 0 && n >= 14;
  if (card.days && card.days_max) {
    bits.push(weeks(card.days) && weeks(card.days_max)
      ? t("{a} to {b} weeks", { a: card.days / 7, b: card.days_max / 7 })
      : t("{a} to {b} days", { a: card.days, b: card.days_max }));
  } else if (card.days) bits.push(weeks(card.days) ? tn("about {n} week", "about {n} weeks", card.days / 7) : tn("about {n} day", "about {n} days", card.days));
  if (card.year) bits.push(t("aiming for {year}", { year: card.year }));
  return bits.join(" · ");
}

/** The months strip, or the season in a word when only that is known. */
export function When({ card }: { card: Pick<Card, "months" | "season"> }) {
  if (card.months.length) return <Months months={card.months} />;
  return card.season ? <p className="bl-season small">{t("Best in {season}", { season: card.season.toLowerCase() })}</p> : null;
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

/** One tag to pick from: how many adventures carry it, and the address that picks it or lets it go. */
export interface Chip { name: string; count: number; on: boolean; ready: boolean; url: string; /** Picking it too would leave nothing. */ empty?: boolean }
export interface Filter { chips: Chip[]; active: boolean; clear: string }

export const sizeName = (size: string) => (size === "micro" ? t("Micro-adventure") : size === "grand" ? t("Grand adventure") : "");

const MOST = 10;

/** The tags above a list or a map. Picking several shows what carries them all.
 *  With many tags the rest wait behind one button, so a phone isn't all chips. */
export function TagFilter({ filter, children }: { filter: Filter; children?: ReactNode }) {
  const [all, setAll] = useState(false);
  if (!filter.chips.length) return null;
  const shown = all || filter.chips.length <= MOST ? filter.chips : filter.chips.filter((c, i) => i < MOST || c.on);
  const hidden = filter.chips.length - shown.length;
  return (
    <nav className="bl-groups" aria-label={t("Tags")}>
      {shown.map((c) => (
        <a key={`${c.ready ? "r" : "t"}:${c.name}`} className={c.on ? "bl-group on" : c.empty ? "bl-group empty" : "bl-group"} aria-current={c.on ? "true" : undefined} href={c.url}
          title={c.on ? t("Picked. Tap to let it go.") : undefined}>
          {c.name}<span className="bl-count">{c.count}</span>
        </a>
      ))}
      {hidden > 0 && <button type="button" className="link small" onClick={() => setAll(true)}>{tn("and {n} more tag", "and {n} more tags", hidden)}</button>}
      {filter.active && <a className="link small" href={filter.clear}>{t("Show them all")}</a>}
      {children}
    </nav>
  );
}

/** An adventure's own tags, as its owner sees them on a card. */
export function TagLine({ card }: { card: Pick<Card, "tags" | "size"> }) {
  if (!card.size && !card.tags.length) return null;
  return (
    <p className="bl-meta">
      {card.size && <span className="bl-tag ready">{sizeName(card.size)}</span>}
      {card.tags.map((g) => <span key={g} className="bl-tag">{g}</span>)}
    </p>
  );
}
