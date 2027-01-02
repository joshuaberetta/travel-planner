import { useMemo } from "react";
import { DeleteButton, Out, PageHead, type PersonRef, Who } from "@/components/bits";
import { FilterBar, NothingShown, usePlans } from "@/components/filters";
import { type Filters, type Hidden, type Kept, leftOut, passes } from "@/components/plansview";
import type { Place } from "../../types";
import { t, T, tn } from "../../../i18n";

interface StayRow {
  id: number; person: PersonRef; year: number; start: string; end: string; dates: string; nights: number | null; about: boolean;
  level: "busy" | "location" | "details" | "full" | "owner"; overlap: boolean;
  where: string | null; country: string; status: string | null; status_label: string; url: string | null;
  title: string; category: string; category_label: string; companions: string[]; companion_ids: number[]; place: Place | null;
  events: { title: string; dates: string }[]; shared: boolean; people_only?: boolean; edit_url: string | null; delete_url: string | null;
}
interface EventRow {
  id: number; title: string; link: string; dates: string; person: PersonRef; place: string; category: string;
  category_label: string; start: string; end: string; url: string; edit_url: string | null; delete_url: string | null;
}
interface Props { stays: StayRow[]; events: EventRow[]; people: PersonRef[]; today: string; me: number | null; saved: Kept | null }

const seesDetails = (s: StayRow) => s.level !== "busy" && s.level !== "location";

function Table({ rows }: { rows: StayRow[] }) {
  return (
    <div className="table-wrap">
      <table className="stays stay-cards">
        <thead><tr><th>{t("Dates")}</th><th>{t("Who")}</th><th>{t("Where")}</th><th>{t("What")}</th><th>{t("Category")}</th><th>{t("Status")}</th><th><span className="sr">{t("Actions")}</span></th></tr></thead>
        <tbody>
          {rows.map((s) => (
            <tr key={s.id} data-opens={s.url ?? undefined} className={`${s.status ? `status-${s.status}` : ""}${s.overlap ? " has-overlap" : ""}`}>
              <td className="nowrap dates">{s.dates}{s.nights !== null && <><br /><span className="muted small">{s.about && "~"}{tn("{n} night", "{n} nights", s.nights)}</span></>}</td>
              <td className="nowrap who"><Who person={s.person} />{s.companions.map((c) => <span key={c}><br />{" "}<span className="muted small">+ {c}</span></span>)}</td>
              <td className="where">{s.where ? <>{s.where}{s.country && <> <span className="muted">{s.country}</span></>}</> : <span className="muted">—</span>}</td>
              <td className="what">
                {seesDetails(s) ? <a href={s.url!}>{s.title || s.where || "—"}</a>
                  : s.url ? <a href={s.url}>{s.where || t("Away")}</a> : <span className="muted">{t("Away")}</span>}
                {s.overlap && <span className="pill overlap-pill" title={t("A friend plans to be here or close by at the same time")}>{t("overlap")}</span>}
                {s.events.map((e) => <span key={e.title + e.dates}><br /><span className="muted small">◆ {e.title} ({e.dates})</span></span>)}
              </td>
              <td className="cat">{seesDetails(s) ? <span className={`pill cat-${s.category}`}>{s.category_label}</span> : <span className="muted">—</span>}</td>
              <td className="status">{s.status_label}{s.shared && <span className="shared-mark" title={t("Visible to people who follow you")}> · {t("shared")}</span>}{s.people_only && <span className="shared-mark" title={t("Visible only to the people on it")}> · {t("shared with the people on it")}</span>}</td>
              <td className="actions nowrap">
                {s.edit_url && <a href={s.edit_url}>{t("Edit")}</a>}
                {s.delete_url && <DeleteButton to={s.delete_url} ask={t("Delete {title} and its events?", { title: s.title || s.where || t("this stay") })} />}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function ByYear({ rows }: { rows: StayRow[] }) {
  const years = [...new Set(rows.map((s) => s.year))];
  return <>{years.map((y) => <section key={y}><h2>{y}</h2><Table rows={rows.filter((s) => s.year === y)} /></section>)}</>;
}

/** The rows to show, and how much is left out. What is over is folded away here, not left out. */
function sift(stays: StayRow[], events: EventRow[], f: Filters, ids: Set<number>, today: string) {
  const all = { ...f, past: true };
  let ideas = 0;
  const theirs = stays.filter((s) => ids.has(s.person.id) || s.companion_ids.some((id) => ids.has(id)));
  const shown = theirs.filter((s) => {
    if (!passes(f, { ...s, text: `${s.title} ${s.where ?? ""} ${s.country} ${s.events.map((e) => e.title).join(" ")}` })) return false;
    if (!leftOut(all, today, s)) return true;
    ideas += 1;
    return false;
  });
  const loose = events.filter((e) => ids.has(e.person.id) && !f.overlapping && passes({ ...f, status: [] }, { start: e.start, end: e.end, category: e.category, text: `${e.title} ${e.place}` }));
  return { shown, loose, ideas, total: theirs.length };
}

export default function List({ stays, events, people, today, me, saved }: Props) {
  const source = useMemo(() => ({
    me, today,
    // Only people with something of their own here: a name that could match nothing is no choice.
    people: people.filter((p) => p.id === me || stays.some((s) => s.person.id === p.id) || events.some((e) => e.person.id === p.id)),
    stays: stays.map((s) => ({ ...s, person: s.person.id, companions: s.companion_ids.map((id) => ({ id })) })),
  }), [stays, events, people, today, me]);
  const plans = usePlans("list", source, saved);
  const { filters, ids, order } = plans;
  const { shown, loose, ideas, total } = useMemo(() => sift(stays, events, filters, ids, today), [stays, events, filters, ids, today]);
  const hidden: Hidden = { ideas, past: 0, people: order.length - ids.size };
  // Looking at a set of dates means looking at all of it; otherwise what's over is folded away.
  const dated = !!(filters.start || filters.end);
  const ahead = dated ? shown : shown.filter((s) => s.end >= today);
  const past = dated ? [] : shown.filter((s) => s.end < today).reverse();
  return (
    <>
      <PageHead title={t("Stays")}><a className="button" href="/stays/new/">{t("+ Add a stay")}</a></PageHead>
      <FilterBar plans={plans} hidden={hidden} shown={shown.length} total={total} />
      {shown.length === 0 && (
        <p className="empty">
          {stays.length ? <NothingShown plans={plans} hidden={hidden} /> : <><T text="No stays yet. <a>Add one</a>." a={<a href="/stays/new/" />} /></>}
        </p>
      )}
      {ahead.length > 0 ? <ByYear rows={ahead} /> : shown.length > 0 && <p className="muted">{t("Nothing coming up.")}</p>}
      {past.length > 0 && (
        <details className="past" open={ahead.length === 0}>
          <summary><h2>{t("Past")}</h2> <span className="muted">{tn("{n} stay", "{n} stays", past.length)}</span></summary>
          <ByYear rows={past} />
        </details>
      )}
      {loose.length > 0 && (
        <>
          <h2>{t("Events outside a stay")}</h2>
          <div className="table-wrap">
            <table className="stays stay-cards">
              <tbody>
                {loose.map((e) => (
                  <tr key={e.id} data-opens={e.url}>
                    <td className="nowrap dates">{e.dates}</td>
                    <td className="nowrap who"><Who person={e.person} /></td>
                    <td className="where">{e.place || "—"}</td>
                    <td className="what"><a href={e.url}>{e.title}</a>{e.link && <> · <Out href={e.link}>{t("Website")}</Out></>}</td>
                    <td className="cat"><span className={`pill cat-${e.category}`}>{e.category_label}</span></td>
                    <td className="actions nowrap">
                      {e.edit_url && <a href={e.edit_url}>{t("Edit")}</a>}
                      {e.delete_url && <DeleteButton to={e.delete_url} ask={t("Delete {title}?", { title: e.title })} />}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </>
  );
}
