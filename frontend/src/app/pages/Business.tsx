/* The owner's figures: how the business is doing, from the app's own records.
   Superusers only, so it is in English and not in the menu. */
import "../../styles/whatson.css";

interface Source { source: string; campaign: string; signups: number; started: number; followed: number; paying: number }
type Figures = Record<string, number | string | null | Record<string, number> | Source[] | { source: string; joined: number }[]>;
interface Props { now: Figures; weeks: (Figures & { week: string })[]; demand_url: string }
const of = (part: number, whole: number) => (whole ? `${part} (${Math.round((100 * part) / whole)}%)` : "0");

const pct = (v: unknown) => (typeof v === "number" ? `${Math.round(v * 100)}%` : "n/a");
const counts = (v: unknown) => Object.entries((v ?? {}) as Record<string, number>).map(([k, n]) => `${k} ${n}`).join(", ");
const num = (v: unknown) => (typeof v === "number" ? v.toLocaleString("en") : "n/a");

export default function Business({ now, weeks, demand_url }: Props) {
  const via = now.joined_via as Record<string, number>;
  const funnel = (now.funnel ?? []) as Source[];
  const listed = (now.waiting_list_sources ?? []) as { source: string; joined: number }[];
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
    ["Team plan interest, in all", num(now.team_leads), `${counts(now.team_leads_by_kind)}; people: ${counts(now.team_leads_by_size)}`],
    ["Providers", num(now.providers), `${num(now.provider_events)} of their events coming up`],
    ["Featuring sold, last 30 days", num(now.feature_sales_month), `${num(now.feature_revenue_month)} taken`],
  ];
  const columns: [string, string, (v: unknown) => string][] = [
    ["New", "new_week", num], ["Activated", "activation", pct], ["Active", "active_month", num],
    ["Came back", "came_back", pct], ["By link", "by_link", pct], ["Paying", "paying", num], ["Research $", "research_usd_month", num],
  ];
  return (
    <>
      <h1>Business</h1>
      <p className="muted">Counts from the app&apos;s own records, as of {String(now.as_of)}. No names or places. The same figures go out with <code>manage.py business_report</code>. <a href={demand_url}>Where travellers are heading</a></p>
      <div className="biz-grid">
        {tiles.map(([label, value, note]) => (
          <div className="card" key={label}><span className="muted small">{label}</span><b>{value}</b><span className="small">{note}</span></div>
        ))}
      </div>
      <h2>What brought them</h2>
      <p className="muted small">Accounts made in the last 90 days, by the source named in the link they arrived by. Tag a link with <code>?utm_source=instagram&amp;utm_campaign=lisbon-reel</code>, on the homepage or the app.</p>
      {funnel.length === 0 ? <p className="muted">No accounts in the last 90 days.</p> : (
        <div className="card biz-table">
          <table>
            <thead><tr><th>Source</th><th>Signed up</th><th>Added a plan</th><th>Followed someone</th><th>Paying</th></tr></thead>
            <tbody>{funnel.map((r) => <tr key={`${r.source}/${r.campaign}`}><td>{r.source}{r.campaign && <span className="muted"> · {r.campaign}</span>}</td><td>{r.signups}</td><td>{of(r.started, r.signups)}</td><td>{of(r.followed, r.signups)}</td><td>{of(r.paying, r.signups)}</td></tr>)}</tbody>
          </table>
        </div>
      )}
      {listed.length > 0 && <p className="small">Waiting list, confirmed, last 90 days: {listed.map((r) => `${r.source} ${r.joined}`).join(", ")}</p>}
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
