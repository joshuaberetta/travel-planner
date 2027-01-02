/* Vee's sign: the logo's route on a globe. A trip hops from one place to the
   next, each leaving from where the last one landed, in no order to learn by
   heart. At rest it is the logo: a place, a dotted arc, and where you are
   going in the red ink. Each hop has its own speed and lands with a snap; some
   set off again before the last has settled. Brisk in the menu, with a breath
   between hops, and hardly a breath while Vee works something out. It stands still for those who asked for less movement,
   off the screen and in a hidden tab. Decoration only: the words beside it, or
   the button's name, say what it is. The movement is in styles/shell.css. */
import { type CSSProperties, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { standFor, subscribe, working as elsewhere } from "./LogoMark";

interface Spot { x: number; y: number }
export interface Hop { from: number; to: number; /** Where the arc is pulled to. */ bend: Spot }

/** Places on the globe (a circle of 64 by 64): the logo's own two, then some more. */
export const SPOTS: Spot[] = [
  { x: 17, y: 46 }, { x: 47, y: 21 }, { x: 15, y: 25 }, { x: 31, y: 52 }, { x: 50, y: 41 }, { x: 31, y: 13 },
];
/** The logo's route, as it stands still. */
export const ROUTE: Hop = { from: 0, to: 1, bend: { x: 20, y: 18 } };

const far = (a: Spot, b: Spot) => Math.hypot(a.x - b.x, a.y - b.y);

/** From where the last trip landed to some other place, not straight back and not next door. */
export function nextHop(last: Hop, random: () => number = Math.random): Hop {
  const from = last.to, a = SPOTS[from];
  const open = SPOTS.map((_, i) => i).filter((i) => i !== from && i !== last.from && far(a, SPOTS[i]) > 24);
  const to = open[Math.floor(random() * open.length)], b = SPOTS[to];
  // Arcs rise away from the middle of the globe, as they do seen from above, some more than others; a few cut across it.
  const mid = { x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 }, long = far(a, b);
  let up = { x: a.y - b.y, y: b.x - a.x };
  if ((up.x * (mid.x - 32) + up.y * (mid.y - 32) < 0) !== (random() < 0.25)) up = { x: -up.x, y: -up.y };
  const rise = 0.2 + random() * 0.45;
  // Never past the edge.
  const bend = { x: mid.x + up.x * rise, y: mid.y + up.y * rise };
  const out = far(bend, { x: 32, y: 32 }), pull = long && out > 30 ? 30 / out : 1;
  return { from, to, bend: { x: 32 + (bend.x - 32) * pull, y: 32 + (bend.y - 32) * pull } };
}

/** The dots along an arc, without its two ends. */
export function dotsOf({ from, to, bend }: Hop): Spot[] {
  const a = SPOTS[from], b = SPOTS[to];
  const count = Math.max(2, Math.round((far(a, bend) + far(bend, b)) / 9) - 1);
  return Array.from({ length: count }, (_, i) => {
    const t = (i + 1) / (count + 1), u = 1 - t;
    return { x: u * u * a.x + 2 * u * t * bend.x + t * t * b.x, y: u * u * a.y + 2 * u * t * bend.y + t * t * b.y };
  });
}

/** In milliseconds. A hop takes as long as it is far, give or take; now and then the next one doesn't wait for it to land. */
export const PACE = {
  idle: { hop: [550, 900], rest: [350, 1300], early: 0.25 },
  thinking: { hop: [320, 500], rest: [0, 120], early: 0.5 },
} as const;
const between = ([least, most]: readonly [number, number], share: number) => least + share * (most - least);
const lasts = ({ from, to }: Hop, pace: readonly [number, number]) =>
  Math.round(between(pace, Math.min(1, Math.max(0, (far(SPOTS[from], SPOTS[to]) - 24) / 14 * 0.6 + Math.random() * 0.4))));

interface Props { thinking?: boolean; /** In pixels; without it, the size of the text around it. */ size?: number }

export function Globe({ thinking = false, size }: Props) {
  const svg = useRef<SVGSVGElement>(null);
  const [{ now, before, turn, ms }, setTrip] = useState<{ now: Hop; before: Hop | null; turn: number; ms: number }>({ now: ROUTE, before: null, turn: 0, ms: 0 });
  const [seen, setSeen] = useState(false);
  const other = useSyncExternalStore(subscribe, elsewhere);
  useEffect(() => (thinking ? standFor() : undefined), [thinking]);
  // One thing moves at a time: the menu's waits while something on the page is being worked on.
  const moves = seen && (thinking || !other);

  useEffect(() => {
    const calm = typeof matchMedia === "undefined" ? null : matchMedia("(prefers-reduced-motion: reduce)");
    let inView = typeof IntersectionObserver === "undefined";
    const look = () => setSeen(inView && !document.hidden && !calm?.matches);
    const watch = inView ? null : new IntersectionObserver((all) => { inView = all[all.length - 1].isIntersecting; look(); });
    watch?.observe(svg.current!);
    look();
    document.addEventListener("visibilitychange", look);
    calm?.addEventListener("change", look);
    return () => { watch?.disconnect(); document.removeEventListener("visibilitychange", look); calm?.removeEventListener("change", look); };
  }, []);

  const pace = PACE[thinking ? "thinking" : "idle"];
  useEffect(() => {
    if (!moves) return;
    const wait = turn && Math.random() < pace.early ? ms * 0.8 : ms + between(pace.rest, Math.random());
    const timer = setTimeout(() => setTrip((t) => {
      const next = nextHop(t.now);
      return { now: next, before: t.now, turn: t.turn + 1, ms: lasts(next, pace.hop) };
    }), wait);
    return () => clearTimeout(timer);
  }, [moves, turn, ms, pace]);

  const style = { "--hop": `${ms}ms`, ...(size ? { width: size, height: size } : null) } as CSSProperties;
  return (
    <svg ref={svg} className="globe" viewBox="0 0 64 64" aria-hidden="true" style={style}>
      <circle cx="32" cy="32" r="29.5" fill="none" stroke="currentColor" strokeWidth="3.5" />
      {before && <Trip key={turn - 1} hop={before} how="going" />}
      <Trip key={turn} hop={now} how={turn ? "coming" : "still"} />
    </svg>
  );
}

function Trip({ hop, how }: { hop: Hop; how: "still" | "coming" | "going" }) {
  const dots = dotsOf(hop), a = SPOTS[hop.from], b = SPOTS[hop.to];
  const at = (i: number) => ({ "--at": (i / (dots.length + 1)).toFixed(3) }) as CSSProperties;
  return (
    <g className={`trip ${how}`}>
      {dots.map((d, i) => <circle key={i} className="step" cx={d.x.toFixed(1)} cy={d.y.toFixed(1)} r="2.1" fill="currentColor" style={at(i + 1)} />)}
      <circle className="left" cx={a.x} cy={a.y} r="4.6" fill="currentColor" style={at(0)} />
      <circle className="there" cx={b.x} cy={b.y} r="5.2" fill="var(--globe-there, var(--accent, #a3311f))" style={at(dots.length + 1)} />
    </g>
  );
}
