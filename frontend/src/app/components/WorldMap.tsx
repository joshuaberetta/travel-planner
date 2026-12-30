/* A map: country outlines, pins and arcs between them, and once zoomed in the
   streets (lib/streets.ts, fetched only then) in place of the outlines. The
   frame is the colour of the sea and the world always fills it, so there is no
   "unfolded map on a white page". Colours come from CSS variables, so it
   follows the light and dark themes. */
import { select } from "d3-selection";
import "d3-transition";
import { type D3ZoomEvent, type ZoomBehavior, zoom as d3zoom, zoomIdentity, type ZoomTransform } from "d3-zoom";
import { type ReactNode, type Ref, memo, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from "react";
import { fan, middle, reach, settled } from "../lib/groups";
import type { Streets } from "../lib/streets";
import { FLAT_BOTTOM, FLAT_TOP, type LngLat, WIDTH, type World, arcPath, flat, loadFlatWorld, scaleOf, unflat, zoomOf } from "../lib/world";
import { report } from "../lib/errors";
import { Icon } from "./Icon";
import { LogoMark } from "./LogoMark";
import { isRtl, t } from "../../i18n";

export interface Pin {
  key: string;
  lng: number;
  lat: number;
  label: string;
  /** Said by a screen reader, e.g. "Lisbon: 2 stays". */
  title: string;
  className?: string;
  ring?: string | null;
  count?: number;
  halo?: boolean;
  /** Drawn, but left out when the map fits itself to its pins. */
  aside?: boolean;
}

export interface Arc { key: string; from: LngLat; to: LngLat; colour: string; tentative?: boolean; active?: boolean }

/** Something on the move: a person between two places, drawn where they are right now. In map units (see arcPoint). */
export interface Mover { key: string; x: number; y: number; colour: string; label: string; moving?: boolean }

export interface MapHandle {
  /** Show every pin (or the ones given), with room for the arcs and names around them. */
  fit: (animate?: boolean, keys?: string[]) => void;
  flyTo: (lng: number, lat: number, minZoom?: number) => void;
  zoomBy: (factor: number) => void;
  /** Frame everything again, but only if this pin can't be seen now. */
  reveal: (key: string) => void;
}

/** Space, in px, taken by things laid over the map: "the middle" is the middle of what's left. */
export interface Inset { top?: number; right?: number; bottom?: number; left?: number }

interface Props {
  pins: Pin[];
  arcs?: Arc[];
  countries?: string[];
  selected?: string | null;
  /** Called with a pin's key, or null for a tap on open sea. Leave out for a map that only shows. */
  onSelect?: (key: string | null) => void;
  /** Pins that cover each other are drawn as one with a number. */
  group?: boolean;
  /** The page is the map: one finger moves it. Anywhere else one finger scrolls the page and two move the map. The page brings its own buttons. */
  full?: boolean;
  /** A small picture of a map, to look at only. */
  fixed?: boolean;
  /** Where to look at first: all the pins, or one spot. */
  start?: { lng: number; lat: number; zoom: number };
  inset?: Inset;
  movers?: Mover[];
  /** The pins the first look should show, when not all of them. */
  look?: string[];
  /** How far in the first look may go to fit pins that are close together, in px per map unit (see scaleOf). */
  closest?: number;
  /** What the page lets through, such as a chosen list: when it changes, the map frames its pins again. */
  view?: string;
  /** Wait before the first look, e.g. until the page knows its inset. */
  hold?: boolean;
  label: string;
  className?: string;
  children?: ReactNode;
  ref?: Ref<MapHandle>;
}

const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

/** A town and what is around it; and a few streets, for places within one town. */
export const TOWN = scaleOf(10), STREETS = scaleOf(15.5);
/** How large a number for several pins is drawn. */
const NUMBER = 11;
const DEEPEST = scaleOf(19);
/** Px at the side the zoom buttons are on: no pin may open under them. */
const BUTTONS = 48;
/** The streets are fetched from here in, and take over from the outlines between the next two. */
const FETCH = 4.3, FADE = 5, OVER = 6;

const Outlines = memo(function Outlines({ world, countries }: { world: World; countries: string[] }) {
  const tinted = [...new Set(countries)].map((c) => world.countries.get(c)).filter(Boolean);
  return (
    <>
      <path className="grid" d={world.grid} />
      <path className="shore" d={world.land} />
      <path className="land" d={world.land} />
      <g className="visited">{tinted.map((d, i) => <path key={i} d={d} />)}</g>
      <path className="borders" d={world.borders} />
    </>
  );
});

const Arcs = memo(function Arcs({ arcs, picked }: { arcs: Arc[]; picked: boolean }) {
  const seen = new Map<string, number>();
  return (
    <g className={`arcs${picked ? " picked" : ""}`}>
      {arcs.map((a) => {
        const pair = [String(a.from), String(a.to)].sort().join("|");
        const nth = seen.get(pair) ?? 0;
        seen.set(pair, nth + 1);
        return <path key={a.key} d={arcPath(a.from, a.to, nth)} style={{ stroke: a.colour }}
          className={`${a.tentative ? "tentative" : ""}${a.active ? " active" : ""}`} />;
      })}
    </g>
  );
});

export function WorldMap({ pins, arcs = [], countries = [], selected = null, onSelect, start, movers, look: first, closest = TOWN, group, full, fixed, inset, hold, view, label, className = "", children, ref }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const layer = useRef<SVGGElement>(null);
  const lines = useRef<SVGGElement>(null);
  const under = useRef<HTMLDivElement>(null);
  const streets = useRef<Streets>(null);
  const zoomer = useRef<ZoomBehavior<SVGSVGElement, unknown>>(null);
  const [world, setWorld] = useState<World | null>(null);
  const [failed, setFailed] = useState(false);
  const [size, setSize] = useState<[number, number]>([0, 0]);
  const [zoomed, setT] = useState<ZoomTransform>(zoomIdentity);
  const [close, setClose] = useState(false);
  const [street, setStreet] = useState<"" | "ready" | "failed">("");
  const [fanned, setFanned] = useState("");
  const [hint, setHint] = useState(false);
  const looked = useRef(false);
  const tap = useRef({ at: 0, x: 0, y: 0, moved: false });
  const start1 = useRef<[number, number]>([0, 0]);
  const interactive = !!onSelect;
  const live = useRef({ pins, inset, size, closest, t: zoomed });
  live.current = { pins, inset, size, closest, t: zoomed };

  useEffect(() => {
    let on = true;
    loadFlatWorld().then((w) => { if (on) setWorld(w); }, (err) => { report(err); if (on) setFailed(true); });
    return () => { on = false; };
  }, []);

  const placed = useMemo(() => pins.map((p) => {
    const [x, y] = flat([p.lng, p.lat]);
    return { ...p, x, y };
  }), [pins]);

  const look = (x: number, y: number, k: number, animate = false, pad: Inset = live.current.inset ?? {}) => {
    const { size: [w, h] } = live.current;
    const z = zoomer.current;
    if (!z || !svg.current || !w) return;
    const [min, max] = z.scaleExtent();
    k = Math.min(max, Math.max(min, k));
    const cx = (pad.left ?? 0) + (w - (pad.left ?? 0) - (pad.right ?? 0)) / 2;
    const cy = (pad.top ?? 0) + (h - (pad.top ?? 0) - (pad.bottom ?? 0)) / 2;
    const to = zoomIdentity.translate(cx - x * k, cy - y * k).scale(k);
    const sel = select(svg.current);
    if (animate && !still()) sel.transition().duration(650).call(z.transform, to);
    else sel.call(z.transform, to);
  };

  /** Show these pins, no closer than `most` and no further out than `least`. */
  const frameOn = (shown: { x: number; y: number }[], most: number, least = 0, animate = false) => {
    const { inset, size: [w, h] } = live.current;
    if (!shown.length || !w) return;
    const pad = { ...inset };
    if (!fixed && isRtl()) pad.left = (pad.left ?? 0) + BUTTONS;
    else if (!fixed) pad.right = (pad.right ?? 0) + BUTTONS;
    const xs = shown.map((p) => p.x), ys = shown.map((p) => p.y);
    const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
    const edge = Math.min(w < 480 ? 40 : 90, h * 0.17);
    const lift = arcs.length ? (x1 - x0) * 0.12 : 0;  // arcs rise above the pins
    const freeW = w - (pad.left ?? 0) - (pad.right ?? 0) - edge * 2;
    const freeH = h - (pad.top ?? 0) - (pad.bottom ?? 0) - edge * 2;
    const k = Math.max(least, Math.min(freeW / (x1 - x0 || 1e-9), freeH / (y1 - y0 + lift || 1e-9), most));
    look((x0 + x1) / 2, (y0 - lift + y1) / 2, k, animate, pad);
  };

  const handle = useRef<MapHandle>(null!);
  handle.current = {
    fit(animate = false, keys) {
      // Side pins (where friends are based) are drawn but don't decide the view, unless they are all there is.
      const main = placed.some((p) => !p.aside) ? placed.filter((p) => !p.aside) : placed;
      frameOn(keys ? placed.filter((p) => keys.includes(p.key)) : main, live.current.closest, 0, animate);
    },
    flyTo(lng, lat, minZoom = 3) {
      const [x, y] = flat([lng, lat]);
      look(x, y, Math.max(live.current.t.k, minZoom), true);
    },
    zoomBy(factor) {
      const z = zoomer.current;
      if (!z || !svg.current) return;
      // Around the picked pin when it can be seen, so it stays put; else around the middle of what isn't covered.
      const { inset: pad = {}, size: [w, h], t: now } = live.current;
      const on = placed.find((p) => p.key === selected), spot = on && now.apply([on.x, on.y]);
      const seen = spot && spot[0] > 0 && spot[0] < w && spot[1] > 0 && spot[1] < h;
      const around: [number, number] = seen ? spot : [((pad.left ?? 0) + w - (pad.right ?? 0)) / 2, ((pad.top ?? 0) + h - (pad.bottom ?? 0)) / 2];
      const sel = select(svg.current);
      if (still()) sel.call(z.scaleBy, factor, around); else sel.transition().duration(250).call(z.scaleBy, factor, around);
    },
    reveal(key) {
      const pin = placed.find((p) => p.key === key), { inset: pad = {}, size: [w, h], t: now } = live.current;
      if (!pin || !w || !looked.current) return;
      const [x, y] = now.apply([pin.x, pin.y]), edge = 12;
      const seen = x > (pad.left ?? 0) + edge && x < w - (pad.right ?? 0) - edge && y > (pad.top ?? 0) + edge && y < h - (pad.bottom ?? 0) - edge;
      if (!seen) handle.current.fit(true);
    },
  };
  useImperativeHandle(ref, () => ({
    fit: (...a) => handle.current.fit(...a),
    flyTo: (...a) => handle.current.flyTo(...a),
    zoomBy: (...a) => handle.current.zoomBy(...a),
    reveal: (...a) => handle.current.reveal(...a),
  }), []);

  // The world may slide out from under what is laid over the map, and no further.
  const bound = (min: number) => {
    const pad = live.current.inset ?? {};
    zoomer.current?.translateExtent([
      [-(pad.left ?? 0) / min, FLAT_TOP - (pad.top ?? 0) / min],
      [WIDTH + (pad.right ?? 0) / min, FLAT_BOTTOM + (pad.bottom ?? 0) / min],
    ]);
  };
  useEffect(() => {
    const z = zoomer.current;
    if (z && size[0]) bound(z.scaleExtent()[0]);
  }, [inset?.left, inset?.right, inset?.top, inset?.bottom, size]);

  // Size, and how far out the map can go: never so far that it stops filling the frame.
  useLayoutEffect(() => {
    const el = frame.current!, drawing = svg.current!;
    const z = d3zoom<SVGSVGElement, unknown>().on("zoom", (ev: D3ZoomEvent<SVGSVGElement, unknown>) => {
      const at = ev.transform, zoom = zoomOf(at.k), [w, h] = live.current.size;
      layer.current?.setAttribute("transform", at.toString());
      lines.current?.setAttribute("transform", at.toString());
      if (zoom > FETCH && w) {
        setClose(true);
        streets.current?.move(unflat(at.invert([w / 2, h / 2])), zoom);
      }
      live.current.t = at;  // a resize may come before the next render
      setT(at);
    }).filter((ev: MouseEvent & TouchEvent) => {
      // One finger scrolls the page, and so does the wheel over a map that only shows.
      if (ev.type.startsWith("touch")) return !!full || ev.touches.length > 1;
      if (ev.type === "wheel") return interactive || ev.ctrlKey;
      return !ev.ctrlKey && !ev.button;
    });
    zoomer.current = z;
    if (!fixed) select(svg.current!).call(z);
    const measure = () => {
      const { clientWidth: w, clientHeight: h } = el;
      if (!w || !h) return;
      const [ow, oh] = live.current.size;
      if (w === ow && h === oh) return;
      const old = live.current.t;
      const centre = ow ? old.invert([ow / 2, oh / 2]) : null;
      const min = Math.max(w / WIDTH, (h / (FLAT_BOTTOM - FLAT_TOP)) * 0.86);
      z.extent([[0, 0], [w, h]]).scaleExtent([min, DEEPEST]);
      bound(min);
      live.current.size = [w, h];
      setSize([w, h]);
      if (centre) {
        const k = Math.max(old.k, min);
        select(svg.current!).call(z.transform, zoomIdentity.translate(w / 2 - centre[0] * k, h / 2 - centre[1] * k).scale(k));
      } else {
        select(svg.current!).call(z.transform, zoomIdentity.translate(w / 2 - (WIDTH / 2) * min, h / 2 - flat([0, 25])[1] * min).scale(min));
      }
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => { observer.disconnect(); select(drawing).on(".zoom", null); };
  }, [interactive, full, fixed]);

  // The streets, from the first time the map is close enough to want them.
  useEffect(() => {
    if (!close || fixed) return;
    let on = true;
    import("../lib/streets").then(({ drawStreets }) => {
      if (!on || !under.current) return;
      const { t: at, size: [w, h] } = live.current;
      streets.current = drawStreets(under.current, unflat(at.invert([w / 2, h / 2])), zoomOf(at.k),
        () => { if (on) setStreet("ready"); }, () => { if (on) setStreet("failed"); });
    }).catch((err) => { report(err); if (on) setStreet("failed"); });
    return () => { on = false; streets.current?.remove(); streets.current = null; };
  }, [close, fixed]);

  // The first look, once there is a size and something to look at.
  useEffect(() => {
    if (looked.current || !size[0] || hold) return;
    if (start) {
      const [x, y] = flat([start.lng, start.lat]);
      look(x, y, start.zoom);
      looked.current = true;
    } else if (placed.length) {
      handle.current.fit(false, first);
      looked.current = true;
    }
  }, [size, placed, start, hold]);  // eslint-disable-line react-hooks/exhaustive-deps -- look() reads the latest values itself

  // Something else was chosen to look at. Any other change leaves the map where the person put it.
  const viewed = useRef(view);
  useEffect(() => {
    if (viewed.current === view) return;
    viewed.current = view;
    if (!looked.current) return;
    setFanned("");
    handle.current.fit(true);
  }, [view]);

  const [w, h] = size;
  const small = w < 480;
  // Screen positions, and which names fit without running into a pin or another name.
  const drawn = useMemo(() => {
    let at = placed.map((p) => {
      const r = p.aside ? 5 : ((p.count ?? 1) > 1 ? 10 : 7) - (small ? 1 : 0) + (p.key === selected ? 2 : 0);
      const [sx, sy] = zoomed.apply([p.x, p.y]);
      return { ...p, r, sx, sy, wide: p.label.length * 7 + 4, side: "" as "" | "start" | "end", from: null as [number, number] | null, all: null as string[] | null };
    });
    if (group) {
      at = settled([...at].sort((a, b) => Number(b.key === selected) - Number(a.key === selected)), NUMBER).flatMap((these) => {
        if (these.length === 1) return these;
        const all = these.map((p) => p.key).sort(), [sx, sy] = middle(these), key = all.join("+");
        if (key === fanned) {
          return these.sort((a, b) => a.key.localeCompare(b.key)).map((p, i) => {
            const [dx, dy] = fan(i, these.length);
            return { ...p, sx: sx + dx, sy: sy + dy, from: [sx, sy] as [number, number] };
          });
        }
        const [one] = these, label = `${one.label} +${these.length - 1}`;
        return [{
          ...one, key, all, sx, sy, r: NUMBER, count: these.length, label, wide: label.length * 7 + 4,
          ring: these.every((p) => p.ring === one.ring) ? one.ring : null,
          className: `many${one.key === selected ? " on" : ""}`,
          title: t("{n} places close together: {names}", { n: these.length, names: these.map((p) => p.label).join(", ") }),
        }];
      });
    }
    // A side pin (a friend's base) never covers a main one: on the screen it
    // steps to the lower right of the pin it would hide, whatever the zoom.
    const main = at.filter((p) => !p.aside);
    for (const p of at) {
      if (!p.aside) continue;
      const under = main.find((q) => Math.hypot(q.sx - p.sx, q.sy - p.sy) < q.r + p.r + 2);
      if (under) { const away = under.r + p.r + 3; p.sx = under.sx + away * 0.8; p.sy = under.sy + away * 0.6; }
    }
    const boxes = at.map((p) => [p.sx - p.r, p.sy - p.r, p.sx + p.r, p.sy + p.r]);
    const free = (b: number[]) => boxes.every((o) => b[0] > o[2] || b[2] < o[0] || b[1] > o[3] || b[3] < o[1]);
    // Names keep clear of the buttons in the corner.
    if (!fixed) boxes.push(isRtl() ? [0, 0, 60, 140] : [w - 60, 0, w, 140]);
    // The picked place gets its name first, then places with more stays.
    const order = [...at].sort((a, b) => Number(b.key === selected) - Number(a.key === selected) || (b.count ?? 1) - (a.count ?? 1));
    for (const p of order) {
      if (p.sx < -50 || p.sx > w + 50 || p.sy < -20 || p.sy > h + 20) continue;
      const gap = p.r + 5;
      for (const side of ["start", "end"] as const) {
        const x = side === "start" ? p.sx + gap : p.sx - gap - p.wide;
        const box = [x, p.sy - 9, x + p.wide, p.sy + 9];
        if (x > 4 && x + p.wide < w - 4 && (p.key === selected || free(box))) { p.side = side; boxes.push(box); break; }
      }
    }
    // Side pins are drawn first and numbers last, so those stay on top and take the tap.
    const layer = (p: { aside?: boolean; count?: number }) => (p.aside ? 0 : (p.count ?? 1) > 1 ? 2 : 1);
    const all = [...at].sort((a, b) => layer(a) - layer(b)), taps = reach(all, (d) => ((d as (typeof all)[0]).aside ? 12 : 20));
    return all.map((p, i) => ({ ...p, tap: taps[i] }));
  }, [placed, zoomed, selected, small, w, h, group, fanned, fixed]);

  // A tap on several pins drawn as one brings them apart: closer in, or around the spot they share.
  const openGroup = (key: string, all: string[]) => {
    const these = placed.filter((p) => all.includes(p.key));
    const far = Math.max(...these.map((p) => Math.hypot(p.x - these[0].x, p.y - these[0].y)));
    if (far * DEEPEST > 60) frameOn(these, Math.max(scaleOf(17), 70 / far), live.current.t.k * 2, true);
    else setFanned(key);
  };
  const pick = (key: string | null, all?: string[] | null) => {
    if (key && all) { openGroup(key, all); return; }
    if (key === null) setFanned("");
    onSelect?.(key);
  };
  const reset = () => {
    setFanned("");
    if (start) look(...flat([start.lng, start.lat]), start.zoom, true); else handle.current.fit(true, first);
  };
  const zoom = zoomOf(zoomed.k);
  const over = street === "ready" ? Math.min(1, Math.max(0, (zoom - FADE) / (OVER - FADE))) : 0;

  // One finger scrolls the page past the map, so say how to move it; two quick taps zoom in there.
  const fingers = fixed || full ? {} : {
    onTouchStart: (ev: React.TouchEvent) => {
      const { clientX: x, clientY: y } = ev.touches[0];
      tap.current = { ...tap.current, moved: ev.touches.length > 1 };
      start1.current = [x, y];
    },
    onTouchMove: (ev: React.TouchEvent) => {
      if (ev.touches.length > 1) { setHint(false); return; }
      const { clientX: x, clientY: y } = ev.touches[0];
      if (tap.current.moved || Math.hypot(x - start1.current[0], y - start1.current[1]) < 10) return;
      tap.current.moved = true;
      setHint(true);
    },
    onTouchCancel: () => { tap.current.moved = true; },
    onTouchEnd: (ev: React.TouchEvent) => {
      if (ev.touches.length || tap.current.moved) return;
      const { clientX: x, clientY: y } = ev.changedTouches[0], was = tap.current, now = performance.now();
      if (now - was.at < 320 && Math.hypot(x - was.x, y - was.y) < 32) {
        ev.preventDefault();
        const box = svg.current!.getBoundingClientRect(), z = zoomer.current!, sel = select(svg.current!);
        const at: [number, number] = [x - box.left, y - box.top];
        if (still()) sel.call(z.scaleBy, 2, at); else sel.transition().duration(250).call(z.scaleBy, 2, at);
        tap.current = { at: 0, x: 0, y: 0, moved: false };
      } else tap.current = { at: now, x, y, moved: false };
    },
  };
  useEffect(() => {
    if (!hint) return;
    const timer = setTimeout(() => setHint(false), 1400);
    return () => clearTimeout(timer);
  }, [hint]);
  const picked = selected !== null;
  return (
    <div ref={frame} className={`map ${fixed ? "still " : ""}${full ? "full " : ""}${over ? "on-streets " : ""}${className}`}>
      <div ref={under} className="street-map" aria-hidden="true" style={{ visibility: over ? "visible" : "hidden" }} />
      <svg ref={svg} {...fingers} viewBox={`0 0 ${w || 1} ${h || 1}`} role="group" aria-label={label}
        onClick={(ev) => { if (interactive && !(ev.target as Element).closest(".pin")) pick(null); }}>
        {/* Outlines this large are beyond what a browser draws exactly, and no use to anyone. */}
        <g ref={layer} className="world" style={{ opacity: 1 - over, display: over === 1 || zoom > 12 ? "none" : undefined }}>
          {world && <Outlines world={world} countries={countries} />}
        </g>
        <g ref={lines} className="world" style={{ display: zoom > 14 ? "none" : undefined }}>
          {world && <Arcs arcs={arcs} picked={picked && arcs.some((a) => a.active)} />}
        </g>
        <g className={`pins${picked ? " picked" : ""}`}>
          {drawn.map((p) => p.from && <path key={`leg-${p.key}`} className="leg" d={`M${p.from[0]},${p.from[1]}L${p.sx},${p.sy}`} />)}
          {drawn.map((p) => (
            <g key={p.key} className={`pin ${p.className ?? ""}${p.key === selected ? " on" : ""}`}
              transform={`translate(${p.sx.toFixed(1)},${p.sy.toFixed(1)})`}
              {...(interactive ? {
                role: "button", tabIndex: 0, "aria-label": p.title, "aria-pressed": p.key === selected,
                onClick: () => pick(p.key, p.all),
                onKeyDown: (ev: React.KeyboardEvent) => {
                  if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); pick(p.key, p.all); }
                  if (ev.key === "Escape") pick(null);
                },
              } : {})}>
              {p.halo && <circle className="halo" r={p.r + 5} />}
              <circle className="back" r={p.r} />
              <circle className="fill" r={p.r} style={p.ring ? { stroke: p.ring } : undefined} />
              {(p.count ?? 1) > 1 && <text className="count" dy="0.35em">{p.count}</text>}
              {p.side && <text className="name" dy="0.35em" textAnchor={p.side} x={p.side === "start" ? p.r + 5 : -p.r - 5}>{p.label}</text>}
              {interactive && <circle className="hit" r={p.tap} />}
            </g>
          ))}
        </g>
        {movers && (
          <g className="movers" aria-hidden="true">
            {movers.map((m) => {
              const [x, y] = zoomed.apply([m.x, m.y]);
              return (
                <g key={m.key} className={`mover${m.moving ? " moving" : ""}`} transform={`translate(${x.toFixed(1)},${y.toFixed(1)})`}>
                  <circle className="mover-glow" r={15} style={{ fill: m.colour }} />
                  <circle className="mover-dot" r={7} style={{ fill: m.colour }} />
                  <text dy="0.35em">{m.label}</text>
                </g>
              );
            })}
          </g>
        )}
      </svg>
      {!world && !failed && <div className="map-wait"><LogoMark working late size={40} /></div>}
      {failed && <p className="map-note error">{t("The map couldn't be drawn. Reload the page to try again.")}</p>}
      {!full && !fixed && (
        <div className="map-controls">
          <button type="button" aria-label={t("Zoom in")} title={t("Zoom in")} onClick={() => handle.current.zoomBy(2)}><Icon name="plus" /></button>
          <button type="button" aria-label={t("Zoom out")} title={t("Zoom out")} onClick={() => handle.current.zoomBy(1 / 2)}><Icon name="minus" /></button>
          <button type="button" aria-label={t("Show everything")} title={t("Show everything")} onClick={reset}><Icon name="fit" /></button>
        </div>
      )}
      {over > 0 && (
        <p className="map-credit" dir="ltr" style={{ bottom: inset?.bottom }}>
          <a href="https://openfreemap.org" target="_blank" rel="noreferrer">OpenFreeMap</a>{" "}
          <a href="https://www.openmaptiles.org/" target="_blank" rel="noreferrer">© OpenMapTiles</a>{" "}
          Data from <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noreferrer">OpenStreetMap</a>
        </p>
      )}
      {street === "failed" && zoom > OVER && <p className="map-credit">{t("The streets couldn't be loaded.")}</p>}
      {!full && !fixed && <p className={`map-hint${hint ? " on" : ""}`} aria-hidden="true">{t("Use two fingers to move the map")}</p>}
      {children}
    </div>
  );
}
