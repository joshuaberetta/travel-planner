/* Drafts: stays and events proposed from outside (emails read by your AI assistant, for
   example). Nothing is in the plan until it is saved here. */
import { Pager, type PagerData } from "@/components/Pager";
import { Fragment } from "react";
import { PageHead } from "@/components/bits";
import { PostButton } from "@/lib/router";
import { t, route } from "../../i18n";

interface Draft {
  id: number; kind: string; heading: string; place: string; when: string; source: string; external_ref: string;
  details: { label: string; value: string }[]; warnings: string[];
  match: { label: string; when: string; reason: string; changes: { field: string; label: string; old: string; new: string }[] } | null;
  possible: { id: number; label: string; when: string }[];
  possible_why: string;
  problems: string[];
  confirm_url: string; discard_url: string;
}

export default function Drafts({ drafts, pager }: { drafts: Draft[]; pager?: PagerData | null }) {
  return (
    <>
      <PageHead title={t("Drafts")} />
      <p className="muted">{t("Stays and events proposed from emails and other sources (for example by your AI assistant). Nothing here is in your plan until you save it.")}</p>
      {drafts.map((d) => {
        const blocked = d.problems.length > 0;
        return (
          <section className="card draft" key={d.id}>
            <div className="card-head">
              <h2>{d.heading}</h2>
              <span className="pill">{d.kind === "booking" ? t("Booking") : d.kind === "event" ? t("Event") : t("Stay")}</span>
            </div>
            <dl className="facts">
              {d.place && <><dt>{t("Where")}</dt><dd>{d.place}</dd></>}
              <dt>{t("When")}</dt><dd>{d.when}</dd>
              {d.details.map((x) => <Fragment key={x.label}><dt>{x.label}</dt><dd>{x.value}</dd></Fragment>)}
              <dt>{t("Saving it")}</dt><dd>{d.match ? t("Updates “{label}”, which is already saved", { label: d.match.label }) : d.possible.length ? (d.possible_why === "journey" ? t("Your choice: it is the same journey at the same time as a saved booking, under another reference. It may be that booking, or a second ticket.") : t("Your choice: it has the same reference as a saved booking, and may be a change to it or another journey.")) : d.kind === "booking" ? t("Adds a new booking") : d.kind === "event" ? t("Adds a new event") : t("Adds a new stay")}</dd>
              {d.warnings.length > 0 && <><dt>{t("Check")}</dt><dd className="warn">{d.warnings.join(" ")}</dd></>}
              {d.source && <><dt>{t("From##where a draft came from")}</dt><dd>{d.source}{d.external_ref && <span className="muted small"> ({d.external_ref})</span>}</dd></>}
              {d.match && (
                <>
                  <dt>{t("Matches")}</dt>
                  <dd>
                    “{d.match.label}”, {d.match.when} <span className="muted small">({d.match.reason})</span>
                    {d.match.changes.length
                      ? <ul className="small">{d.match.changes.map((c) => <li key={c.field}>{c.label}: {route([String(c.old), String(c.new)])}</li>)}</ul>
                      : <div className="small muted">{t("No changes.")}</div>}
                  </dd>
                </>
              )}
              {d.possible.length > 0 && (
                <>
                  <dt>{t("Could be")}</dt>
                  <dd>{d.possible.map((p) => <div key={p.id}>“{p.label}”, {p.when}</div>)}</dd>
                </>
              )}
              {blocked && <><dt>{t("Problems")}</dt><dd className="error">{d.problems.join(" ")}</dd></>}
            </dl>
            <div className="form-actions">
              {d.possible.map((p) => (
                <PostButton key={p.id} to={d.confirm_url} data={{ match_id: String(p.id) }} className="button" disabled={blocked}>{t("Update “{label}”", { label: p.label })}</PostButton>
              ))}
              {d.possible.length === 0 && <PostButton to={d.confirm_url} className="button" disabled={blocked}>{d.match ? t("Update “{label}”", { label: d.match.label }) : t("Save")}</PostButton>}
              {(d.match || d.possible.length > 0) && <PostButton to={d.confirm_url} data={{ as_new: "1" }} className="button secondary" disabled={blocked}>{t("Save as new")}</PostButton>}
              <PostButton to={d.discard_url} className="button secondary">{t("Discard")}</PostButton>
            </div>
          </section>
        );
      })}
      <Pager pager={pager} label={t("More drafts")} />
      {drafts.length === 0 && <p className="empty">{t("No drafts waiting. Ask your AI assistant to “check my email for travel bookings” and they will show up here.")}</p>}
    </>
  );
}
