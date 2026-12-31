import { PostButton } from "../lib/router";
import { type LinkRef, Prose, Sources, type Source, here } from "./bits";
import { Icon } from "./Icon";
import { msg, t, T } from "../../i18n";

export interface FindingData {
  id: number; url: string; title: string; detail: string; urgency: "urgent" | "soon" | "info"; state: string;
  kind: string; source: string; checked: string;
  due: string | null; due_day: string; due_month: string; due_label: string; overdue: boolean;
  sources: Source[];
  stay: (LinkRef & { start: string }) | null;
  /** What the reader's own vaccinations or visas say to it; on their own pages only. */
  health?: { name: string; state: string; says: string }[];
  about?: "visas";
  own?: boolean; trip?: LinkRef | null;
  urls: { done: string; dismiss: string; reopen: string; edit?: string };
}

const WHEN = { urgent: msg("Now"), soon: msg("Soon"), info: msg("Note") };

/** Something to do before a trip, with why and where it came from. */
export function Finding({ f }: { f: FindingData }) {
  const next = { next: here() };
  return (
    <li data-opens={f.url} className={`finding urgency-${f.urgency}`}>
      <span className={f.due ? "when" : "when word"}>{f.due ? <><b>{f.due_day}</b>{f.due_month}</> : t(WHEN[f.urgency])}</span>
      <div>
        <h3><a href={f.url}>{f.title}</a></h3>
        <div className="meta">
          {f.due && (f.overdue ? <span className="hot"><T text="Was due {due_label}" due_label={f.due_label} /></span> : <><T text="By {due_label}" due_label={f.due_label} /></>)}
          {f.due && f.stay && " · "}
          {f.stay ? <><T text="For <a>{label}</a>, {start}" a={<a href={f.stay.url} />} label={f.stay.label} start={f.stay.start} /></> : !f.due && !f.own && f.kind}
          {f.due && !f.stay && f.trip && " · "}
          {!f.stay && f.trip && <T text="For <a>{label}</a>" a={<a href={f.trip.url} />} label={f.trip.label} />}
        </div>
        {f.health && (
          <ul className="vx-says">
            {f.health.map((h) => <li key={h.name}><b dir="auto">{h.name}</b> <span className={`vx-state ${h.state}`}>{h.says}</span></li>)}
            <li>{f.about === "visas" ? <a className="small" href="/visas/">{t("Your visas")}</a> : <a className="small" href="/vaccinations/">{t("Your vaccinations")}</a>}</li>
          </ul>
        )}
        {f.own ? (
          <>
            {f.detail && <details><summary>{t("Your note")}</summary><Prose text={f.detail} /></details>}
          </>
        ) : (
        <details>
          <summary>{f.sources.length ? t("Why, and sources") : t("Why")}</summary>
          <Prose text={f.detail} />
          <div className="small muted">
            <T text="{kind} · {source}, checked {checked}" kind={f.kind} source={f.source} checked={f.checked} />{f.sources.length > 0 && " · "}<Sources list={f.sources} />
          </div>
        </details>
        )}
      </div>
      <div className="finding-actions">
        {f.state === "open" ? (
          <>
            <PostButton to={f.urls.done} data={next} className="tick link" title={t("Done")} aria-label={t("Done: {title}", { title: f.title })}>
              <Icon name="tick" /><span>{t("Done")}</span>
            </PostButton>
            {f.own && f.urls.edit ? <a className="link small" href={f.urls.edit}>{t("Edit")}</a> : (
              <PostButton to={f.urls.dismiss} data={next} className="tick drop link" title={t("Not relevant")} aria-label={t("Not relevant: {title}", { title: f.title })}>
                <Icon name="close" />
              </PostButton>
            )}
          </>
        ) : (
          <PostButton to={f.urls.reopen} data={next} className="link">{t("Put back")}</PostButton>
        )}
      </div>
    </li>
  );
}

export function Findings({ list }: { list: FindingData[] }) {
  return <ul className="findings plain">{list.map((f) => <Finding key={f.id} f={f} />)}</ul>;
}
