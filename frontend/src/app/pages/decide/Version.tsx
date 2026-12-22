/* A decision as it was: read-only, with what has changed since and a way back. */
import { Back } from "@/components/bits";
import { RateMark } from "@/components/DecideBits";
import { type DecisionHead, type Rating, type Version, type Weight, WEIGHT_WORDS, money } from "@/components/DecideTypes";
import { PostButton } from "@/lib/router";
import { msg, T, t, tn } from "../../../i18n";

interface Snapshot {
  title: string; start_date: string; end_date: string; budget: string | null; budget_currency: string; status: string;
  priorities: { id: number; label: string; weight: Weight }[];
  options: {
    id: number; title: string; notes: string; status: string; cost: string | null; based_on: number | null;
    stops: { place: string; nights: number | null; start_date?: string | null; end_date?: string | null; pinned?: boolean }[];
    ratings: { priority: string; rating: Rating; note: string }[];
  }[];
}
interface Props { decision: DecisionHead; version: Version; snapshot: Snapshot; changes: string[]; latest: boolean }

const STATUS: Record<string, string> = { open: "", chosen: msg("Chosen"), aside: msg("Set aside") };

export default function VersionPage({ decision, version, snapshot, changes, latest }: Props) {
  return (
    <div className="decide">
      <Back href={`${decision.url}history/`}>{t("History")}</Back>
      <p className="dswitch-kicker"><T text="As it was · {when}" when={version.when} />{version.by !== "you" && ` · ${t("by {by}", { by: version.by })}`}</p>
      <h1>{snapshot.title}</h1>
      <p className="lede">{version.summary}</p>

      {!latest && (
        <section className="card since">
          <h2>{t("What changed since")}</h2>
          {changes.length ? <ul>{changes.map((c) => <li key={c}>{c}</li>)}</ul> : <p className="muted">{t("Nothing: this is how it still is.")}</p>}
          <PostButton to={`${version.url}restore/`} className="button" keepScroll={false}
            confirm={t("Put the options, stops, ratings and priorities back to this version? What you have now is kept in the history.")}>{t("Restore this version")}</PostButton>
          <p className="muted small">{t("Restoring changes the options only. Stays already made from a choice are real stays and are left as they are.")}</p>
        </section>
      )}

      <div className="version-options">
        {snapshot.options.map((o) => (
          <article key={o.id} className="card">
            <h2>{o.title} {STATUS[o.status] && <span className="tag">{t(STATUS[o.status])}</span>}</h2>
            {o.stops.length ? (
              <ol className="version-stops">{o.stops.map((s, i) => <li key={i}>{s.place}{s.nights ? <span className="muted"> · {tn("{n} night", "{n} nights", s.nights)}</span> : null}</li>)}</ol>
            ) : <p className="muted">{t("No stops")}</p>}
            {o.cost && <p className="muted small"><T text="About {cost}" cost={money(o.cost, snapshot.budget_currency)} /></p>}
            {o.ratings.length > 0 && (
              <ul className="compare-fit">
                {o.ratings.map((r) => <li key={r.priority}><span className="fit-label"><span>{r.priority}</span></span><RateMark rating={r.rating} /></li>)}
              </ul>
            )}
          </article>
        ))}
      </div>
      {snapshot.priorities.length > 0 && (
        <section className="card">
          <h2>{t("What mattered")}</h2>
          <ul className="matters-tags">{snapshot.priorities.map((p) => <li key={p.id}><strong>{p.label}</strong> <span className="muted">{t(WEIGHT_WORDS[p.weight])}</span></li>)}</ul>
        </section>
      )}
    </div>
  );
}
