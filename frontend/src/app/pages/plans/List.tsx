import { useMemo } from "react";
import { DeleteButton, Out, PageHead, type PersonRef, Who } from "@/components/bits";
import { FilterBar, passes, useFilters } from "@/components/filters";
import { t, T, tn } from "../../../i18n";

interface StayRow {
  id: number; person: PersonRef; year: number; start: string; end: string; dates: string; nights: number | null; about: boolean;
  level: "busy" | "location" | "details" | "full" | "owner"; overlap: boolean;
  where: string | null; country: string; status: string | null; status_label: string; url: string | null;
  title: string; category: string; category_label: string; companions: string[];
  events: { title: string; dates: string }[]; shared: boolean; edit_url: string | null; delete_url: string | null;
}
interface EventRow {
  id: number; title: string; link: string; dates: string; person: PersonRef; place: string; category: string;
  category_label: string; start: string; end: string; url: string; edit_url: string | null; delete_url: string | null;
}
interface Props { stays: StayRow[]; events: EventRow[]; people: PersonRef[]; today: string }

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
                  : s.url ? <a href={s.url}>{t("View")}</a> : <span className="muted">{t("Away")}</span>}
                {s.overlap && <span className="pill overlap-pill" title={t("A friend plans to be here or close by at the same time")}>{t("overlap")}</span>}
                {s.events.map((e) => <span key={e.title + e.dates}><br /><span className="muted small">◆ {e.title} ({e.dates})</span></span>)}
              </td>
              <td className="cat">{seesDetails(s) ? <span className={`pill cat-${s.category}`}>{s.category_label}</span> : <span className="muted">—</span>}</td>
              <td className="status">{s.status_label}{s.shared && <span className="shared-mark" title={t("Visible to people who follow you")}> · {t("shared")}</span>}</td>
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

export default function List({ stays, events, people, today }: Props) {
  const [filters, setFilters] = useFilters();
  const shown = useMemo(
    () => stays.filter((s) => passes(filters, { person: s.person.id, start: s.start, end: s.end, category: s.category, status: s.status, overlap: s.overlap, text: `${s.title} ${s.where ?? ""} ${s.country} ${s.events.map((e) => e.title).join(" ")}` })),
    [stays, filters]);
  const loose = useMemo(
    () => events.filter((e) => !filters.overlapping && passes({ ...filters, status: [] }, { person: e.person.id, start: e.start, end: e.end, category: e.category, text: `${e.title} ${e.place}` })),
    [events, filters]);
  // Looking at a set of dates means looking at all of it; otherwise what's over is folded away.
  const dated = !!(filters.start || filters.end);
  const ahead = dated ? shown : shown.filter((s) => s.end >= today);
  const past = dated ? [] : shown.filter((s) => s.end < today).reverse();
  return (
    <>
      <PageHead title={t("Stays")}><a className="button" href="/stays/new/">{t("+ Add a stay")}</a></PageHead>
      {/* Only people with something of their own here: a name that could match nothing is no filter. */}
      <FilterBar people={people.filter((p) => stays.some((s) => s.person.id === p.id) || events.some((e) => e.person.id === p.id))}
        filters={filters} onChange={setFilters} shown={shown.length} total={stays.length} />
      {shown.length === 0 && (
        <p className="empty">
          {stays.length ? t("No stays match these filters.") : <><T text="No stays yet. <a>Add one</a>." a={<a href="/stays/new/" />} /></>}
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
            <table className="stays">
              <tbody>
                {loose.map((e) => (
                  <tr key={e.id} data-opens={e.url}>
                    <td className="nowrap">{e.dates}</td>
                    <td><Who person={e.person} /></td>
                    <td>{e.place || "—"}</td>
                    <td><a href={e.url}>{e.title}</a>{e.link && <> · <Out href={e.link}>{t("Website")}</Out></>}</td>
                    <td><span className={`pill cat-${e.category}`}>{e.category_label}</span></td>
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
