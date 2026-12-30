/* The words on the page, in the reader's language.

   The English text is the key: `t("Add a stay")`. A catalogue
   (src/i18n/locales/<language>.json) maps it to the translation; anything
   missing shows in English. See "Languages" in frontend/README.md.

     t("Hello {name}", { name })                        text with values
     tn("{n} night", "{n} nights", n)                   text that counts
     <T text="Read the <a>terms</a>" a={<a href=… />} />  text with elements in it

   When one English text needs two translations, add a note after "##":
   t("From##date") shows "From" and is translated on its own. */
import { cloneElement, Fragment, isValidElement, type ReactElement, type ReactNode } from "react";

export const LANGUAGES = [
  { code: "en-gb", short: "en", name: "English", dir: "ltr" },
  { code: "fr", short: "fr", name: "Français", dir: "ltr" },
  { code: "es", short: "es", name: "Español", dir: "ltr" },
  { code: "ar", short: "ar", name: "العربية", dir: "rtl" },
] as const;

type Plural = Partial<Record<Intl.LDMLPluralRule, string>>;
export type Catalogue = Record<string, string | Plural>;
type Value = string | number | null | undefined;
type Values = Record<string, Value>;

let current = "en-gb";
let catalogue: Catalogue = {};
let plurals = new Intl.PluralRules("en-gb");

/** The locale for Intl. Arabic keeps the digits 0-9, as the server writes them. */
export const locale = () => (current === "ar" ? "ar-u-nu-latn" : current);
export const language = () => current;
export const isRtl = () => current === "ar";

export function setLanguage(code: string, words: Catalogue = {}) {
  current = LANGUAGES.some((l) => l.code === code) ? code : "en-gb";
  catalogue = current === "en-gb" ? {} : words;
  plurals = new Intl.PluralRules(current);
}

/** Fetch a language's catalogue and use it from now on. Call before drawing.
    `files` is an import.meta.glob of the app's or the homepage's catalogues. */
export async function loadLanguage(code: string, files: Record<string, () => Promise<unknown>>) {
  const load = Object.entries(files).find(([name]) => name.endsWith(`/${code}.json`))?.[1];
  let words: Catalogue = {};
  // Without its catalogue the page still works, in English.
  if (load) try { words = (await load()) as Catalogue; } catch { code = "en-gb"; }
  setLanguage(code, words);
}

/** More words, for a page whose own aren't in the app's catalogue. */
export function addWords(words: Catalogue) {
  if (current !== "en-gb") catalogue = { ...words, ...catalogue };
}

/** Marks text that is translated later, where it is shown: `const NAMES = [msg("Work")]`, then `t(name)`. */
export const msg = (key: string) => key;

const plain = (key: string) => key.split("##", 1)[0];
/** Keeps a name in Latin letters from upsetting the order of the Arabic around it, and the other way round. */
const apart = (value: string) => (isRtl() && /\p{L}/u.test(value) ? `\u2068${value}\u2069` : value);
const fill = (text: string, values?: Values) =>
  values ? text.replace(/\{(\w+)\}/g, (all, k: string) => (k in values ? apart(String(values[k] ?? "")) : all)) : text;

/** Stops in order, with arrows that point the way the language reads. */
export const route = (names: string[]) => names.map(apart).join(isRtl() ? " ← " : " → ");
/** The arrow before a link back. */
export const back = () => (isRtl() ? "→" : "←");

export function t(key: string, values?: Values): string {
  const found = catalogue[key];
  return fill(typeof found === "string" && found ? found : plain(key), values);
}

/** Text that depends on a count, which it can show as {n}. */
export function tn(one: string, other: string, n: number, values?: Values): string {
  const found = catalogue[other];
  const text = found && typeof found === "object"
    ? found[plurals.select(n)] ?? found.other
    : undefined;
  return fill(text || plain(n === 1 ? one : other), { n: number(n), ...values });
}

export const number = (n: number, options?: Intl.NumberFormatOptions) => n.toLocaleString(locale(), options);
/** "Lisbon, Porto and Faro", or "or" with "disjunction". */
export const list = (items: string[], type: Intl.ListFormatType = "conjunction") => new Intl.ListFormat(locale(), { type }).format(items);

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
/** A month's name, from its number (January is 0): "Aug", or "August" when long. */
export function monthName(month: number, size: "short" | "long" = "short"): string {
  if (current === "en-gb") return size === "long" ? MONTHS[month] : MONTHS[month].slice(0, 3);  // Intl writes "Sept"
  return new Date(Date.UTC(2001, month, 1)).toLocaleDateString(locale(), { month: size, timeZone: "UTC" });
}

/** A stay's status inside a sentence: "Lisbon (tentative)". */
export const statusWord = (status: string) =>
  status === "tentative" ? t("tentative") : status === "idea" ? t("idea") : status === "confirmed" ? t("confirmed") : status;

/** A stay's kind inside a line of details: "Maya · work". */
export const categoryWord = (category: string) =>
  category === "work" ? t("work") : category === "personal" ? t("personal") : category === "joint" ? t("joint") : category;

const PARTS = /<(\w+)>([\s\S]*?)<\/\1>|\{(\w+)\}/g;

function draw(text: string, slots: Record<string, ReactNode>): ReactNode[] {
  const out: ReactNode[] = [];
  let at = 0;
  for (const m of text.matchAll(PARTS)) {
    if (m.index > at) out.push(text.slice(at, m.index));
    at = m.index + m[0].length;
    const slot = slots[m[1] ?? m[3]];
    if (m[1] && isValidElement(slot)) {
      out.push(cloneElement(slot as ReactElement<{ children?: ReactNode }>, { key: m.index }, ...draw(m[2], slots)));
    } else if (m[1]) out.push(...draw(m[2], slots));
    else out.push(<Fragment key={m.index}>{typeof slot === "string" ? apart(slot) : slot}</Fragment>);
  }
  if (at < text.length) out.push(text.slice(at));
  return out;
}

/** A sentence with elements or values in it: <b>…</b> in the text is drawn with
    the element given as `b`, and {name} is replaced with `name`. With `one` and
    `n`, `text` is the plural. */
export function T({ text, one, n, ...slots }: { text: string; one?: string; n?: number; [slot: string]: ReactNode }) {
  const words = one !== undefined && n !== undefined ? tn(one, text, n) : t(text);
  return <>{draw(words, slots)}</>;
}
