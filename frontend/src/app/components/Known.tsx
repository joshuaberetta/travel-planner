import { Fragment } from "react";
import { useSome } from "./some";
import { PostButton } from "../lib/router";
import { CopyField } from "./CopyField";
import { Dot, Linked, type LinkRef, type PersonRef, type Source, Prose, Sources, here } from "./bits";
import { language, T, t } from "../../i18n";

export interface KnownMatch {
  id: number; person: PersonRef; where: string; note: string; last_met: string; tags: string[]; reach_out: string;
  away: string; host: string; drafts: { label: string; text: string }[];
  status: string; status_label: string; snoozed: string; remind: string; remind_due: boolean;
  actions: { action: string; label: string }[]; action_url: string; notes_url: string;
  stay: LinkRef & { start: string };
}

/** People the owner knows near a stay, and whether they've been in touch. */
export function KnownMatches({ list }: { list: KnownMatch[] }) {
  const act = (m: KnownMatch, action: string, label: string) => (
    <PostButton to={m.action_url} data={{ action, next: here() }} className="link small">{label}</PostButton>
  );
  const some = useSome(list, (m) => m.person.name, 8, 9);
  return (
    <>{some.search}
    <ul className="known-matches">
      {some.rows.map((m) => (
        <li key={`${m.stay.url}${m.id}`} className={`status-${m.status}`}>
          <div>
            <Dot colour={m.person.colour} /><strong>{m.person.name}</strong>{" "}
            <span className="muted small">
              {m.where}{m.note && ` · ${m.note}`}{m.last_met && ` · ${t("last met {date}", { date: m.last_met })}`}
            </span>
            {m.away && <span className="pill away">{m.away}</span>}
            {m.host && <span className="pill host">{t("Could stay: {answer}", { answer: m.host })}</span>}
            {m.tags.map((tag) => <span key={tag} className="pill tag">{tag}</span>)}
          </div>
          <div className="small">
            {m.reach_out && <>{t("Reach out:")}{" "}<Linked text={m.reach_out} /> · </>}
            {m.status === "pending" ? (
              <>
                <span className="muted">{m.snoozed ? t("snoozed to {snoozed}", { snoozed: m.snoozed }) : m.remind_due ? t("time to reach out") : t("reminder {remind}", { remind: m.remind })}</span> ·{" "}
                {m.actions.map((a, i) => <Fragment key={a.action}>{i > 0 && " · "}{act(m, a.action, a.label)}</Fragment>)}
              </>
            ) : (
              <><span className="muted">{m.status_label}</span> {act(m, "undo", "undo")}</>
            )}
            {" "}· <a href={m.notes_url}>{t("notes")}</a>
          </div>
          {m.status === "pending" && m.drafts.length > 0 && (
            <details className="reach-draft small">
              <summary>{t("Draft a message")}</summary>
              <p className="muted">{t("Copy it and send it yourself: nothing is sent from here.")}</p>
              {m.drafts.map((d) => (
                <div key={d.label} className="draft"><strong>{d.label}</strong><CopyField value={d.text} label={d.label} /></div>
              ))}
            </details>
          )}
        </li>
      ))}
    </ul>
    {some.more}</>
  );
}

export interface Brief { id: number; title: string; checked: string; summary: string; on_the_side: string; by: string; sources: Source[] }

/** Practical notes on a place, shared by everyone planning to go there. */
export function Briefs({ list }: { list: Brief[] }) {
  return (
    <>
      {list.map((b) => (
        <details key={b.id} className="brief card">
          <summary>{b.title} <span className="muted small"><T text="checked {checked}" checked={b.checked} /></span></summary>
          <Prose text={b.summary} className="prose small" />
          {b.on_the_side && <><h3>{t("On the side")}</h3><Prose text={b.on_the_side} className="prose small" /></>}
          <p className="muted small">
            <T text="By the {by}, shared by everyone planning to go there. Prices are rough and change; check before relying on them." by={b.by} />
            {!language().startsWith("en") && <>{" "}{t("Written in English, as it is shared.")}</>}
            {b.sources.length > 0 && <>{" "}{t("Sources:")}{" "}<Sources list={b.sources} /></>}
          </p>
        </details>
      ))}
    </>
  );
}
