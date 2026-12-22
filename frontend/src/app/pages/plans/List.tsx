import { useMemo } from "react";
import { DeleteButton, Out, PageHead, type PersonRef, Who, plural } from "@/components/bits";
import { FilterBar, passes, useFilters } from "@/components/filters";

interface StayRow {
  id: number; person: PersonRef; year: number; start: string; end: string; dates: string; nights: number | null; about: boolean;
  level: "busy" | "location" | "details" | "full" | "owner"; overlap: boolean;
  where: string | null; country: string; status: string | null; status_label: string; url: string | null;
  title: string; category: string; category_label: string; companions: string[];
  events: { title: string; dates: string }[]; shared: boolean; edit_url: string | null; delete_url: string | null;
}
interface EventRow {
  id: number; title: string; link: string; dates: string; person: PersonRef; place: string; category: string;
  category_label: string; start: string; end: string; edit_url: string | null; delete_url: string | null;
}
interface Props { stays: StayRow[]; events: EventRow[]; people: PersonRef[]; today: string }

const seesDetails = (s: StayRow) => s.level !== "busy" && s.level !== "location";

function Table({ rows }: { rows: StayRow[] }) {
  return (
    <div className="table-wrap">
      <table className="stays stay-cards">
        <thead><tr><th>Dates</th><th>Who</th><th>Where</th><th>What</th><th>Category</th><th>Status</th><th><span className="sr">Actions</span></th></tr></thead>
        <tbody>
          {rows.map((s) => (
            <tr key={s.id} className={`${s.status ? `status-${s.status}` : ""}${s.overlap ? " has-overlap" : ""}`}>
              <td className="nowrap dates">{s.dates}{s.nights !== null && <><br /><span className="muted small">{s.about && "~"}{plural(s.nights, "night")}</span></>}</td>
              <td className="nowrap who"><Who person={s.person} />{s.companions.map((c) => <span key={c}><br /><span className="muted small">+ {c}</span></span>)}</td>
              <td className="where">{s.where ? <>{s.where}{s.country && <> <span className="muted">{s.country}</span></>}</> : <span className="muted">—</span>}</td>
              <td className="what">
                {seesDetails(s) ? <a href={s.url!}>{s.title || s.where || "—"}</a>
                  : s.url ? <a href={s.url}>View</a> : <span className="muted">Away</span>}
                {s.overlap && <span className="pill overlap-pill" title="A friend plans to be here at the same time">overlap</span>}
                {s.events.map((e) => <span key={e.title + e.dates}><br /><span className="muted small">◆ {e.title} ({e.dates})</span></span>)}
              </td>
              <td className="cat">{seesDetails(s) ? <span className={`pill cat-${s.category}`}>{s.category_label}</span> : <span className="muted">—</span>}</td>
              <td className="status">{s.status_label}{s.shared && <span className="shared-mark" title="Visible to people who follow you"> · shared</span>}</td>
              <td className="actions nowrap">
                {s.edit_url && <a href={s.edit_url}>Edit</a>}
                {s.delete_url && <DeleteButton to={s.delete_url} ask={`Delete ${s.title || s.where || "this stay"} and its events?`} />}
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
    () => stays.filter((s) => passes(filters, { person: s.person.id, start: s.start, end: s.end, category: s.category, status: s.status, overlap: s.overlap })),
    [stays, filters]);
  const loose = useMemo(
    () => events.filter((e) => !filters.overlapping && passes({ ...filters, status: [] }, { person: e.person.id, start: e.start, end: e.end, category: e.category })),
    [events, filters]);
  // Looking at a set of dates means looking at all of it; otherwise what's over is folded away.
  const dated = !!(filters.start || filters.end);
  const ahead = dated ? shown : shown.filter((s) => s.end >= today);
  const past = dated ? [] : shown.filter((s) => s.end < today).reverse();
  return (
    <>
      <PageHead title="Stays"><a className="button" href="/stays/new/">+ Add a stay</a></PageHead>
      <FilterBar people={people} filters={filters} onChange={setFilters} shown={shown.length} total={stays.length} />
      {shown.length === 0 && (
        <p className="empty">
          {stays.length ? "No stays match these filters." : <>No stays yet. <a href="/stays/new/">Add one</a>.</>}
        </p>
      )}
      {ahead.length > 0 ? <ByYear rows={ahead} /> : shown.length > 0 && <p className="muted">Nothing coming up.</p>}
      {past.length > 0 && (
        <details className="past" open={ahead.length === 0}>
          <summary><h2>Past</h2> <span className="muted">{plural(past.length, "stay")}</span></summary>
          <ByYear rows={past} />
        </details>
      )}
      {loose.length > 0 && (
        <>
          <h2>Events outside a stay</h2>
          <div className="table-wrap">
            <table className="stays">
              <tbody>
                {loose.map((e) => (
                  <tr key={e.id}>
                    <td className="nowrap">{e.dates}</td>
                    <td><Who person={e.person} /></td>
                    <td>{e.place || "—"}</td>
                    <td>{e.link ? <Out href={e.link}>{e.title}</Out> : e.title}</td>
                    <td><span className={`pill cat-${e.category}`}>{e.category_label}</span></td>
                    <td className="actions nowrap">
                      {e.edit_url && <a href={e.edit_url}>Edit</a>}
                      {e.delete_url && <DeleteButton to={e.delete_url} ask={`Delete ${e.title}?`} />}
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
