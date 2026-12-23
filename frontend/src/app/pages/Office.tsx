/* The back office: what agents proposed, for a person to decide. For the
   people who run the site only, so it is in English. */
import "../../styles/whatson.css";
import type { ReactNode } from "react";
import { PostButton } from "@/lib/router";

interface Row {
  id: number; kind: string; kind_label: string; title: string; detail: string; status: string; status_label: string;
  agent: string; by_app: boolean; created: string; decided: string | null; decided_by: string; note: string; result: string;
}
interface Reported { id: number; title: string; reports: number }
interface Props {
  waiting: Row[]; to_do: Row[]; decided: Row[]; business_url: string;
  reports: { events: Reported[]; adventures: Reported[] };
}

function Item({ p, children }: { p: Row; children?: ReactNode }) {
  return (
    <li className="card office-item">
      <p className="muted small">{p.kind_label}{p.agent && ` · from ${p.agent}`} · {p.created}</p>
      <h3>{p.title}</h3>
      {p.detail && <p className="office-detail">{p.detail}</p>}
      {p.result && <p className="small">{p.result}</p>}
      {p.decided && <p className="muted small">{p.status_label} by {p.decided_by || "someone"} on {p.decided}{p.note && `: ${p.note}`}</p>}
      {children}
    </li>
  );
}

export default function Office({ waiting, to_do, decided, reports, business_url }: Props) {
  const open = reports.events.length + reports.adventures.length;
  return (
    <>
      <h1>Back office</h1>
      <p className="muted">Agents read figures and reports and propose; nothing here happens until you approve it. <a href={business_url}>Business figures</a> · <a href="/admin/">Admin</a></p>

      <h2>Waiting for you ({waiting.length})</h2>
      {waiting.length === 0 ? <p className="empty">Nothing waiting.</p> : (
        <ul className="office-list">
          {waiting.map((p) => (
            <Item p={p} key={p.id}>
              <p className="office-acts">
                <PostButton to="" data={{ do: "approve", id: p.id }} className="button small">{p.by_app ? "Approve and do it" : "Approve"}</PostButton>
                <PostButton to="" data={{ do: "decline", id: p.id }} className="button small secondary">Decline</PostButton>
                {!p.by_app && <span className="muted small">Approving records your go-ahead; it is then carried out by the agent or by hand.</span>}
              </p>
            </Item>
          ))}
        </ul>
      )}

      {to_do.length > 0 && (
        <>
          <h2>Approved, still to be done ({to_do.length})</h2>
          <ul className="office-list">
            {to_do.map((p) => (
              <Item p={p} key={p.id}>
                <p className="office-acts"><PostButton to="" data={{ do: "done", id: p.id, result: "Done by hand." }} className="button small secondary">I did this</PostButton></p>
              </Item>
            ))}
          </ul>
        </>
      )}

      <h2>Open reports ({open})</h2>
      {open === 0 ? <p className="empty">No open reports.</p> : (
        <ul className="office-list">
          {reports.events.map((e) => <li className="card" key={`e${e.id}`}>Event or meetup: {e.title} · reported by {e.reports}</li>)}
          {reports.adventures.map((a) => <li className="card" key={`a${a.id}`}>Community adventure: {a.title} · reported by {a.reports}</li>)}
        </ul>
      )}

      {decided.length > 0 && (
        <>
          <h2>Recently decided</h2>
          <ul className="office-list">{decided.map((p) => <Item p={p} key={p.id} />)}</ul>
        </>
      )}
    </>
  );
}
