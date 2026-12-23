/* Where travellers on here are heading, as totals. For the people who run the site, so
   it is in English and not in the menu. */
import "../../styles/whatson.css";

interface Country { country: string; name: string; travellers: number; months: Record<string, number | null>; nights: number; lead_days: number; change: number | null }
interface Props {
  as_of: string; least: number; months: string[]; travellers: number | null; hidden_countries: number;
  countries: Country[];
  cities: { city: string; name: string; travellers: number }[];
  routes: { from: string; to: string; travellers: number }[];
}

const label = (m: string) => new Date(`${m}-15T12:00:00`).toLocaleDateString("en", { month: "short", year: "2-digit" });
const change = (n: number | null) => (n === null ? "" : n > 0 ? `+${n}` : String(n));

export default function Demand({ as_of, least, months, travellers, countries, cities, routes, hidden_countries }: Props) {
  return (
    <>
      <h1>Demand</h1>
      <p className="muted">
        Travellers with plans from {as_of} on, by where and when. Counts of people, never names or single trips; any group under {least} is left out
        {hidden_countries > 0 && ` (${hidden_countries} ${hidden_countries === 1 ? "country is" : "countries are"} hidden for that reason)`}.{" "}
        <a href="?format=csv">Download as CSV</a>
      </p>
      <p className="card office-detail">For your own use: where to look for providers and what to research. The privacy policy says data isn&apos;t sold, so nothing here should go to anyone outside the business until that policy changes and people have been told.</p>
      <div className="biz-grid">
        <div className="card"><span className="muted small">Travellers with plans ahead</span><b>{travellers === null ? `under ${least}` : travellers.toLocaleString("en")}</b><span className="small">in the next {months.length} months</span></div>
        <div className="card"><span className="muted small">Countries shown</span><b>{countries.length}</b><span className="small">with {least} travellers or more</span></div>
      </div>
      <h2>By country and month</h2>
      {countries.length === 0 ? <p className="muted">No country has {least} travellers heading there yet.</p> : (
        <div className="card biz-table">
          <table>
            <thead><tr><th>Country</th><th>Travellers</th><th>4 weeks</th>{months.map((m) => <th key={m}>{label(m)}</th>)}<th>Nights</th><th>Planned ahead</th></tr></thead>
            <tbody>{countries.map((c) => (
              <tr key={c.country}><td>{c.name}</td><td>{c.travellers}</td><td>{change(c.change)}</td>
                {months.map((m) => <td key={m}>{c.months[m] ?? <span className="muted">·</span>}</td>)}
                <td>{c.nights}</td><td>{c.lead_days} days</td></tr>
            ))}</tbody>
          </table>
        </div>
      )}
      <p className="muted small">Months count travellers whose stay starts then (or is under way now). A dot is fewer than {least}. Nights and planned-ahead are medians. “4 weeks” is the change in travellers since the totals kept about four weeks ago.</p>
      {cities.length > 0 && <>
        <h2>Cities</h2>
        <div className="card biz-table"><table><thead><tr><th>City</th><th>Country</th><th>Travellers</th></tr></thead>
          <tbody>{cities.map((c) => <tr key={`${c.city}${c.name}`}><td>{c.city}</td><td>{c.name}</td><td>{c.travellers}</td></tr>)}</tbody></table></div>
      </>}
      {routes.length > 0 && <>
        <h2>From home to destination</h2>
        <div className="card biz-table"><table><thead><tr><th>Home country</th><th>Heading to</th><th>Travellers</th></tr></thead>
          <tbody>{routes.map((r) => <tr key={`${r.from}${r.to}`}><td>{r.from}</td><td>{r.to}</td><td>{r.travellers}</td></tr>)}</tbody></table></div>
      </>}
    </>
  );
}
