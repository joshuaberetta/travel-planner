/* Tailor-made trips: a placeholder for what is being built. Nothing here works yet. */
import { PageHead } from "@/components/bits";
import { Icon } from "@/components/Icon";
import "../../../styles/trips.css";

const STEPS: [string, string][] = [
  ["Say what you want", "Where, when, how many of you, what you care about and what you'd rather avoid. A budget, if you have one."],
  ["Vagemo drafts the trip", "A day-by-day plan built around local guides, family-run stays and small operators we've checked, in the right season."],
  ["We ask them for you", "You approve each message. Vagemo writes to the people in the plan, in their language, and brings back dates and prices."],
  ["You choose and book", "Change anything, then confirm. Everything lands in your trip: bookings, addresses, times and what to do before you go."],
];

export default function Tailor() {
  return (
    <div className="narrow tailor">
      <PageHead title="Tailor-made trips" />
      <p className="soon-badge"><Icon name="calendar" /> On the roadmap: not available yet</p>
      <p className="lede">A whole trip, put together for you from local guides and small businesses, instead of a package from a big tour company. More of what you pay stays where you travel.</p>
      <ol className="tailor-steps">
        {STEPS.map(([title, text], i) => (
          <li key={title} className="card"><span className="tailor-n">{i + 1}</span><div><h2>{title}</h2><p>{text}</p></div></li>
        ))}
      </ol>
      <section className="card">
        <h2>What it will cost</h2>
        <p>A small planning fee, shown before you confirm anything: a percentage of the trip Vagemo puts together. No mark-up hidden in the prices, and nothing to pay for a draft.</p>
        <p className="muted small">We're starting small, with a few places and partners we know. Until then, <a href="/ideas/">Where next</a> suggests places for your dates, and <a href="/decide/">Decide</a> lets you compare them.</p>
      </section>
    </div>
  );
}
