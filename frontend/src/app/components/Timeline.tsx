/* The timeline: a row per person, stays as bars, events as markers. Drag to
   move, pinch or the buttons to zoom. Every bar is a link, so it works with a
   keyboard and a screen reader as a list of stays per person. */
import { type CSSProperties, type ReactNode, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { DAY, type View, axis, clampView, iso, lanes, panView, utc, zoomView } from "../lib/time";
import { visit } from "../lib/router";
import type { Feed, FeedEvent, FeedStay } from "../types";
import { Icon } from "./Icon";

const BAR = 30;      // height of a stay's bar and its gap, in px
const MARK = 24;     // the same for an event
const PAD = 8;

export interface Block { person: number; start: string; end: string; label: string; url: string; count: number }

interface Props {
  feed: Feed;
  today: string;
  /** Undecided stretches, drawn behind the bars as one soft block each. */
  blocks?: Block[];
  empty?: ReactNode;
}

function initialView(feed: Feed, today: string): View {
  const now = utc(today);
  const starts = feed.stays.map((s) => utc(s.start));
  const first = starts.length ? Math.max(now - 14 * DAY, Math.min(...starts)) : now - 14 * DAY;
  return { start: first, end: first + (innerWidth <= 760 ? 60 : 120) * DAY };
}

export function Timeline({ feed, today, blocks = [], empty }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  const [view, setView] = useState(() => initialView(feed, today));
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

  const span = view.end - view.start;
  const x = (ms: number) => ((ms - view.start) / span) * width;
  const now = utc(today);
  const ticks = useMemo(() => axis(view, width || 1), [view, width]);

  const rows = useMemo(() => feed.people.map((p) => {
    const stays = feed.stays.filter((s) => s.person === p.id);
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
    // A drag that ends over a bar must not open it.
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
    if ((ev.target as Element).closest("a, .tl-bar, .tl-mark")) return;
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

  // Events sit under a person's stays, in as many rows as it takes at this zoom for their names not to run together.
  const laid = rows.map((r) => {
    const events = feed.events.filter((e) => e.person === r.person.id);
    const marks = lanes(events, (e) => x(utc(e.start)), (e) => Math.max(x(utc(e.end_exclusive)), x(utc(e.start)) + e.title.length * 6.6 + 26), 6);
    const markRows = events.length ? Math.max(...marks.values()) + 1 : 0;
    return { ...r, events, marks, height: PAD * 2 + r.lanes * BAR + markRows * MARK };
  });
  const total = feed.stays.length + feed.events.length;
  return (
    <div className="tl">
      <div className="tl-tools">
        <div className="segmented" role="group" aria-label="Show">
          <button type="button" onClick={() => ahead(90)}>3 months</button>
          <button type="button" onClick={() => ahead(365)}>Year</button>
          <button type="button" onClick={fit}>All</button>
        </div>
        <div className="segmented" role="group" aria-label="Zoom">
          <button type="button" aria-label="Zoom out" onClick={() => setView((v) => zoomView(v, 1 / 0.6))}><Icon name="minus" /></button>
          <button type="button" aria-label="Zoom in" onClick={() => setView((v) => zoomView(v, 0.6))}><Icon name="plus" /></button>
        </div>
      </div>
      {total === 0 && empty}
      <div className="tl-frame" style={{ display: total === 0 && empty ? "none" : undefined }}>
        <div className="tl-names" aria-hidden="true">
          <div className="tl-axis-space" />
          {laid.map((r) => (
            <div key={r.person.id} className="tl-name" style={{ height: r.height }}>
              <span className="dot" style={{ background: r.person.colour }} /><span>{r.person.name}</span>
            </div>
          ))}
        </div>
        <div className="tl-scroll" ref={box} tabIndex={0} role="group"
          aria-label="Timeline. Arrow keys move it, plus and minus zoom."
          onPointerDown={onDown} onPointerMove={onMove} onPointerUp={onUp} onPointerCancel={onUp} onKeyDown={onKey}>
          <div className="tl-axis">
            <div className="tl-major">
              {ticks.major.map((t, i) => {
                const left = Math.max(0, x(t.at));
                const next = ticks.major[i + 1] ? x(ticks.major[i + 1].at) : width;
                return next - left > 40 ? <span key={t.at} style={{ left, maxWidth: next - left }}>{t.label}</span> : null;
              })}
            </div>
            <div className="tl-minor">
              {ticks.minor.map((t) => <span key={t.at} style={{ left: x(t.at) }}>{t.label}</span>)}
            </div>
          </div>
          <div className="tl-grid" aria-hidden="true">
            {ticks.minor.map((t) => <i key={t.at} style={{ left: x(t.at) }} />)}
            {ticks.major.map((t) => <i key={`M${t.at}`} className="major" style={{ left: x(t.at) }} />)}
            {now >= view.start && now <= view.end && <i className="today" style={{ left: x(now + DAY / 2) }} />}
          </div>
          {laid.map((r) => {
            const { events, marks } = r;
            const top = PAD + r.lanes * BAR;
            return (
              <div key={r.person.id} className="tl-row" style={{ height: r.height }}
                role="list" aria-label={`${r.person.name}: ${r.stays.length} stay${r.stays.length === 1 ? "" : "s"}`}
                onDoubleClick={(ev) => addAt(ev, r.person.id)}>
                {blocks.filter((b) => b.person === r.person.id).map((b) => (
                  <a key={b.url} href={b.url} className="tl-block" style={span_(x(utc(b.start)), x(utc(b.end) + DAY), width)}>
                    <span>{b.label} · {b.count} option{b.count === 1 ? "" : "s"}</span>
                  </a>
                ))}
                {r.stays.map((s) => {
                  const left = x(utc(s.start)), right = x(utc(s.end_exclusive));
                  if (right < -50 || left > width + 50) return null;
                  const style: CSSProperties = { ...span_(left, right, width), top: PAD + r.stayRows.get(s)! * BAR };
                  const inset = Math.max(0, Math.min(-left, right - left - 40));
                  const classes = `tl-bar cat-${s.category} status-${s.status ?? "confirmed"} precision-${s.date_precision}${s.overlap ? " has-overlap" : ""}`;
                  const text = <span style={{ paddingLeft: inset }}>{s.title}</span>;
                  const label = `${s.title}, ${s.dates_label}${s.overlap ? ", overlaps with a friend" : ""}`;
                  return s.url
                    ? <a key={s.id} role="listitem" href={s.url} className={classes} style={style} aria-label={label} draggable={false} {...tip(s)}>{text}</a>
                    : <span key={s.id} role="listitem" className={classes} style={style} aria-label={label} {...tip(s)}>{text}</span>;
                })}
                {events.map((e) => {
                  const left = x(utc(e.start));
                  if (left > width + 50 || left < -400) return null;
                  const style: CSSProperties = { left, top: top + marks.get(e)! * MARK, minWidth: Math.max(0, x(utc(e.end_exclusive)) - left) };
                  const classes = `tl-mark cat-${e.category}`;
                  const inner = <><i aria-hidden="true">◆</i>{e.title}</>;
                  return e.url
                    ? <a key={e.id} role="listitem" href={e.url} className={classes} style={style} aria-label={`${e.title}, ${e.dates_label}`} draggable={false} {...tip(e)}>{inner}</a>
                    : <span key={e.id} role="listitem" className={classes} style={style} {...tip(e)}>{inner}</span>;
                })}
              </div>
            );
          })}
        </div>
      </div>
      {hover && <Tip {...hover} />}
    </div>
  );
}

/* Left and width for something from x1 to x2, cut off just outside the frame so huge bars stay cheap to draw. */
function span_(x1: number, x2: number, width: number): CSSProperties {
  const left = Math.max(-20, x1), right = Math.min(width + 20, x2);
  return { left, width: Math.max(6, right - left) };
}

function Tip({ x, y, item }: { x: number; y: number; item: FeedStay | FeedEvent }) {
  const stay = "level" in item ? item : null;
  const where = item.place ? `${item.place.name}${item.place.country ? `, ${item.place.country}` : ""}` : "";
  return (
    <div className="tl-tip" role="presentation" style={{ left: Math.min(x, innerWidth - 240), top: y - 8 }}>
      <strong>{item.title}</strong>
      {where && where !== item.title && <span>{where}</span>}
      <span>{item.dates_label}</span>
      {stay && stay.category !== "hidden" && <span className="muted">{stay.category}{stay.status && stay.status !== "confirmed" ? ` · ${stay.status}` : ""}</span>}
      {stay?.overlap && <span className="hot">Overlaps with a friend</span>}
    </div>
  );
}
