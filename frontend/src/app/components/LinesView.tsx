/* Travel lines: the plan as a metro map laid along time. Each person is a
   line in their colour; a stay is the line resting at a station; travel is
   the curve between. People in the same place at the same time run together
   and get an interchange. An undecided stretch splits the line into one
   branch per option, which join it again at the next fixed stay.

   Time runs across on a wide screen (drag to move, pinch or the buttons to
   zoom) and down the page on a phone, where it simply scrolls. Positions come
   from LinesLayout.ts; this file only draws. */
import { type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { DAY, type View, axis, clampView, panView, utc, zoomView } from "../lib/time";
import { visit } from "../lib/router";
import type { Feed } from "../types";
import type { FeedDecision } from "./DecideTypes";
import { Icon } from "./Icon";
import { type Branch, type Run, describe, layoutLines, span_ } from "./LinesLayout";
import { list, statusWord, t, tn } from "../../i18n";

interface Props {
  feed: Feed;
  decisions: FeedDecision[];
  me: number | null;
  today: string;
  /** Which option is in focus for each decision (by code). */
  focus: Record<string, number>;
  onFocus: (code: string, option: number) => void;
  empty?: ReactNode;
}

const TOP = 52, LANE = 62, FIRST = 40;       // across: the axis, a lane, and where the first line sits under the axis
const AXIS = 46, HEAD = 40;                  // down: the months on the left, and room above the first day
const SLOT = 7;                              // between lines that run together
const TURN = 24, FAN = 40;                   // least room for a line to change lane, and for a branch to leave
const CHAR = 6.3;
const BESIDE = 11;                           // a friend's line beside the branch it would meet

interface Tip { x: number; y: number; title: string; lines: string[]; hot?: string }

export function LinesView({ feed, decisions, me, today, focus, onFocus, empty }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [down, setDown] = useState(() => matchMedia("(max-width: 760px)").matches);
  const layout = useMemo(() => layoutLines(feed, decisions, me), [feed, decisions, me]);
  const now = utc(today);
  const all = useMemo((): View => {
    const start = layout.start || now, end = layout.end || now + 90 * DAY;
    const margin = Math.max(5 * DAY, (end - start) * 0.03);
    return { start: start - margin, end: end + margin };
  }, [layout, now]);
  const [view, setView] = useState<View>(() => initial(all, now));
  const [ppd, setPpd] = useState(4.6);       // down the page: pixels per day
  const [past, setPast] = useState(false);
  const [tip, setTip] = useState<Tip | null>(null);
  const drag = useRef<{ id: number; x: number; moved: boolean } | null>(null);
  const pinch = useRef(new Map<number, number>());
  const pinchGap = useRef(0);

  useLayoutEffect(() => {
    const el = box.current!;
    const measure = () => { setWidth(el.clientWidth); setDown(matchMedia("(max-width: 760px)").matches); };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Down the page, the whole plan is there to scroll through, from a little before today.
  const range: View = down ? { start: past ? all.start : Math.max(all.start, Math.min(now - 10 * DAY, all.end - 60 * DAY)), end: all.end } : view;
  const length = down ? ((range.end - range.start) / DAY) * ppd : width;
  const T = (ms: number) => ((ms - range.start) / (range.end - range.start)) * length;
  const laneGap = down ? Math.max(30, Math.min(62, (width - AXIS - 108) / Math.max(1, layout.lanes - 1))) : LANE;
  const L = (lane: number) => (down ? AXIS + 18 + lane * laneGap : TOP + FIRST + lane * LANE);
  const height = down ? HEAD + length + 30 : TOP + FIRST + (layout.lanes - 1) * LANE + 44;
  /** A point: `t` along time, on `lane`, pushed `off` px sideways. */
  const P = (pos: number, lane: number, off = 0): [number, number] => (down ? [L(lane) + off, HEAD + pos] : [pos, L(lane) + off]);
  const xy = (p: [number, number]) => `${p[0].toFixed(1)},${p[1].toFixed(1)}`;
  const straight = (a: [number, number], b: [number, number]) => `M${xy(a)}L${xy(b)}`;
  const bend = (a: [number, number], b: [number, number]) => {
    const [mx, my] = [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2];
    return down ? `M${xy(a)}C${xy([a[0], my])} ${xy([b[0], my])} ${xy(b)}` : `M${xy(a)}C${xy([mx, a[1]])} ${xy([mx, b[1]])} ${xy(b)}`;
  };
  const ticks = useMemo(() => axis(range, length || 1), [range.start, range.end, length]);  // eslint-disable-line react-hooks/exhaustive-deps
  const colour = useMemo(() => new Map(feed.people.map((p) => [p.id, p.colour])), [feed.people]);
  const name = useMemo(() => new Map(feed.people.map((p) => [p.id, p.name])), [feed.people]);
  const off = (r: Run) => (r.beside ? BESIDE : (r.slot - (r.slots - 1) / 2) * SLOT);

  // Where each run is drawn along time: its days, less a little at each end for the line to turn.
  const ends = useMemo(() => {
    const m = new Map<Run, { a: number; b: number }>(layout.runs.map((r) => [r, { a: T(r.from), b: T(r.to) }]));
    for (const l of layout.links) {
      const a = m.get(l.a)!, b = m.get(l.b)!;
      if (l.a.lane === l.b.lane && l.a.slot === l.b.slot && l.a.slots === l.b.slots) continue;
      if (b.a - a.b >= TURN) continue;
      const mid = (a.b + b.a) / 2;
      a.b = Math.min(a.b, Math.max(mid - TURN / 2, a.a + (a.b - a.a) * 0.55));
      b.a = Math.max(b.a, Math.min(mid + TURN / 2, b.b - (b.b - b.a) * 0.55));
    }
    return m;
  }, [layout, range.start, range.end, length]);  // eslint-disable-line react-hooks/exhaustive-deps

  const shown = (a: number, b: number) => b > -80 && a < length + 80;

  // --- Moving through time (across only; down the page it scrolls) ---
  useEffect(() => {
    const el = box.current!;
    const onWheel = (ev: WheelEvent) => {
      if (down) return;
      const rect = el.getBoundingClientRect();
      if (ev.ctrlKey || ev.metaKey) {
        ev.preventDefault();
        setView((v) => zoomView(v, Math.exp(ev.deltaY * 0.01), (ev.clientX - rect.left) / rect.width));
      } else if (Math.abs(ev.deltaX) > Math.abs(ev.deltaY)) {
        ev.preventDefault();
        setView((v) => panView(v, (ev.deltaX / rect.width) * (v.end - v.start)));
      }
    };
    el.addEventListener("wheel", onWheel, { passive: false });
    return () => el.removeEventListener("wheel", onWheel);
  }, [down]);
  const onDown = (ev: React.PointerEvent) => {
    if (down || (ev.pointerType === "mouse" && ev.button !== 0)) return;
    pinch.current.set(ev.pointerId, ev.clientX);
    if (pinch.current.size === 2) {
      const [a, b] = [...pinch.current.values()];
      pinchGap.current = Math.abs(a - b);
      drag.current = null;
    } else drag.current = { id: ev.pointerId, x: ev.clientX, moved: false };
  };
  const onMove = (ev: React.PointerEvent) => {
    if (!pinch.current.has(ev.pointerId)) return;
    pinch.current.set(ev.pointerId, ev.clientX);
    if (pinch.current.size === 2) {
      const [a, b] = [...pinch.current.values()];
      const gap = Math.abs(a - b);
      if (pinchGap.current > 10 && gap > 10) {
        const rect = box.current!.getBoundingClientRect();
        const factor = pinchGap.current / gap;
        setView((v) => zoomView(v, factor, ((a + b) / 2 - rect.left) / rect.width));
      }
      pinchGap.current = gap;
      return;
    }
    const d = drag.current;
    if (!d || d.id !== ev.pointerId) return;
    const dx = ev.clientX - d.x;
    if (!d.moved && Math.abs(dx) < 5) return;
    if (!d.moved) { d.moved = true; box.current!.setPointerCapture(ev.pointerId); setTip(null); }
    d.x = ev.clientX;
    setView((v) => panView(v, (-dx / width) * (v.end - v.start)));
  };
  const onUp = (ev: React.PointerEvent) => {
    pinch.current.delete(ev.pointerId);
    if (drag.current?.moved) {  // a drag that ends over a station must not open it
      const stop = (click: Event) => { click.stopPropagation(); click.preventDefault(); };
      addEventListener("click", stop, { capture: true, once: true });
      setTimeout(() => removeEventListener("click", stop, { capture: true }), 0);
    }
    drag.current = null;
  };
  const onKey = (ev: React.KeyboardEvent) => {
    if (down || ev.target !== ev.currentTarget) return;
    const step = (view.end - view.start) * 0.2;
    if (ev.key === "ArrowLeft") setView((v) => panView(v, -step));
    else if (ev.key === "ArrowRight") setView((v) => panView(v, step));
    else if (ev.key === "+" || ev.key === "=") setView((v) => zoomView(v, 0.7));
    else if (ev.key === "-") setView((v) => zoomView(v, 1 / 0.7));
    else return;
    ev.preventDefault();
  };
  const zoom = (factor: number) => (down ? setPpd((p) => Math.min(14, Math.max(1.6, p / factor))) : setView((v) => zoomView(v, factor)));
  const ahead = (days: number) => {
    if (down) { setPast(false); setPpd(days <= 100 ? 8 : 4.6); } else setView({ start: now - 7 * DAY, end: now + days * DAY });
  };
  const fit = () => { if (down) { setPast(true); setPpd(3); } else setView(clampView(all)); };

  const hover = (title: string, lines: string[], hot?: string) => ({
    onPointerEnter: (ev: React.PointerEvent) => {
      if (ev.pointerType === "mouse") setTip({ x: ev.clientX, y: ev.currentTarget.getBoundingClientRect().top, title, lines, hot });
    },
    onPointerLeave: () => setTip(null),
    onFocus: (ev: React.FocusEvent) => {
      const r = ev.currentTarget.getBoundingClientRect();
      setTip({ x: r.left + Math.min(r.width / 2, 60), y: r.top, title, lines, hot });
    },
    onBlur: () => setTip(null),
  });

  // --- Names: put where they fit, never on top of each other ---
  const taken = new Map<string, [number, number][]>();
  const room = (row: string, at: number, size: number, force = false) => {
    const list = taken.get(row) ?? [];
    const pad = down ? 2 : 8;
    if (!force && list.some(([a, b]) => at < b + pad && at + size > a - pad)) return false;
    taken.set(row, [...list, [at, at + size]]);
    return true;
  };
  const labels: ReactNode[] = [];
  const say = (key: string, text: string, pos: number, lane: number, side: "over" | "under", className = "", force = false, sideOff = 0) => {
    const size = down ? 15 : text.length * CHAR;
    if (!room(`${lane}${down ? "" : side}`, pos, size, force)) return false;
    const [x, y] = down ? [L(lane) + 11 + sideOff, HEAD + pos + 4] : [pos, L(lane) + (side === "over" ? -13 : 22)];
    labels.push(<text key={key} x={x} y={y} className={`ln-name ${className}`}>{text}</text>);
    return true;
  };

  const meMeets = (people: number[]) => (me !== null && people.includes(me)
    ? t("with {people}", { people: list(people.filter((p) => p !== me).map((p) => name.get(p)!)) })
    : people.map((p) => name.get(p)).join(" + "));

  const total = feed.stays.length + layout.branches.length;
  const isFocus = (b: Branch) => focus[b.decision.code] === b.option.id;
  const branches = [...layout.branches].sort((a, b) => Number(isFocus(a)) - Number(isFocus(b)));  // the one in focus on top

  // Runs first, so station names win their place over everything else.
  const named: Run[] = [];
  const runMarks = [...layout.runs].sort((a, b) => Number(b.person === me) - Number(a.person === me) || a.from - b.from).map((r) => {
    const e = ends.get(r)!;
    if (!shown(e.a, e.b)) return null;
    const s = r.stay, o = off(r);
    const from = P(e.a, r.lane, o), to = P(e.b, r.lane, o);
    const status = s.status ?? "confirmed";
    const label = `${name.get(r.person)}: ${r.name}, ${s.dates_label}${status !== "confirmed" ? `, ${statusWord(status)}` : ""}${s.overlap ? `, ${t("overlaps with a friend")}` : ""}`;
    const lines = [s.title !== r.name ? s.title : "", s.dates_label, `${name.get(r.person)}${status !== "confirmed" ? ` · ${statusWord(status)}` : ""}`].filter(Boolean);
    if ((r.first || e.a < 0) && !r.beside) {
      const at = down ? e.a + 8 : Math.max(e.a - 4, 6);
      // One name where people share a place, not one each.
      const said = named.some((n) => n.place === r.place && r.from < n.to + 21 * DAY && r.to > n.from - 21 * DAY);
      if (!said && e.b - at > 8 && say(`n${r.key}`, r.name, at, r.lane, "over", `status-${status}`)) named.push(r);
    }
    const body = (
      <>
        <path className="ln-hit" d={straight(from, to)} />
        <path className={`ln-run status-${status}`} d={straight(from, to)} style={{ stroke: colour.get(r.person) }} />
        {r.first && <circle className="ln-station" cx={from[0]} cy={from[1]} r={5.5} style={{ stroke: colour.get(r.person) }} />}
      </>
    );
    return s.url
      ? <a key={r.key} href={s.url} className="ln-stay" aria-label={label} {...hover(r.name, lines, s.overlap ? t("Overlaps with a friend") : undefined)}>{body}</a>
      : <g key={r.key} className="ln-stay" tabIndex={0} role="img" aria-label={label} {...hover(r.name, lines)}>{body}</g>;
  });

  return (
    <div className={`ln${down ? " down" : ""}`}>
      <div className="ln-tools">
        <div className="segmented" role="group" aria-label={t("Show")}>
          <button type="button" onClick={() => ahead(90)}>{t("3 months##button")}</button>
          <button type="button" onClick={() => ahead(365)}>{t("Year")}</button>
          <button type="button" onClick={fit}>{t("All")}</button>
        </div>
        <div className="segmented" role="group" aria-label={t("Zoom")}>
          <button type="button" aria-label={t("Zoom out")} onClick={() => zoom(1 / 0.6)}><Icon name="minus" /></button>
          <button type="button" aria-label={t("Zoom in")} onClick={() => zoom(0.6)}><Icon name="plus" /></button>
        </div>
      </div>
      {total === 0 && empty}
      <div className="ln-frame" ref={box} tabIndex={0} role="group" style={{ display: total === 0 && empty ? "none" : undefined }}
        aria-label={down ? t("Travel lines, earliest at the top.") : t("Travel lines. Arrow keys move through time, plus and minus zoom.")}
        onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp} onKeyDown={onKey}>
        {width > 0 && (
          <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} role="presentation">
            {/* Undecided stretches: a soft band behind everything */}
            {layout.bands.map((b) => {
              const a = T(b.from), z = T(b.to);
              if (!shown(a, z)) return null;
              return down
                ? <rect key={b.decision.code} className="ln-band" x={AXIS} y={HEAD + a} width={width - AXIS} height={z - a} />
                : <rect key={b.decision.code} className="ln-band" x={a} y={TOP} width={z - a} height={height - TOP} />;
            })}
            {/* The months */}
            <g className="ln-axis" aria-hidden="true">
              {down ? <rect className="ln-axis-back" x={0} y={0} width={AXIS} height={height} /> : <rect className="ln-axis-back" x={0} y={0} width={width} height={TOP} />}
              {ticks.minor.map((tick) => {
                const at = T(tick.at);
                if (at < 0 || at > length) return null;
                // Down the page a month's name sits just above its first day: no day number under it.
                const crowded = down && ticks.major.some((m) => { const gap = T(m.at) - at; return gap > -4 && gap < 30; });
                return down
                  ? <g key={tick.at}><line x1={AXIS} x2={width} y1={HEAD + at} y2={HEAD + at} />{!crowded && <text x={AXIS - 8} y={HEAD + at + 13} textAnchor="end">{tick.label}</text>}</g>
                  : <g key={tick.at}><line x1={at} x2={at} y1={TOP - 22} y2={height} /><text x={at + 6} y={TOP - 8}>{tick.label}</text></g>;
              })}
              {ticks.major.map((tick, i) => {
                const at = Math.max(0, T(tick.at));
                const next = ticks.major[i + 1] ? T(ticks.major[i + 1].at) : length;
                if (next - at < 44 || at > length) return null;
                return down
                  ? <g key={`M${tick.at}`}>
                      {(i === 0 || new Date(tick.at).getUTCMonth() === 0) && <text x={AXIS - 8} y={HEAD + Math.max(at, 0) - 20} textAnchor="end">{tick.label.slice(-4)}</text>}
                      <text className="major" x={AXIS - 8} y={HEAD + Math.max(at, 0) - 6} textAnchor="end">{tick.label.replace(/ \d{4}$/, "")}</text>
                    </g>
                  : <text key={`M${tick.at}`} className="major" x={at + 6} y={18}>{tick.label}</text>;
              })}
            </g>
            {now >= range.start && now <= range.end && (down ? (
              <g className="ln-today"><line x1={AXIS - 6} x2={width} y1={HEAD + T(now)} y2={HEAD + T(now)} /><text x={width - 6} y={HEAD + T(now) - 5} textAnchor="end">{t("Today")}</text></g>
            ) : (
              <g className="ln-today"><line x1={T(now)} x2={T(now)} y1={TOP - 4} y2={height} /><text x={T(now) + 5} y={height - 8}>{t("Today")}</text></g>
            ))}

            {/* Where people are together: a glow under the lines */}
            {layout.meets.map((m) => {
              const a = T(m.from), z = T(m.to);
              if (!shown(a, z)) return null;
              return <path key={m.key} className="ln-together" d={straight(P(a, m.lane), P(z, m.lane))} style={{ strokeWidth: m.people.length * SLOT + 12 }} />;
            })}

            {/* Travel between stays */}
            {layout.links.map((l) => {
              const a = ends.get(l.a)!, b = ends.get(l.b)!;
              if (!shown(a.b, b.a)) return null;
              // Across an undecided stretch the branches are the way through.
              if (layout.branches.some((x) => x.decision.before === l.a.stay.id && x.decision.after === l.b.stay.id)) return null;
              return <path key={l.key} className={`ln-link${l.gap ? " gap" : ""}`} style={{ stroke: colour.get(l.person) }}
                d={bend(P(a.b, l.a.lane, off(l.a)), P(b.a, l.b.lane, off(l.b)))} />;
            })}

            {runMarks}

            {/* Options set aside: a stub off the line */}
            {layout.stubs.map((s) => {
              const pos = T(s.at) + 6 + s.nth * 9;
              if (!shown(pos, pos + 30)) return null;
              const a = P(pos, s.lane), b = P(pos + 16, s.lane, 15);
              const title = t("{title}: set aside", { title: s.option.title });
              return (
                <a key={s.key} href={`${s.decision.url}?option=${s.option.id}`} className="ln-stub" aria-label={`${title}. ${s.decision.title}`}
                  {...hover(title, [s.decision.title, s.option.reason || t("Can be brought back")])}>
                  <path className="ln-hit" d={bend(a, b)} />
                  <path d={bend(a, b)} style={{ stroke: colour.get(s.decision.person) }} />
                  <circle cx={b[0]} cy={b[1]} r={3} style={{ stroke: colour.get(s.decision.person) }} />
                </a>
              );
            })}

            {/* Options: a branch each, the one in focus drawn strong */}
            {branches.map((b) => {
              const on = isFocus(b);
              const c = colour.get(b.decision.person);
              const enterAt = b.enter ? T(b.enter.at) : null;
              const a = enterAt === null ? T(b.from) : Math.max(T(b.from), enterAt + FAN);
              const exitAt = b.exit ? T(b.exit.at) : null;
              const z = Math.max(a + 12, exitAt === null ? T(b.to) : Math.min(T(b.to), exitAt - FAN));
              if (!shown(enterAt ?? a, exitAt ?? z)) return null;
              const d = [
                b.enter && bend(P(enterAt!, b.enter.lane), P(a, b.lane)),
                straight(P(a, b.lane), P(z, b.lane)),
                b.exit && bend(P(z, b.lane), P(exitAt!, b.exit.lane)),
              ].filter(Boolean).join("");
              const route = b.stops.map((s) => `${s.name} ${span_(s.from, s.to)}`);
              const label = `${t("{title}: option for {decision}.", { title: b.option.title, decision: b.decision.title })} ${route.join(", ")}.${on ? ` ${t("In focus.")}` : ""}`;
              const head = b.option.based_on ? t("a variant of {title}", { title: b.option.based_on.title }) : "";
              // Down the page the names step down, lane by lane, so they don't run into each other.
              const nth = layout.branches.filter((x) => x.decision === b.decision).indexOf(b);
              say(`b${b.key}`, b.option.title, down ? a + 12 + nth * 17 : a + 2, b.lane, "over", on ? "ln-option on" : "ln-option", on);
              const act = () => (on ? void visit(`${b.decision.url}?option=${b.option.id}`) : onFocus(b.decision.code, b.option.id));
              return (
                <g key={b.key} className={`ln-branch${on ? " on" : ""}`} role="button" tabIndex={0} aria-pressed={on} aria-label={label}
                  onClick={act} onKeyDown={(ev) => { if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); act(); } }}
                  {...hover(b.option.title, [head, ...route, on ? t("Click again to open it") : t("Click to bring it into focus")].filter(Boolean))}>
                  <path className="ln-hit" d={d} />
                  <path className="ln-tube" d={d} style={{ stroke: c }} />
                  {on && <path className="ln-core" d={d} />}
                  {b.stops.map((s, i) => {
                    const pos = i === 0 ? a : Math.min(z, Math.max(a, T(s.from)));
                    const p = P(pos, b.lane);
                    if (on && !say(`s${b.key}${i}`, s.name, down ? pos + (i === 0 ? 30 + nth * 17 : 8) : pos - 4, b.lane, "under", "ln-stop") && !down) say(`s${b.key}${i}`, s.name, pos - 4, b.lane, "over", "ln-stop");
                    return <circle key={i} className="ln-station open" cx={p[0]} cy={p[1]} r={on ? 5 : 3.5} style={{ stroke: c }} />;
                  })}
                </g>
              );
            })}

            {/* Interchanges, and who is met */}
            {layout.meets.map((m) => {
              const a = T(m.from), z = T(m.to);
              if (!shown(a, z)) return null;
              const pos = Math.min(Math.max(a, 0) + 16, (Math.max(a, 0) + z) / 2);
              const [x, y] = P(pos, m.lane);
              const reach = ((m.people.length - 1) * SLOT) / 2 + 6.5;
              const who = meMeets(m.people);
              say(`m${m.key}`, who, down ? pos + 24 : pos - 6, m.lane, "under", "ln-with", false, 4);
              return (
                <g key={m.key} className="ln-meet" tabIndex={0} role="img"
                  aria-label={t("{people} in {place}, {dates}", { people: list(m.people.map((p) => name.get(p)!)), place: m.name, dates: span_(m.from, m.to) })}
                  {...hover(t("Together in {place}", { place: m.name }), [list(m.people.map((p) => name.get(p)!)), span_(m.from, m.to)])}>
                  {down ? <rect x={x - reach} y={y - 6.5} width={reach * 2} height={13} rx={6.5} />
                    : <rect x={x - 6.5} y={y - reach} width={13} height={reach * 2} rx={6.5} />}
                </g>
              );
            })}

            {/* Who would be there if an option were chosen */}
            {layout.maybes.map((m) => {
              const e = ends.get(m.run)!;
              if (!shown(e.a, e.b)) return null;
              const pos = Math.max(e.a, T(m.from)) + 9;
              const [x, y] = P(pos, m.branch.lane, BESIDE / 2);
              const who = name.get(m.run.person)!;
              say(`y${m.key}`, t("{who} is here", { who }), down ? pos + 22 : pos + 12, m.branch.lane, "under", "ln-with", false, BESIDE);
              return (
                <g key={m.key} className="ln-meet maybe" tabIndex={0} role="img"
                  aria-label={t("If you choose {title}: {who} is in {name}, {from}", { title: m.branch.option.title, who, name: m.name, from: span_(m.from, m.to) })}
                  {...hover(t("{who} is in {place}", { who, place: m.name }), [span_(m.from, m.to), t("If you choose {title}", { title: m.branch.option.title })])}>
                  {down ? <rect x={x - 12} y={y - 6.5} width={24} height={13} rx={6.5} /> : <rect x={x - 6.5} y={y - 12} width={13} height={24} rx={6.5} />}
                </g>
              );
            })}

            {/* Each undecided stretch says what it is */}
            {layout.bands.map((b) => {
              const a = T(b.from), z = T(b.to);
              if (!shown(a, z)) return null;
              const text = tn("Undecided · {n} option", "Undecided · {n} options", b.open);
              // With the decision's name only where all of it fits: never cut off mid-word.
              const full = `${text} · ${b.decision.title}`;
              const room = Math.min(z, width) - Math.max(a, 0) - 16;
              return down
                ? <a key={b.decision.code} href={b.decision.url} className="ln-band-name"><text x={width - 8} y={HEAD + a - 7} textAnchor="end">{text}</text></a>
                : <a key={b.decision.code} href={b.decision.url} className="ln-band-name"><text x={Math.max(a, 0) + 8} y={TOP + 17}>{full.length * 8 <= room ? full : text}</text></a>;
            })}
            <g className="ln-names" aria-hidden="true">{labels}</g>
          </svg>
        )}
      </div>
      {down && !past && all.start < range.start && total > 0 && (
        <p className="ln-earlier"><button type="button" className="link" onClick={() => setPast(true)}>{t("Show earlier stays")}</button></p>
      )}
      {total > 0 && <Legend branches={layout.branches.length > 0} meets={layout.meets.length > 0} stubs={layout.stubs.length > 0} />}
      {total > 0 && (
        <details className="ln-text">
          <summary>{t("Read it as a list")}</summary>
          {describe(feed, layout).map((p) => (
            <section key={p.person}>
              <h3>{p.person}</h3>
              <ul>{p.lines.map((line, i) => <li key={i}>{line}</li>)}</ul>
            </section>
          ))}
        </details>
      )}
      {tip && (
        <div className="ln-tip" role="presentation" style={{ left: Math.max(8, Math.min(tip.x, innerWidth - 250)), top: tip.y - 10 }}>
          <strong>{tip.title}</strong>
          {tip.lines.map((line, i) => <span key={i}>{line}</span>)}
          {tip.hot && <span className="hot">{tip.hot}</span>}
        </div>
      )}
    </div>
  );
}

function initial(all: View, now: number): View {
  const span = all.end - all.start;
  if (span <= 420 * DAY) return clampView(all);
  const start = Math.max(all.start, Math.min(now - 14 * DAY, all.end - 365 * DAY));
  return { start, end: start + 365 * DAY };
}

function Legend({ branches, meets, stubs }: { branches: boolean; meets: boolean; stubs: boolean }) {
  return (
    <ul className="ln-legend" aria-label={t("How to read it")}>
      <li><svg width="44" height="16" aria-hidden="true"><path className="ln-run" d="M8,8H38" /><circle className="ln-station" cx="8" cy="8" r="5" /></svg>{t("A stay")}</li>
      <li><svg width="44" height="16" aria-hidden="true"><path className="ln-run status-tentative" d="M4,8H40" /></svg>{t("Tentative")}</li>
      <li><svg width="44" height="16" aria-hidden="true"><path className="ln-link" d="M2,13C22,13 22,3 42,3" /></svg>{t("Travelling")}</li>
      {meets && <li><svg width="44" height="20" aria-hidden="true"><path className="ln-run" d="M2,6.500H42" /><path className="ln-run alt" d="M2,13.500H42" /><g className="ln-meet"><rect x="15.500" y="0.500" width="13" height="19" rx="6.500" /></g></svg>{t("Same place, same time")}</li>}
      {branches && <li><svg width="44" height="16" aria-hidden="true"><path className="ln-tube" d="M3,8H41" /><path className="ln-core" d="M3,8H41" /></svg>{t("An option, in focus")}</li>}
      {branches && <li><svg width="44" height="16" aria-hidden="true"><g className="ln-branch"><path className="ln-tube" d="M3,8H41" /></g></svg>{t("Other options")}</li>}
      {stubs && <li><svg width="44" height="16" aria-hidden="true"><g className="ln-stub"><path d="M4,3C16,3 16,12 28,12" /><circle cx="28" cy="12" r="3" /></g></svg>{t("Set aside")}</li>}
    </ul>
  );
}
