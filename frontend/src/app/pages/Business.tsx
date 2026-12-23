/* The owner's figures: how the business is doing, from the app's own records.
   Superusers only, so it is in English and not in the menu. */
import "../../styles/whatson.css";

type Figures = Record<string, number | string | null | Record<string, number>>;
interface Props { now: Figures; weeks: (Figures & { week: string })[] }

const pct = (v: unknown) => (typeof v === "number" ? `${Math.round(v * 100)}%` : "n/a");
const num = (v: unknown) => (typeof v === "number" ? v.toLocaleString("en") : "n/a");

export default function Business({ now, weeks }: Props) {
  const via = now.joined_via as Record<string, number>;
  const tiles: [string, string, string][] = [
    ["New accounts this week", num(now.new_week), `${num(now.new_week_before)} the week before`],
    ["Activated", pct(now.activation), `${num(now.activated)} of ${num(now.activation_cohort)} week-old accounts added a stay or an adventure`],
    ["Active travellers", num(now.active_month), `of ${num(now.accounts)} accounts, signed in within 30 days`],
    ["Came back this week", pct(now.came_back), `${num(now.came_back_week)} of ${num(now.older_accounts)} accounts older than a month`],
    ["Signed up through a link", pct(now.by_link), `last 30 days: ${via.invite ?? 0} invited, ${via.follow ?? 0} follow link, ${via.adventure ?? 0} adventure link`],
    ["Paying", num(now.paying), `${pct(now.paying_share)} of active; ${num(now.past_due)} with payment due`],
    ["Research cost this month", `$${num(now.research_usd_month)}`, now.research_usd_per_payer === null ? "no paying accounts yet" : `$${num(now.research_usd_per_payer)} per paying account`],
    ["Meetups, last 30 days", num(now.meetups_month), `${num(now.meetup_joins_month)} people joined one`],
    ["Events, last 30 days", num(now.events_found_month), `found by research; ${num(now.events_added_month)} added by people, ${num(now.events_organiser_month)} by their organiser`],
    ["Partner links followed, last 30 days", num(now.partner_clicks_month), `by ${num(now.partner_clickers_month)} people`],
    ["Provider leads, last 30 days", num(now.provider_leads_month), `${num(now.featured_now)} featured events now`],
  ];
  const columns: [string, string, (v: unknown) => string][] = [
    ["New", "new_week", num], ["Activated", "activation", pct], ["Active", "active_month", num],
    ["Came back", "came_back", pct], ["By link", "by_link", pct], ["Paying", "paying", num], ["Research $", "research_usd_month", num],
  ];
  return (
    <>
      <h1>Business</h1>
      <p className="muted">Counts from the app&apos;s own records, as of {String(now.as_of)}. No names or places. The same figures go out with <code>manage.py business_report</code>.</p>
      <div className="biz-grid">
        {tiles.map(([label, value, note]) => (
          <div className="card" key={label}><span className="muted small">{label}</span><b>{value}</b><span className="small">{note}</span></div>
        ))}
      </div>
      <h2>Week by week</h2>
      {weeks.length === 0 ? <p className="muted">Nothing kept yet. The weekly report stores one row each time it runs.</p> : (
        <div className="card biz-table">
          <table>
            <thead><tr><th>Week of</th>{columns.map(([label]) => <th key={label}>{label}</th>)}</tr></thead>
            <tbody>{weeks.map((w) => <tr key={w.week}><td>{w.week}</td>{columns.map(([label, key, show]) => <td key={label}>{show(w[key])}</td>)}</tr>)}</tbody>
          </table>
        </div>
      )}
    </>
  );
}
