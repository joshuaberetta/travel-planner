/* Tailor-made trips: a placeholder for what is being built. Nothing here works yet. */
import { PageHead } from "@/components/bits";
import { Icon } from "@/components/Icon";
import "../../../styles/trips.css";
import { msg, t, T } from "../../../i18n";

const STEPS: [string, string][] = [
  [msg("Say what you want"), msg("Where, when, how many of you, what you care about and what you'd rather avoid. A budget, if you have one.")],
  [msg("Vagemo drafts the trip"), msg("A day-by-day plan built around local guides, family-run stays and small operators we've checked, in the right season.")],
  [msg("We ask them for you"), msg("You approve each message. Vagemo writes to the people in the plan, in their language, and brings back dates and prices.")],
  [msg("You choose and book"), msg("Change anything, then confirm. Everything lands in your trip: bookings, addresses, times and what to do before you go.")],
];

export default function Tailor() {
  return (
    <div className="narrow tailor">
      <PageHead title={t("Tailor-made trips")} />
      <p className="soon-badge"><Icon name="calendar" />{" "}{t("On the roadmap: not available yet")}</p>
      <p className="lede">{t("A whole trip, put together for you from local guides and small businesses, instead of a package from a big tour company. More of what you pay stays where you travel.")}</p>
      <ol className="tailor-steps">
        {STEPS.map(([title, text], i) => (
          <li key={title} className="card"><span className="tailor-n">{i + 1}</span><div><h2>{t(title)}</h2><p>{t(text)}</p></div></li>
        ))}
      </ol>
      <section className="card">
        <h2>{t("What it will cost")}</h2>
        <p>{t("A small planning fee, shown before you confirm anything: a percentage of the trip Vagemo puts together. No mark-up hidden in the prices, and nothing to pay for a draft.")}</p>
        <p className="muted small"><T text="We're starting small, with a few places and partners we know. Until then, <a>Where next</a> suggests places for your dates, and <a2>Decide</a2> lets you compare them." a={<a href="/ideas/" />} a2={<a href="/decide/" />} /></p>
      </section>
    </div>
  );
}
