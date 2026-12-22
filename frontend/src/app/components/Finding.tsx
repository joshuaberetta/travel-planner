import { PostButton } from "../lib/router";
import { type LinkRef, Prose, Sources, type Source, here } from "./bits";
import { Icon } from "./Icon";

export interface FindingData {
  id: number; title: string; detail: string; urgency: "urgent" | "soon" | "info"; state: string;
  kind: string; source: string; checked: string;
  due: string | null; due_day: string; due_month: string; due_label: string; overdue: boolean;
  sources: Source[];
  stay: (LinkRef & { start: string }) | null;
  urls: { done: string; dismiss: string; reopen: string };
}

const WHEN = { urgent: "Now", soon: "Soon", info: "Note" };

/** Something to do before a trip, with why and where it came from. */
export function Finding({ f }: { f: FindingData }) {
  const next = { next: here() };
  return (
    <li className={`finding urgency-${f.urgency}`}>
      <span className="when">{f.due ? <><b>{f.due_day}</b>{f.due_month}</> : WHEN[f.urgency]}</span>
      <div>
        <h3>{f.title}</h3>
        <div className="meta">
          {f.due && (f.overdue ? <span className="hot">Was due {f.due_label}</span> : <>By {f.due_label}</>)}
          {f.due && f.stay && " · "}
          {f.stay ? <>For <a href={f.stay.url}>{f.stay.label}</a>, {f.stay.start}</> : !f.due && f.kind}
        </div>
        <details>
          <summary>{f.sources.length ? "Why, and sources" : "Why"}</summary>
          <Prose text={f.detail} />
          <div className="small muted">
            {f.kind} · {f.source}, checked {f.checked}{f.sources.length > 0 && " · "}<Sources list={f.sources} />
          </div>
        </details>
      </div>
      <div className="finding-actions">
        {f.state === "open" ? (
          <>
            <PostButton to={f.urls.done} data={next} className="tick link" title="Done" aria-label={`Done: ${f.title}`}>
              <Icon name="tick" /><span>Done</span>
            </PostButton>
            <PostButton to={f.urls.dismiss} data={next} className="tick drop link" title="Not relevant" aria-label={`Not relevant: ${f.title}`}>
              <Icon name="close" />
            </PostButton>
          </>
        ) : (
          <PostButton to={f.urls.reopen} data={next} className="link">Put back</PostButton>
        )}
      </div>
    </li>
  );
}

export function Findings({ list }: { list: FindingData[] }) {
  return <ul className="findings plain">{list.map((f) => <Finding key={f.id} f={f} />)}</ul>;
}
