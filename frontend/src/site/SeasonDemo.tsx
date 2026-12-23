import { locale, t } from "../i18n";

/** A small, made-up example of the season bank: one place, month by month. What a paragraph
 * would say (when it's warm, when it's busy, when it's dear, what's on) drawn as one picture.
 * The figures are typical ones, for illustration. */

type Sky = "sun" | "cloud" | "rain";
type Verdict = "best" | "good" | "fine" | "avoid";

const HIGHS = [9, 10, 14, 20, 24, 27, 31, 33, 28, 23, 17, 12];
const SKY: Sky[] = ["cloud", "cloud", "sun", "sun", "sun", "rain", "rain", "sun", "rain", "sun", "sun", "cloud"];
const CROWDS = [1, 1, 2, 3, 2, 1, 2, 2, 1, 2, 3, 1];
const PRICES = [1, 1, 2, 3, 3, 1, 2, 2, 1, 2, 3, 2];
const VERDICT: Verdict[] = ["fine", "fine", "good", "best", "good", "fine", "avoid", "avoid", "fine", "good", "best", "fine"];

function SkyIcon({ kind }: { kind: Sky }) {
  return (
    <svg className={`sky ${kind}`} viewBox="0 0 24 24" aria-hidden="true">
      {kind === "sun" && <><circle cx="12" cy="12" r="4.2" /><path d="M12 3v2.5M12 18.5V21M3 12h2.5M18.5 12H21M5.6 5.6l1.8 1.8M16.6 16.6l1.8 1.8M5.6 18.4l1.8-1.8M16.6 7.4l1.8-1.8" /></>}
      {kind !== "sun" && <path d="M7 17a4 4 0 0 1-.6-7.95A5.5 5.5 0 0 1 17 8.5a4.25 4.25 0 0 1 .5 8.5z" />}
      {kind === "rain" && <path d="M8.5 19.5l-.8 2M12.5 19.5l-.8 2M16.5 19.5l-.8 2" />}
    </svg>
  );
}

/** Three bars, as many filled as the level. */
function Level({ n }: { n: number }) {
  return <span className="level">{[1, 2, 3].map((i) => <i key={i} className={i <= n ? "on" : undefined} />)}</span>;
}

export default function SeasonDemo() {
  const letter = new Intl.DateTimeFormat(locale(), { month: "narrow", timeZone: "UTC" });
  const months = HIGHS.map((_, m) => letter.format(Date.UTC(2027, m, 1)));
  // What's on: [first month, months long, name]
  const events: [number, number, string][] = [[2, 2, t("Cherry blossom")], [6, 1, t("Gion festival")], [10, 1, t("Autumn leaves")]];
  return (
    <figure className="season">
      <div className="season-card" role="img" aria-label={t("Kyoto through the year: at its best in April and November, hot and wet in July and August, quiet and cheap in winter.")}>
        <p className="season-place"><b>{t("Kyoto")}</b> <span>{t("month by month")}</span></p>
        <div className="season-grid" aria-hidden="true">
          <span className="season-row" />
          {months.map((m, i) => <b key={i} className={`m ${VERDICT[i]}`}>{m}</b>)}

          <span className="season-row">{t("Weather")}</span>
          {SKY.map((kind, i) => <span key={i} className="cell"><SkyIcon kind={kind} /><small>{HIGHS[i]}°</small></span>)}

          <span className="season-row">{t("Crowds")}</span>
          {CROWDS.map((n, i) => <span key={i} className="cell"><Level n={n} /></span>)}

          <span className="season-row">{t("Prices")}</span>
          {PRICES.map((n, i) => <span key={i} className="cell"><Level n={n} /></span>)}

          <span className="season-row">{t("What's on")}</span>
          {events.map(([from, long, name]) => <span key={name} className={from > 8 ? "on last" : from > 4 ? "on low" : "on"} style={{ gridColumn: `${from + 2} / span ${long}` }}><i>{name}</i></span>)}
        </div>
        <p className="season-key" aria-hidden="true">
          <span><i className="best" />{t("Best time")}</span>
          <span><i className="good" />{t("Good time")}</span>
          <span><i className="avoid" />{t("Better avoided")}</span>
        </p>
      </div>
      <figcaption className="muted small">{t("An example, with typical figures.")}</figcaption>
    </figure>
  );
}
