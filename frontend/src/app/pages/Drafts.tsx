/* Drafts: stays and events proposed from outside (emails read by your AI assistant, for
   example). Nothing is in the plan until it is saved here. */
import { PageHead } from "@/components/bits";
import { PostButton } from "@/lib/router";

interface Draft {
  id: number; kind: string; heading: string; place: string; start: string; end: string; source: string; external_ref: string;
  match: { label: string; start: string; end: string; reason: string; changes: { field: string; old: string; new: string }[] } | null;
  problems: string[];
  confirm_url: string; discard_url: string;
}

export default function Drafts({ drafts }: { drafts: Draft[] }) {
  return (
    <>
      <PageHead title="Drafts" />
      <p className="muted">Stays and events proposed from emails and other sources (for example by your AI assistant). Nothing here is in your plan until you save it.</p>
      {drafts.map((d) => {
        const blocked = d.problems.length > 0;
        return (
          <section className="card draft" key={d.id}>
            <div className="card-head">
              <h2>{d.heading}</h2>
              <span className="pill">{d.kind}</span>
            </div>
            <dl className="facts">
              {d.place && <><dt>Where</dt><dd>{d.place}</dd></>}
              <dt>When</dt><dd>{d.start} – {d.end}</dd>
              {d.source && <><dt>From</dt><dd>{d.source}{d.external_ref && <span className="muted small"> ({d.external_ref})</span>}</dd></>}
              {d.match && (
                <>
                  <dt>Matches</dt>
                  <dd>
                    “{d.match.label}”, {d.match.start} – {d.match.end} <span className="muted small">({d.match.reason})</span>
                    {d.match.changes.length
                      ? <ul className="small">{d.match.changes.map((c) => <li key={c.field}>{c.field}: {c.old} → {c.new}</li>)}</ul>
                      : <div className="small muted">No changes.</div>}
                  </dd>
                </>
              )}
              {blocked && <><dt>Problems</dt><dd className="error">{d.problems.join(" ")}</dd></>}
            </dl>
            <div className="form-actions">
              <PostButton to={d.confirm_url} className="button" disabled={blocked}>{d.match ? `Update “${d.match.label}”` : "Save"}</PostButton>
              {d.match && <PostButton to={d.confirm_url} data={{ as_new: "1" }} className="button secondary" disabled={blocked}>Save as new</PostButton>}
              <PostButton to={d.discard_url} className="button secondary">Discard</PostButton>
            </div>
          </section>
        );
      })}
      {drafts.length === 0 && <p className="empty">No drafts waiting. Ask your AI assistant to “check my email for travel bookings” and they will show up here.</p>}
    </>
  );
}
