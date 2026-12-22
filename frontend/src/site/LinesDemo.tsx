import { useEffect, useRef, useState } from "react";

/** A small, made-up example of the travel lines: your line splits into one
 * branch per option and joins again at the next fixed stay. A friend's line
 * meets one of the branches. Pick an option to see the year that way. */

const YOU = "#3568cf";
const TOMAS = "#e58fb1";

type Stop = { x: number; name: string; when: string };
type Option = { key: string; name: string; y: number; stops: Stop[]; nights: string; meets: string; catch: string };

const OPTIONS: Option[] = [
  {
    key: "italy", name: "Italy", y: 52,
    stops: [{ x: 300, name: "Bologna", when: "3 weeks" }, { x: 420, name: "Dolomites", when: "4 weeks" }],
    nights: "52 nights, 2 places", meets: "Nobody you follow", catch: "Uses 52 of your 61 Schengen days",
  },
  {
    key: "spain", name: "Spain", y: 128,
    stops: [{ x: 300, name: "Valencia", when: "4 weeks" }, { x: 420, name: "Picos de Europa", when: "3 weeks" }],
    nights: "51 nights, 2 places", meets: "Tomas, in Valencia", catch: "Hot in July: mountains second",
  },
  {
    key: "colombia", name: "Colombia", y: 204,
    stops: [{ x: 360, name: "Medellín", when: "7 weeks" }],
    nights: "50 nights, 1 place", meets: "Nobody you follow", catch: "No Schengen days used; a long flight",
  },
];

const SPLIT = 196;
const JOIN = 524;
const MID = 128;

/** From the trunk out to the branch's height, along it, and back in. */
function branch(y: number) {
  const bend = 46;
  if (y === MID) return `M${SPLIT} ${MID} H${JOIN}`;
  return `M${SPLIT} ${MID} C${SPLIT + bend} ${MID} ${SPLIT + bend} ${y} ${SPLIT + bend * 2} ${y} H${JOIN - bend * 2} C${JOIN - bend} ${y} ${JOIN - bend} ${MID} ${JOIN} ${MID}`;
}

export default function LinesDemo() {
  const [picked, setPicked] = useState("spain");
  const option = OPTIONS.find((o) => o.key === picked)!;
  // On a phone the drawing is wider than the card: start at the choice, not at May.
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = scroll.current;
    if (el && el.scrollWidth > el.clientWidth) el.scrollLeft = (el.scrollWidth - el.clientWidth) * 0.55;
  }, []);
  const meeting = picked === "spain";
  // Tomas comes up from his own stay to Valencia and leaves again.
  const tomas = meeting
    ? "M150 236 C210 236 236 236 252 200 S 276 135 300 135 H330 C352 135 356 236 400 236 H700"
    : "M150 236 H700";

  return (
    <div className="lines">
      <div className="lines-pick" role="group" aria-label="Option to look at">
        <span>June and July:</span>
        {OPTIONS.map((o) => (
          <button key={o.key} type="button" aria-pressed={o.key === picked} onClick={() => setPicked(o.key)}>{o.name}</button>
        ))}
      </div>
      <div className="scroll" ref={scroll} tabIndex={0} role="group" aria-label="Travel lines example">
        <svg viewBox="0 0 720 262" role="img" aria-label={`Travel lines, with ${option.name} in focus: Athens, then ${option.stops.map((s) => s.name).join(", then ")}, then Tbilisi. ${option.meets === "Nobody you follow" ? "" : `Meets ${option.meets}.`}`}>
          {/* Months */}
          {[["May", 60], ["June", 196], ["July", 360], ["August", 524]].map(([m, x]) => (
            <g key={m}>
              <line x1={x} y1={18} x2={x} y2={250} stroke="#dfe8f5" strokeWidth={1} />
              <text x={Number(x) + 6} y={14} className="when">{m}</text>
            </g>
          ))}

          {/* Tomas */}
          <path className="track draw" pathLength={1} d={tomas} stroke={TOMAS} strokeWidth={5} style={{ strokeWidth: 5 }} />
          <text x={22} y={240} className="strong">Tomas</text>
          <circle className="stop" cx={150} cy={236} r={5.5} />
          <text x={150} y={256} textAnchor="middle" className="when">Lisbon</text>

          {/* You: the trunk before and after */}
          <path className="track draw" pathLength={1} d={`M84 ${MID} H${SPLIT}`} stroke={YOU} />
          <path className="track draw" pathLength={1} d={`M${JOIN} ${MID} H700`} stroke={YOU} />
          <text x={22} y={MID + 4} className="strong">You</text>

          {/* The options */}
          {OPTIONS.map((o) => (
            <path key={o.key} className={`track branch pop${o.key === picked ? "" : " off"}`} d={branch(o.y)} stroke={YOU} onClick={() => setPicked(o.key)} style={{ cursor: "pointer" }} />
          ))}
          {OPTIONS.map((o) => (
            <g key={o.key} className={`stops pop${o.key === picked ? "" : " off"}`} onClick={() => setPicked(o.key)} style={{ cursor: "pointer" }}>
              {o.stops.map((s) => (
                <g key={s.name}>
                  {meeting && s.name === "Valencia"
                    ? <rect className="meet" x={s.x - 9} y={o.y - 9} width={18} height={25} rx={9} />
                    : <circle className="stop" cx={s.x} cy={o.y} r={6} />}
                  <text x={s.x} y={o.y - 15} textAnchor="middle" className={o.key === picked ? "strong" : undefined}>{s.name}</text>
                  {o.key === picked && <text x={s.x} y={o.y + (meeting && s.name === "Valencia" ? 34 : 24)} textAnchor="middle" className="when">{s.when}</text>}
                </g>
              ))}
            </g>
          ))}

          {/* Fixed points */}
          <circle className="stop" cx={120} cy={MID} r={6} />
          <text x={120} y={MID - 15} textAnchor="middle" className="strong">Athens</text>
          <text x={120} y={MID + 24} textAnchor="middle" className="when">until 5 June</text>
          <circle className="stop" cx={620} cy={MID} r={6} />
          <text x={620} y={MID - 15} textAnchor="middle" className="strong">Tbilisi</text>
          <text x={620} y={MID + 24} textAnchor="middle" className="when">from 1 August</text>
        </svg>
      </div>
      <dl className="lines-sum" aria-live="polite">
        <div><dt>{option.name}</dt><dd>{option.nights}</dd></div>
        <div><dt>You'd meet</dt><dd>{option.meets}</dd></div>
        <div><dt>Worth knowing</dt><dd>{option.catch}</dd></div>
      </dl>
      <p className="muted small" style={{ margin: ".9rem 0 0" }}>An example, with made-up people and plans.</p>
    </div>
  );
}
