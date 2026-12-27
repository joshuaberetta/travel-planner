import { t } from "../../i18n";

export interface StayCheck { what: string; checked: boolean; found: string; source: string; on: string | null }

/** What was found about a place to stay on each thing its owner wants
    checked, or that nobody has looked yet. Never shown to anyone else. */
export function StayChecks({ checks }: { checks?: StayCheck[] }) {
  if (!checks || checks.length === 0) return null;
  return (
    <ul className="stay-checks small">
      {checks.map((c) => (
        <li key={c.what}>
          <strong>{c.what}:</strong>{" "}
          {c.checked
            ? <>{c.found} {c.source && <a href={c.source} target="_blank" rel="noopener noreferrer nofollow">{t("Source")}</a>}</>
            : <span className="muted">{t("Not checked yet")}</span>}
        </li>
      ))}
    </ul>
  );
}
