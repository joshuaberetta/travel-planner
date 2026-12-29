/* Long lists on a page: the first few, a search, and "Show all". */
import { type ReactNode, useState } from "react";
import { finds } from "./plansview";
import { t } from "../../i18n";

/** What to draw of `items`: the rows, the search to put above them (none while
    there are few) and the button to put below. */
export function useSome<T>(items: T[], nameOf: (item: T) => string, most = 10, searchFrom = 8): { rows: T[]; search: ReactNode; more: ReactNode } {
  const [q, setQ] = useState("");
  const [all, setAll] = useState(false);
  const found = q.trim() ? items.filter((item) => finds(q, nameOf(item))) : items;
  const rows = all || q.trim() ? found : found.slice(0, most);
  return {
    rows,
    search: items.length >= searchFrom && (
      <>
        <input type="search" className="some-search" value={q} placeholder={t("Search people…")} aria-label={t("Search people by name")} onChange={(ev) => setQ(ev.target.value)} />
        {found.length === 0 && <p className="muted small" role="status">{t("Nobody by that name.")}</p>}
      </>
    ),
    more: rows.length < found.length && (
      <p><button type="button" className="button secondary small" onClick={() => setAll(true)}>{t("Show all {n}", { n: found.length })}</button></p>
    ),
  };
}

export const byName = <T extends { person: { name: string } } | { name: string }>(items: T[]) => {
  const name = (item: T) => ("person" in item ? item.person.name : (item as { name: string }).name);
  return [...items].sort((a, b) => name(a).localeCompare(name(b)));
};
