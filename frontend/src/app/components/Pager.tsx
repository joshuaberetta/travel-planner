import { t } from "../../i18n";

/** What `travel.paging.cut` sends for a list longer than one page. */
export interface PagerData { page: number; pages: number; total: number; first: number; last: number; prev: string | null; next: string | null }

/** Newer and older links under a long list. Nothing when the list fits on one page. */
export function Pager({ pager, label }: { pager?: PagerData | null; label: string }) {
  if (!pager) return null;
  return (
    <nav className="pager" aria-label={label}>
      {pager.prev ? <a className="button secondary small" href={pager.prev} rel="prev">{t("← Back")}</a> : <span className="button secondary small" aria-disabled="true">{t("← Back")}</span>}
      <span className="muted small">{t("{first} to {last} of {total}", { first: pager.first, last: pager.last, total: pager.total })}</span>
      {pager.next ? <a className="button secondary small" href={pager.next} rel="next">{t("More →")}</a> : <span className="button secondary small" aria-disabled="true">{t("More →")}</span>}
    </nav>
  );
}
