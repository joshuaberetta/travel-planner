/* The timeline, drawn as journeys rather than a project chart.

   On a wide screen time runs across: one soft band per person, each stay a
   rounded card with its name and dates, joined to the next by a dotted
   flight. Where two people are in the same place, a band joins their rows.

   On a phone time runs down and each person has a column, so it scrolls
   with the page like everything else.

   Every stay is a link, so both read as a list of stays per person with a
   keyboard or a screen reader. */
import { type CSSProperties, type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { DAY, type View, axis, clampView, iso, lanes, panView, utc, zoomView } from "../lib/time";
import { visit } from "../lib/router";
import type { Feed, FeedEvent, FeedPerson, FeedStay } from "../types";
import { Icon } from "./Icon";
import "../../styles/journey.css";
import { monthName, t, tn } from "../../i18n";

const LANE = 54;     // a stay's card and the gap under it, in px
const CARD = 46;
const MARK = 24;     // the same for an event
const PAD = 10;

export interface Block { person: number; start: string; end: string; label: string; url: string; count: number }

interface Props {
  feed: Feed;
  today: string;
  /** Undecided stretches, drawn as one soft block each. */
  blocks?: Block[];
  empty?: ReactNode;
  /** What is over is in the feed too. */
  past?: boolean;
  /** Dates asked for, to open at. */
  from?: string;
  to?: string;
}

/* --- What both layouts need --- */

export const nights = (s: { start: string; end: string }) => Math.round((utc(s.end) - utc(s.start)) / DAY);
const length = (s: FeedStay) => { const n = nights(s); return n > 0 ? tn("{n} night", "{n} nights", n) : t("a day"); };
/** Dates without the year, where there is little room. */
const short = (label: string) => label.replace(/,? \d{4}\b/g, "");
const where = (s: FeedStay | FeedEvent) => s.place ? (s.place.city || s.place.name) : "";

function km(a: { lat: number; lng: number }, b: { lat: number; lng: number }) {
  const rad = Math.PI / 180;
  const h = Math.sin(((b.lat - a.lat) * rad) / 2) ** 2 + Math.cos(a.lat * rad) * Math.cos(b.lat * rad) * Math.sin(((b.lng - a.lng) * rad) / 2) ** 2;
  return 12742 * Math.asin(Math.sqrt(h));
}

export interface Meeting { key: string; a: number; b: number; start: number; end: number; place: string; close: boolean }

/** Past this the two are close by, not in the same place (as on the Overlaps page). */
const SAME_PLACE_KM = 15;

/** Stretches when two people are in the same place: both stays are marked as
    overlapping, their dates cross and their places are close. */
export function meetings(stays: FeedStay[]): Meeting[] {
  const hot = stays.filter((s) => s.overlap && s.place);
  const out: Meeting[] = [];
  for (let i = 0; i < hot.length; i++) for (let j = i + 1; j < hot.length; j++) {
    const a = hot[i], b = hot[j];
    if (a.person === b.person) continue;
    const start = Math.max(utc(a.start), utc(b.start)), end = Math.min(utc(a.end_exclusive), utc(b.end_exclusive));
    const apart = km(a.place!, b.place!);
    if (end <= start || apart > 150) continue;
    out.push({ key: `${a.id}-${b.id}`, a: a.person, b: b.person, start, end, place: where(a) || where(b), close: apart > SAME_PLACE_KM });
  }
  return out;
}

function classes(s: FeedStay) {
  return `cat-${s.category} status-${s.status ?? "confirmed"} precision-${s.date_precision}${s.overlap ? " has-overlap" : ""}`;
}

function Face({ person }: { person: FeedPerson }) {
  return <span className="jr-face" style={{ background: person.colour }} aria-hidden="true">{person.name.slice(0, 1).toUpperCase()}</span>;
}

function useNarrow() {
  const query = "(max-width: 760px)";
  const [narrow, setNarrow] = useState(() => matchMedia(query).matches);
  useEffect(() => {
    const media = matchMedia(query);
    const change = () => setNarrow(media.matches);
    media.addEventListener("change", change);
    return () => media.removeEventListener("change", change);
  }, []);
  return narrow;
}

export function Journey(props: Props) {
  const narrow = useNarrow();
  const total = props.feed.stays.length + props.feed.events.length + (props.blocks?.length ?? 0);
  if (total === 0 && props.empty) return <div className="jr">{props.empty}</div>;
  return narrow ? <Down {...props} /> : <Across {...props} />;
}

/* --- Wide screens: time runs across --- */

/** Where the timeline opens: the dates asked for, or from a week ago to about
    four months ahead. With nothing in that stretch, at the first plan after it. */
export function initialView(feed: Pick<Feed, "stays" | "events">, today: string, from = "", to = ""): View {
  const now = utc(today);
  if (from || to) {
    const start = from ? utc(from) : utc(to) - AHEAD * DAY;
    return clampView({ start: start - 3 * DAY, end: (to ? utc(to) : start + AHEAD * DAY) + 4 * DAY });
  }
  const view = { start: now - 7 * DAY, end: now + AHEAD * DAY };
  const all = [...feed.stays, ...feed.events].filter((s) => utc(s.end) >= now);
  const next = Math.min(...all.map((s) => utc(s.start)));
  return all.length && next > view.end ? { start: next - 7 * DAY, end: next + AHEAD * DAY } : view;
}
const AHEAD = 120;   // days

/* --- Marks: events and bookings, in at most two rows --- */

export interface Mark { key: string; x: number; row: number; events: FeedEvent[]; /** Room for a title, in px. */ room?: number; said: string }

const TITLE = 250;   // px: the most a title takes
const COUNT = 82;    // and "5 more"
const titleWidth = (e: FeedEvent) => Math.min(TITLE, e.title.length * 6.6 + 26);
/** What gives way first: checking in and out and picking up, then plain events; a flight or a table at a set time stays longest. */
const weight = (e: FeedEvent) => (e.handover ? 0 : e.booking ? 2 : 1);

/** Every event with its title when two rows are enough. Otherwise the ones that
    matter most keep theirs in the first row, and the rest fold into "+5 more". */
export function titledMarks(events: FeedEvent[], x: (e: FeedEvent) => number): Mark[] {
  const one = (e: FeedEvent, row: number): Mark => ({ key: `e${e.id}`, x: x(e), row, events: [e], said: e.title });
  const right = (e: FeedEvent) => x(e) + titleWidth(e);
  const rows = lanes(events, x, right, 6);
  if (Math.max(0, ...rows.values()) < 2) return events.map((e) => one(e, rows.get(e)!));
  const kept: FeedEvent[] = [], rest: FeedEvent[] = [];
  for (const e of [...events].sort((a, b) => weight(b) - weight(a) || x(a) - x(b))) {
    (kept.some((k) => x(e) < right(k) + 6 && x(k) < right(e) + 6) ? rest : kept).push(e);
  }
  const groups: FeedEvent[][] = [];
  for (const e of rest.sort((a, b) => x(a) - x(b))) {
    const group = groups.at(-1);
    if (group && (x(e) - x(group[0]) < COUNT + 8 || (x(e) - x(group.at(-1)!) < 40 && x(e) - x(group[0]) < 200))) group.push(e);
    else groups.push([e]);
  }
  return [
    ...kept.map((e) => one(e, 0)),
    ...groups.map((g, i): Mark => (g.length === 1
      ? { ...one(g[0], 1), room: groups[i + 1] ? x(groups[i + 1][0]) - x(g[0]) - 8 : undefined }
      : { key: `m${g[0].id}`, x: x(g[0]), row: 1, events: g, said: tn("+{n} more", "+{n} more", g.length) })),
  ];
}

/** One count for each stay's events, with no titles: far out, or for someone else's row.
    Where there is no room for another, it joins the one before it. */
export function countMarks(events: FeedEvent[], stays: FeedStay[], x: (e: FeedEvent) => number, rows: number, words: boolean): Mark[] {
  const stayOf = (e: FeedEvent) => e.stay ?? stays.find((s) => s.start <= e.start && s.end >= e.start)?.id ?? `e${e.id}`;
  const groups = new Map<number | string, FeedEvent[]>();
  for (const e of [...events].sort((a, b) => x(a) - x(b))) groups.set(stayOf(e), [...(groups.get(stayOf(e)) ?? []), e]);
  const wide = words ? COUNT : 46;
  const ends = Array<number>(rows).fill(-Infinity);
  const out: Mark[] = [];
  for (const [key, list] of groups) {
    const row = ends.findIndex((end) => end + 6 <= x(list[0]));
    if (row < 0) { out.at(-1)!.events.push(...list); continue; }
    ends[row] = x(list[0]) + wide;
    out.push({ key: `c${key}`, x: x(list[0]), row, events: list, said: "" });
  }
  return out.map((m) => ({ ...m, said: words ? tn("{n} thing", "{n} things", m.events.length) : `+${m.events.length}` }));
}

function monthStarts(v: View): number[] {
  const d = new Date(v.start);
  let y = d.getUTCFullYear(), m = d.getUTCMonth();
  const out: number[] = [];
  for (;;) {
    const at = Date.UTC(y, m, 1);
    if (at > v.end) break;
    out.push(at);
    if (++m > 11) { m = 0; y += 1; }
  }
  return out;
}

function Across({ feed, today, blocks = [], past = false, from = "", to = "" }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [view, setView] = useState(() => initialView(feed, today, from, to));
  const [opened, setOpened] = useState<{ mark: Mark; x: number; y: number } | null>(null);
  const [hover, setHover] = useState<{ x: number; y: number; item: FeedStay | FeedEvent } | null>(null);
  const drag = useRef<{ id: number; x: number; moved: boolean } | null>(null);
  const pinch = useRef(new Map<number, number>());
  const pinchGap = useRef(0);

  useLayoutEffect(() => {
    const el = box.current!;
    const measure = () => setWidth(el.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // New dates asked for, or the past brought in: go and look at them.
  const asked = `${from} ${to} ${past}`;
  const seen = useRef(asked);
  useEffect(() => {
    if (seen.current === asked) return;
    seen.current = asked;
    const now = utc(today);
    setView(from || to || !past ? initialView(feed, today, from, to) : { start: now - 60 * DAY, end: now + 60 * DAY });
  }, [asked, feed, today, from, to, past]);

  const span = view.end - view.start;
  const x = (ms: number) => ((ms - view.start) / span) * width;
  const now = utc(today);
  const perDay = (width || 1) / (span / DAY);
  const ticks = useMemo(() => axis(view, width || 1), [view, width]);
  const months = useMemo(() => monthStarts(view), [view]);
  const together = useMemo(() => meetings(feed.stays), [feed]);

  const rows = useMemo(() => feed.people.map((p) => {
    const stays = feed.stays.filter((s) => s.person === p.id).sort((a, b) => utc(a.start) - utc(b.start));
    const stayRows = lanes(stays, (s) => utc(s.start), (s) => utc(s.end_exclusive));
    return { person: p, stays, stayRows, lanes: Math.max(1, ...[...stayRows.values()].map((r) => r + 1)) };
  }), [feed]);

  const fit = () => {
    const all = [...feed.stays, ...feed.events];
    if (!all.length) return;
    const start = Math.min(...all.map((s) => utc(s.start)));
    const end = Math.max(...all.map((s) => utc(s.end_exclusive)));
    const margin = Math.max(3 * DAY, (end - start) * 0.04);
    setView(clampView({ start: start - margin, end: end + margin }));
  };
  const ahead = (days: number) => setView({ start: now - 7 * DAY, end: now + days * DAY });

  // The browser's own pinch (ctrl + wheel on a trackpad) zooms the timeline, not the page.
  useEffect(() => {
    const el = box.current!;
    const onWheel = (ev: WheelEvent) => {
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
  }, []);

  const onDown = (ev: React.PointerEvent) => {
    if (ev.pointerType === "mouse" && ev.button !== 0) return;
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
    if (!d.moved) { d.moved = true; box.current!.setPointerCapture(ev.pointerId); setHover(null); }
    d.x = ev.clientX;
    setView((v) => panView(v, (-dx / width) * (v.end - v.start)));
  };
  const onUp = (ev: React.PointerEvent) => {
    pinch.current.delete(ev.pointerId);
    // A drag that ends over a card must not open it.
    if (drag.current?.moved) {
      const stop = (click: Event) => { click.stopPropagation(); click.preventDefault(); };
      addEventListener("click", stop, { capture: true, once: true });
      setTimeout(() => removeEventListener("click", stop, { capture: true }), 0);
    }
    drag.current = null;
  };
  const onKey = (ev: React.KeyboardEvent) => {
    if (ev.target !== ev.currentTarget) return;
    const step = span * 0.2;
    if (ev.key === "ArrowLeft") setView((v) => panView(v, -step));
    else if (ev.key === "ArrowRight") setView((v) => panView(v, step));
    else if (ev.key === "+" || ev.key === "=") setView((v) => zoomView(v, 0.7));
    else if (ev.key === "-") setView((v) => zoomView(v, 1 / 0.7));
    else return;
    ev.preventDefault();
  };
  const addAt = (ev: React.MouseEvent, person: number) => {
    if ((ev.target as Element).closest("a, .jr-stay, .jr-mark")) return;
    const rect = box.current!.getBoundingClientRect();
    const at = view.start + ((ev.clientX - rect.left) / rect.width) * span;
    void visit(`/stays/new/?start=${iso(Math.floor(at / DAY) * DAY)}&person=${person}`);
  };
  const tip = (item: FeedStay | FeedEvent) => ({
    onPointerEnter: (ev: React.PointerEvent) => {
      if (ev.pointerType === "mouse") setHover({ x: ev.clientX, y: ev.currentTarget.getBoundingClientRect().top, item });
    },
    onPointerLeave: () => setHover(null),
  });

  // Events sit under a person's stays, in two rows at most. Your own have their
  // titles; other people's are a count, as everyone's are from a year up.
  const far = span >= 364 * DAY;
  let offset = 0;
  const laid = rows.map((r) => {
    const events = feed.events.filter((e) => e.person === r.person.id);
    const at = (e: FeedEvent) => x(utc(e.start));
    const guest = rows.length > 1 && !r.person.is_me && rows.some((o) => o.person.is_me);
    const marks = guest ? countMarks(events, r.stays, at, 1, false) : far ? countMarks(events, r.stays, at, 2, true) : titledMarks(events, at);
    const markRows = marks.length ? Math.max(...marks.map((m) => m.row)) + 1 : 0;
    const height = PAD * 2 + r.lanes * LANE - (LANE - CARD) + markRows * MARK;
    const top = offset;
    offset += height;
    return { ...r, marks, height, top };
  });
  const rowOf = (person: number) => laid.find((r) => r.person.id === person);

  return (
    <div className="jr">
      <div className="jr-tools">
        <div className="segmented" role="group" aria-label={t("Show")}>
          <button type="button" onClick={() => ahead(90)}>{t("3 months##button")}</button>
          <button type="button" onClick={() => ahead(365)}>{t("Year")}</button>
          <button type="button" onClick={fit}>{t("All")}</button>
        </div>
        <div className="segmented" role="group" aria-label={t("Zoom")}>
          <button type="button" aria-label={t("Zoom out")} onClick={() => setView((v) => zoomView(v, 1 / 0.6))}><Icon name="minus" /></button>
          <button type="button" aria-label={t("Zoom in")} onClick={() => setView((v) => zoomView(v, 0.6))}><Icon name="plus" /></button>
        </div>
      </div>
      <div className="jr-frame">
        <div className="jr-names" aria-hidden="true">
          <div className="jr-axis-space" />
          {laid.map((r) => (
            <div key={r.person.id} className="jr-name" style={{ height: r.height }}>
              <div><Face person={r.person} /><span>{r.person.is_me ? t("You") : r.person.name}</span></div>
            </div>
          ))}
        </div>
        <div className="jr-scroll" ref={box} tabIndex={0} role="group"
          aria-label={t("Timeline. Arrow keys move it, plus and minus zoom.")}
          onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp} onKeyDown={onKey}>
          <div className="jr-back" aria-hidden="true">
            {perDay >= 0.75 && months.map((at, i) => {
              const left = Math.max(0, x(at));
              const right = Math.min(width, x(months[i + 1] ?? view.end + 32 * DAY));
              return new Date(at).getUTCMonth() % 2 === 0 && right > left ? <i key={at} className="month" style={{ left, width: right - left }} /> : null;
            })}
            {ticks.unit !== "month" && ticks.unit !== "quarter" && ticks.minor.map((tick) => <i key={tick.at} className="tick" style={{ left: x(tick.at) }} />)}
            {now >= view.start && now <= view.end && <i className="today" style={{ left: x(now + DAY / 2) }} />}
          </div>
          <div className="jr-axis">
            {now >= view.start && now <= view.end && <b className="jr-today" style={{ left: x(now + DAY / 2) }}>{t("Today")}</b>}
            {ticks.unit === "day" || ticks.unit === "week"
              ? months.map((at, i) => {
                  const left = Math.max(0, x(at));
                  const next = months[i + 1] ? x(months[i + 1]) : width;
                  const d = new Date(at);
                  return next - left > 70 ? <span key={at} className="month" style={{ left, maxWidth: next - left }}>{monthName(d.getUTCMonth(), "long")} <small>{d.getUTCFullYear()}</small></span> : null;
                })
              : ticks.major.map((tick, i) => {
                  const left = Math.max(0, x(tick.at));
                  const next = ticks.major[i + 1] ? x(ticks.major[i + 1].at) : width;
                  return next - left > 40 ? <span key={tick.at} className="month" style={{ left, maxWidth: next - left }}>{tick.label}</span> : null;
                })}
            {ticks.minor.map((tick) => <span key={tick.at} className="minor" style={{ left: x(tick.at) }}>{tick.label}</span>)}
          </div>
          <div className="jr-rows">
            {together.map((m) => {
              const a = rowOf(m.a), b = rowOf(m.b);
              if (!a || !b) return null;
              const left = x(m.start), right = x(m.end);
              if (right < 0 || left > width) return null;
              const [upper, lower] = a.top < b.top ? [a, b] : [b, a];
              const box = span_(left, right, width);
              const gapTop = upper.top + upper.height, gapBottom = lower.top;
              const mid = (Number(box.left) + Number(box.left) + Number(box.width)) / 2;
              return (
                <div key={m.key} aria-hidden="true">
                  <div className="jr-meet" style={{ ...box, top: upper.top + 4, height: upper.height - 8 }} />
                  <div className="jr-meet" style={{ ...box, top: lower.top + 4, height: lower.height - 8 }} />
                  <i className="jr-link" style={{ left: mid, top: gapTop - 4, height: gapBottom - gapTop + 8 }} />
                  <span className="jr-together" style={{ left: mid, top: gapTop }}>{m.close ? t("Close by") : right - left > 150 && m.place ? t("Together in {place}", { place: m.place }) : t("Together")}</span>
                </div>
              );
            })}
            {laid.map((r) => {
              const { marks } = r;
              const under = PAD + r.lanes * LANE - (LANE - CARD) + 4;
              return (
                <div key={r.person.id} className="jr-row" style={{ height: r.height }}
                  role="list" aria-label={`${r.person.name}: ${tn("{n} stay", "{n} stays", r.stays.length)}`}
                  onDoubleClick={(ev) => addAt(ev, r.person.id)}>
                  {blocks.filter((b) => b.person === r.person.id).map((b) => (
                    <a key={b.url} href={b.url} className="jr-block" style={{ ...span_(x(utc(b.start)), x(utc(b.end) + DAY), width), top: PAD, height: CARD }}
                      title={`${b.label}: ${tn("{n} option, undecided", "{n} options, undecided", b.count)}`}>
                      <span><b>{b.label}</b> {tn("{n} option, undecided", "{n} options, undecided", b.count)}</span>
                    </a>
                  ))}
                  {r.stays.map((s, i) => {
                    // A dotted flight to the next stay in the same row.
                    const next = r.stays[i + 1];
                    if (!next || r.stayRows.get(next) !== r.stayRows.get(s)) return null;
                    const from = x(utc(s.end_exclusive)) + 5, to = x(utc(next.start)) - 5;
                    if (to - from < 14 || to < 0 || from > width) return null;
                    return (
                      <i key={`leg${s.id}`} className="jr-leg" aria-hidden="true" style={{ left: from, width: to - from, top: PAD + r.stayRows.get(s)! * LANE + CARD / 2 }}>
                        {to - from > 46 && <Plane />}
                      </i>
                    );
                  })}
                  {r.stays.map((s) => {
                    const left = x(utc(s.start)), right = x(utc(s.end_exclusive));
                    if (right < -50 || left > width + 50) return null;
                    const style: CSSProperties = { ...span_(left, right, width), top: PAD + r.stayRows.get(s)! * LANE };
                    const room = right - Math.max(0, left);
                    const inset = Math.max(0, Math.min(-left, right - left - 60));
                    const text = (
                      <span className="jr-text" style={inset ? { paddingLeft: inset + 12 } : undefined}>
                        <b>{s.title}</b>
                        {room > 92 && <small>{room > 190 ? `${s.dates_label} · ${length(s)}` : length(s)}</small>}
                      </span>
                    );
                    const label = `${s.title}, ${s.dates_label}, ${length(s)}${s.overlap ? `, ${t("overlaps with a friend")}` : ""}`;
                    const cls = `jr-stay ${classes(s)}${room <= 92 ? " slim" : ""}`;
                    return s.url
                      ? <a key={s.id} role="listitem" href={s.url} className={cls} style={style} aria-label={label} draggable={false} {...tip(s)}>{text}</a>
                      : <span key={s.id} role="listitem" className={cls} style={style} aria-label={label} {...tip(s)}>{text}</span>;
                  })}
                  {marks.map((m) => {
                    if (m.x > width + 50 || m.x < -400) return null;
                    const e = m.events[0];
                    const style: CSSProperties = { left: m.x, top: under + m.row * MARK, maxWidth: Math.min(TITLE, Math.max(COUNT, m.room ?? TITLE)) };
                    const cls = `jr-mark cat-${e.category}`;
                    const inner = <><i aria-hidden="true" /><span className="jr-mark-text">{m.said}</span></>;
                    if (m.said !== e.title || m.events.length > 1) {
                      return (
                        <button key={m.key} type="button" className={`${cls} jr-more`} style={style} aria-haspopup="dialog" aria-expanded={opened?.mark.key === m.key}
                          aria-label={tn("{n} thing, open the list", "{n} things, open the list", m.events.length)}
                          onClick={(ev) => { const box = ev.currentTarget.getBoundingClientRect(); setHover(null); setOpened(opened?.mark.key === m.key ? null : { mark: m, x: box.left, y: box.bottom }); }}>{inner}</button>
                      );
                    }
                    return e.url
                      ? <a key={m.key} role="listitem" href={e.url} className={cls} style={style} aria-label={`${e.title}, ${e.dates_label}`} draggable={false} {...tip(e)}>{inner}</a>
                      : <span key={m.key} role="listitem" className={cls} style={style} {...tip(e)}>{inner}</span>;
                  })}
                </div>
              );
            })}
          </div>
        </div>
      </div>
      {hover && !opened && <Tip {...hover} />}
      {opened && <Things {...opened} onClose={() => setOpened(null)} />}
    </div>
  );
}

/** What is behind a "+5 more", beside it. */
function Things({ mark, x, y, onClose }: { mark: Mark; x: number; y: number; onClose: () => void }) {
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const back = document.activeElement as HTMLElement | null;
    box.current?.focus({ preventScroll: true });
    const onKey = (ev: KeyboardEvent) => { if (ev.key === "Escape") { onClose(); back?.focus({ preventScroll: true }); } };
    const outside = (ev: Event) => {
      const at = ev.target as Element;
      if (!box.current?.contains(at) && !at.closest?.(".jr-more")) onClose();
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("pointerdown", outside);
    addEventListener("scroll", onClose, { passive: true });
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("pointerdown", outside);
      removeEventListener("scroll", onClose);
    };
  }, [onClose]);
  const up = y > innerHeight * 0.6;
  return (
    <div ref={box} className="jr-things" role="dialog" aria-label={tn("{n} thing", "{n} things", mark.events.length)} tabIndex={-1}
      style={{ left: Math.max(8, Math.min(x, innerWidth - 316)), ...(up ? { bottom: innerHeight - y + 26 } : { top: y + 4 }) }}>
      <ul>
        {[...mark.events].sort((a, b) => a.start.localeCompare(b.start)).map((e) => (
          <li key={e.id} className={`cat-${e.category}`}>
            {e.url ? <a href={e.url}>{e.title}</a> : <span>{e.title}</span>}
            <small>{e.dates_label}</small>
          </li>
        ))}
      </ul>
    </div>
  );
}

const Plane = () => (
  <svg viewBox="0 0 24 24" width="15" height="15" aria-hidden="true"><path fill="currentColor" d="M21.5 3.2c-.9-.9-2.4-.6-3.6.6l-3.300 3.300-9.300-2.400-1.900 1.900 7.600 4.100-3.300 3.400-2.900-.4-1.500 1.500 3.700 1.800 1.800 3.700 1.500-1.500-.4-2.900 3.400-3.300 4.100 7.600 1.900-1.900-2.400-9.300 3.300-3.300c1.200-1.200 1.500-2.700.6-3.600z" /></svg>
);

/* Left and width for something from x1 to x2, cut off just outside the frame so huge cards stay cheap to draw. */
function span_(x1: number, x2: number, width: number): CSSProperties {
  const left = Math.max(-20, x1), right = Math.min(width + 20, x2);
  return { left, width: Math.max(8, right - left) };
}

function Tip({ x, y, item }: { x: number; y: number; item: FeedStay | FeedEvent }) {
  const stay = "level" in item ? item : null;
  const place = item.place ? `${item.place.name}${item.place.country ? `, ${item.place.country}` : ""}` : "";
  return (
    <div className="jr-tip" role="presentation" style={{ left: Math.max(8, Math.min(x - 20, innerWidth - 260)), top: y - 10 }}>
      <strong>{item.title}</strong>
      {place && place !== item.title && <span>{place}</span>}
      <span>{item.dates_label}{stay ? ` · ${length(stay)}` : ""}</span>
      {stay && stay.category !== "hidden" && <span className="muted">{stay.category}{stay.status && stay.status !== "confirmed" ? ` · ${stay.status}` : ""}</span>}
      {stay?.overlap && <span className="hot">{t("A friend is here too")}</span>}
    </div>
  );
}

/* --- Phones: time runs down, a column per person --- */

/** Where the label of days with a friend goes: on the band's lower edge, or the
    upper one, whichever leaves the stays' names readable; nowhere if neither does. */
export function meetLabel(top: number, bottom: number, heads: { top: number; text: number }[], upper: boolean): "top" | "bottom" | null {
  const clear = (at: number) => !heads.some((h) => at + 9 > h.top && at - 9 < h.top + h.text);
  const order = upper ? ["top"] as const : ["bottom", "top"] as const;
  return order.find((edge) => clear(edge === "top" ? top : bottom)) ?? null;
}

const LABEL = 38;   // px: room for a mark's label on two lines
const BUNCH = 30;   // px: marks closer than this down the column can't both be read

/** Items in order of where they sit, grouped where they would overlap. */
export function bunches<T>(items: T[], at: (item: T) => number, gap = BUNCH): T[][] {
  const out: T[][] = [];
  let last = -Infinity;
  for (const item of [...items].sort((a, b) => at(a) - at(b))) {
    if (out.length && at(item) - last < gap) out[out.length - 1].push(item);
    else out.push([item]);
    last = at(item);
  }
  return out;
}

const SCALES = [3, 6, 11];   // px per day
const COLUMNS = 3;
const MONTH_NAME = 42;   // px: a month's name with its year under it

/** The first month with room for its name. The last days of the one before
    today's would have theirs lie on the next, so they go without. */
export function firstNamed(months: number[], y: (ms: number) => number): number {
  return months.length > 1 && y(months[1]) < MONTH_NAME ? 1 : 0;
}

function Down({ feed, today, blocks = [], past = false, from = "", to = "" }: Props) {
  const [scale, setScale] = useState(1);
  const px = SCALES[scale];
  const now = utc(today);
  const todayMark = useRef<HTMLDivElement>(null);

  const all = [...feed.stays, ...feed.events];
  const starts = [...all.map((s) => utc(s.start)), ...blocks.map((b) => utc(b.start)), now];
  const ends = [...all.map((s) => utc(s.end_exclusive)), ...blocks.map((b) => utc(b.end) + DAY), now + DAY];
  // Without the past, the page starts at today: a stay you are in now is cut off above.
  const start = past || from || to ? Math.min(...starts) - 5 * DAY : now - 4 * DAY;
  const last = new Date(Math.max(...ends));
  const end = Date.UTC(last.getUTCFullYear(), last.getUTCMonth() + 1, 1);
  const y = (ms: number) => Math.max(0, ((ms - start) / DAY) * px);
  const months = monthStarts({ start, end: end - DAY });
  const named = firstNamed(months, y);
  const together = useMemo(() => meetings(feed.stays), [feed]);
  // Three people side by side is what a phone can hold: your column stays, the others move along beside it.
  const fixed = feed.people[0]?.is_me ? 1 : 0;
  const room = COLUMNS - fixed, others = feed.people.length - fixed;
  const [moved, setMoved] = useState(0);
  const first = Math.max(0, Math.min(moved, others - room));
  const people = [...feed.people.slice(0, fixed), ...feed.people.slice(fixed + first, fixed + first + room)];
  const move = (by: number) => setMoved(Math.max(0, Math.min(first + by, others - room)));
  const swipe = useRef<{ x: number; y: number } | null>(null);
  // A stay runs to the morning you leave, so the next one can start that day beside nothing.
  const until = (s: FeedStay) => Math.max(utc(s.start) + DAY, utc(s.end));
  /** Where the names of someone's stays are, in px from the top. */
  const headsOf = (person: number) => feed.stays.filter((s) => s.person === person).map((s) => {
    const top = y(utc(s.start)), height = Math.max(22, y(until(s)) - top - 2);
    return { top, text: height > 62 ? 58 : height > 44 ? 40 : 21 };
  });
  const column = (person: number) => people.findIndex((p) => p.id === person);

  // Open at today (or at the first plan, if everything is still ahead) rather than at the top of the oldest month.
  useEffect(() => {
    const el = todayMark.current;
    if (el && el.getBoundingClientRect().top > innerHeight * 0.6) el.scrollIntoView({ block: "center" });
  }, []);

  return (
    <div className="jr jr-down">
      <div className="jr-tools">
        {others > room && (
          <div className="jr-move" role="group" aria-label={t("People")}>
            <button type="button" className="chip" aria-label={t("Earlier people")} disabled={first === 0} onClick={() => move(-room)}><Icon name="chevron" className="flip" /></button>
            <span aria-live="polite">{t("{from}–{to} of {n} people", { from: first + 1, to: Math.min(first + room, others), n: others })}</span>
            <button type="button" className="chip" aria-label={t("More people")} disabled={first >= others - room} onClick={() => move(room)}><Icon name="chevron" /></button>
          </div>
        )}
        <div className="segmented" role="group" aria-label={t("Zoom")}>
          <button type="button" aria-label={t("Zoom out")} disabled={scale === 0} onClick={() => setScale((s) => Math.max(0, s - 1))}><Icon name="minus" /></button>
          <button type="button" aria-label={t("Zoom in")} disabled={scale === SCALES.length - 1} onClick={() => setScale((s) => Math.min(SCALES.length - 1, s + 1))}><Icon name="plus" /></button>
        </div>
      </div>
      <div className="jr-cols" style={{ "--people": people.length } as CSSProperties}
        onTouchStart={(ev) => { swipe.current = ev.touches.length === 1 ? { x: ev.touches[0].clientX, y: ev.touches[0].clientY } : null; }}
        onTouchEnd={(ev) => {
          const from = swipe.current, to = ev.changedTouches[0];
          swipe.current = null;
          if (!from || others <= room) return;
          const dx = (to.clientX - from.x) * (document.documentElement.dir === "rtl" ? -1 : 1), dy = to.clientY - from.y;
          if (Math.abs(dx) > 48 && Math.abs(dx) > 2 * Math.abs(dy)) move(dx < 0 ? room : -room);
        }}>
        <div className="jr-heads">
          <span />
          {people.map((p) => <span key={p.id} className="jr-head"><Face person={p} /><b>{p.is_me ? t("You") : p.name}</b></span>)}
        </div>
        <div className="jr-body" style={{ height: y(end) }}>
          <div className="jr-months" aria-hidden="true">
            {months.map((at, i) => {
              const d = new Date(at);
              return (
                <div key={at} className={`jr-month${d.getUTCMonth() % 2 ? "" : " odd"}`} style={{ top: Math.max(0, y(at)), height: y(months[i + 1] ?? end) - Math.max(0, y(at)) }}>
                  {i >= named && <span>{monthName(d.getUTCMonth())}{(d.getUTCMonth() === 0 || i === named) && <small>{d.getUTCFullYear()}</small>}</span>}
                </div>
              );
            })}
          </div>
          {now >= start && now <= end && <div className="jr-now" ref={todayMark} style={{ top: y(now + DAY / 2) }} aria-hidden="true"><b>{t("Today")}</b></div>}
          {/* In front of the cards, which fill the column: behind them it could not be seen. */}
          {together.flatMap((m) => [[m.a, m.b], [m.b, m.a]].map(([person, other]) => {
            const col = column(person), friend = feed.people.find((p) => p.id === other);
            if (col < 0 || !friend) return null;
            // The label hangs on the band's lower edge. When another band starts where this
            // one ends (with a friend one day, near them the next), its label would land on
            // this one: so this one's goes on the upper edge instead.
            const followed = together.some((o) => o !== m && o.start === m.end && (o.a === person || o.b === person));
            const edge = meetLabel(y(m.start), y(m.end), headsOf(person), followed);
            return (
              <div key={`${m.key}-${person}`} className={`jr-meet${edge === "top" ? " lead" : ""}`} aria-hidden="true" style={{ top: y(m.start), height: y(m.end) - y(m.start), "--col": col } as CSSProperties}>
                {edge && <span>{m.close ? (friend.is_me ? t("Near you") : t("Near {name}", { name: friend.name })) : friend.is_me ? t("With you") : t("With {name}", { name: friend.name })}</span>}
              </div>
            );
          }))}
          {people.map((p, index) => {
            const stays = feed.stays.filter((s) => s.person === p.id).sort((a, b) => utc(a.start) - utc(b.start));
            const side = lanes(stays, (s) => utc(s.start), until);
            const events = feed.events.filter((e) => e.person === p.id);
            // A mark on a stay's first days would sit on the stay's name: it goes just under it.
            const heads = headsOf(p.id);
            const at = (e: FeedEvent) => {
              const here = y(utc(e.start));
              const head = heads.find((h) => here > h.top - LABEL && here < h.top + h.text);
              if (!head) return here;
              // Just before the stay starts: clear above its name, where two lines of label fit.
              return here < head.top ? head.top - LABEL : head.top + head.text;
            };
            return (
              <div key={p.id} className="jr-col" style={{ "--col": index } as CSSProperties} role="list" aria-label={`${p.name}: ${tn("{n} stay", "{n} stays", stays.length)}`}>
                {blocks.filter((b) => b.person === p.id).map((b) => (
                  <a key={b.url} href={b.url} className="jr-block" style={{ top: y(utc(b.start)), height: y(utc(b.end) + DAY) - y(utc(b.start)) }}>
                    <span><b>{b.label}</b> {tn("{n} option", "{n} options", b.count)}</span>
                  </a>
                ))}
                {stays.map((s, i) => {
                  const next = stays[i + 1];
                  if (!next || side.get(next) !== side.get(s)) return null;
                  const from = y(until(s)) + 3, to = y(utc(next.start)) - 3;
                  return to - from > 10 ? <i key={`leg${s.id}`} className="jr-leg" aria-hidden="true" style={{ top: from, height: to - from }} /> : null;
                })}
                {stays.map((s) => {
                  const top = y(utc(s.start)), height = Math.max(22, y(until(s)) - top - 2);
                  const lane = side.get(s)!;
                  // A stay inside another (a weekend away) sits on top of it, set in from the left.
                  const style: CSSProperties = { top, height, left: `${Math.min(lane, 2) * 34}%`, right: 0, zIndex: 2 + lane };
                  const text = (
                    <span className="jr-text">
                      <b>{s.title}</b>
                      {height > 44 && <small>{short(s.dates_label)}</small>}
                      {height > 62 && <small>{length(s)}</small>}
                    </span>
                  );
                  const label = `${s.title}, ${s.dates_label}, ${length(s)}${s.overlap ? `, ${t("overlaps with a friend")}` : ""}`;
                  const cls = `jr-stay ${classes(s)}${lane ? " inner" : ""}`;
                  return s.url
                    ? <a key={s.id} role="listitem" href={s.url} className={cls} style={style} aria-label={label}>{text}</a>
                    : <span key={s.id} role="listitem" className={cls} style={style} aria-label={label}>{text}</span>;
                })}
                {bunches(events, at).map((bunch) => {
                  const e = bunch[0];
                  const style: CSSProperties = { top: at(e) };
                  if (bunch.length > 1) {
                    // Marks a few pixels apart would sit on top of each other: one label that opens them.
                    return (
                      <details key={e.id} role="listitem" className={`jr-mark jr-bunch cat-${e.category}`} style={style}>
                        <summary><i aria-hidden="true" />{tn("{n} thing here", "{n} things here", bunch.length)}</summary>
                        <ul>
                          {bunch.map((one) => (
                            <li key={one.id} className={`cat-${one.category}`}>
                              {one.url ? <a href={one.url}>{one.title}</a> : <span>{one.title}</span>}
                              <small>{one.dates_label}</small>
                            </li>
                          ))}
                        </ul>
                      </details>
                    );
                  }
                  // Two lines at most: a long name would run down over the stay below it.
                  const inner = <><i aria-hidden="true" /><span className="jr-mark-text">{e.title}</span></>;
                  return e.url
                    ? <a key={e.id} role="listitem" href={e.url} className={`jr-mark cat-${e.category}`} style={style} title={e.title} aria-label={`${e.title}, ${e.dates_label}`}>{inner}</a>
                    : <span key={e.id} role="listitem" className={`jr-mark cat-${e.category}`} style={style} title={e.title}>{inner}</span>;
                })}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
