import { t } from "../../../i18n";
import type { PolicyProps } from "./types";

interface Row { title: string; url: string; status: string; status_label: string; missing: number; claim_by: string; over: boolean }
interface Props { policy: PolicyProps | null; claims: Row[]; urls: { policy: string; new: string } }

/** Your policy and the claims on it. Only you ever see this page. */
export default function Claims({ policy, claims, urls }: Props) {
  const current = policy?.periods.find((p) => p.now);
  return (
    <div className="narrow">
      <h1>{t("Insurance claims")}</h1>
      <p className="lede">{t("What to collect before you leave the clinic, what is still missing, and by when. Only you can see this: it is never shared with followers, groups or anyone else.")}</p>
      <section className="card">
        {policy ? (
          <>
            <h2>{policy.insurer}{policy.plan && <span className="muted"> · {policy.plan}</span>}</h2>
            <p className="muted small">{current ? t("Covered now: {start} to {end}.", { start: current.start, end: current.end }) : t("No period covers today.")}</p>
            <p><a href={urls.policy}>{t("Policy and periods")}</a></p>
          </>
        ) : (
          <>
            <h2>{t("Your policy")}</h2>
            <p className="muted">{t("Add your policy so each visit can be matched to the period it fell in.")}</p>
            <p><a href={urls.policy} className="button secondary">{t("Add your policy")}</a></p>
          </>
        )}
      </section>
      <div className="form-actions"><a href={urls.new} className="button">{t("New claim")}</a></div>
      {claims.length === 0 ? <p className="empty">{t("No claims yet. Start one before the visit if you can, and collect as you go.")}</p> : (
        <ul className="card claim-list">
          {claims.map((c) => (
            <li key={c.url}>
              <a href={c.url}><strong>{c.title}</strong></a>
              <span className={`pill${c.over ? " quiet" : ""}`}>{c.status_label}</span>
              {c.missing > 0 && <span className="pill late">{t("{count} to sort out", { count: c.missing })}</span>}
              {c.claim_by && !c.over && <span className="muted small">{t("Claim by {date} at the earliest", { date: c.claim_by })}</span>}
            </li>
          ))}
        </ul>
      )}
      <p className="muted small">{t("Vagemo never sends, emails or signs a claim, and can't tell you what your policy covers. You do that.")}</p>
    </div>
  );
}
