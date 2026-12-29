/* A drawn world map: country outlines, pins and arcs between them. The frame
   is the colour of the sea and the world always fills it, so there is no
   "unfolded map on a white page". Colours come from CSS variables, so it
   follows the light and dark themes. */
import { select } from "d3-selection";
import "d3-transition";
import { type D3ZoomEvent, type ZoomBehavior, zoom as d3zoom, zoomIdentity, type ZoomTransform } from "d3-zoom";
import { type ReactNode, type Ref, memo, useEffect, useImperativeHandle, useLayoutEffect, useMemo, useRef, useState } from "react";
import { HEIGHT, type LngLat, WIDTH, type World, arcPath, loadWorld, project } from "../lib/world";
import { report } from "../lib/errors";
import { LogoMark } from "./LogoMark";
import { t } from "../../i18n";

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
  /** Where to look at first: all the pins, or one spot. */
  start?: { lng: number; lat: number; zoom: number };
  inset?: Inset;
  movers?: Mover[];
  /** The pins the first look should show, when not all of them. */
  look?: string[];
  /** How far in the first look may go to fit pins that are close together. Places in one city need more than trips do. */
  closest?: number;
  /** Wait before the first look, e.g. until the page knows its inset. */
  hold?: boolean;
  label: string;
  className?: string;
  children?: ReactNode;
  ref?: Ref<MapHandle>;
}

const still = () => matchMedia("(prefers-reduced-motion: reduce)").matches;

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

export function WorldMap({ pins, arcs = [], countries = [], selected = null, onSelect, start, movers, look: first, closest = 7, inset, hold, label, className = "", children, ref }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const layer = useRef<SVGGElement>(null);
  const zoomer = useRef<ZoomBehavior<SVGSVGElement, unknown>>(null);
  const [world, setWorld] = useState<World | null>(null);
  const [failed, setFailed] = useState(false);
  const [size, setSize] = useState<[number, number]>([0, 0]);
  const [zoomed, setT] = useState<ZoomTransform>(zoomIdentity);
  const looked = useRef(false);
  const interactive = !!onSelect;
  const live = useRef({ pins, inset, size, closest, t: zoomed });
  live.current = { pins, inset, size, closest, t: zoomed };

  useEffect(() => {
    let on = true;
    loadWorld().then((w) => { if (on) setWorld(w); }, (err) => { report(err); if (on) setFailed(true); });
    return () => { on = false; };
  }, []);

  const placed = useMemo(() => pins.map((p) => {
    const [x, y] = project([p.lng, p.lat]);
    return { ...p, x, y };
  }), [pins]);

  const look = (x: number, y: number, k: number, animate = false) => {
    const { inset: pad = {}, size: [w, h] } = live.current;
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

  const handle = useRef<MapHandle>(null!);
  handle.current = {
    fit(animate = false, keys) {
      const { inset: pad = {}, size: [w, h] } = live.current;
      // Side pins (where friends are based) are drawn but don't decide the view, unless they are all there is.
      const main = placed.some((p) => !p.aside) ? placed.filter((p) => !p.aside) : placed;
      const shown = keys ? placed.filter((p) => keys.includes(p.key)) : main;
      if (!shown.length || !w) return;
      const xs = shown.map((p) => p.x), ys = shown.map((p) => p.y);
      const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
      const edge = w < 480 ? 40 : 90;
      const lift = (x1 - x0) * 0.12;  // arcs rise above the pins
      const freeW = w - (pad.left ?? 0) - (pad.right ?? 0) - edge * 2;
      const freeH = h - (pad.top ?? 0) - (pad.bottom ?? 0) - edge * 2;
      const k = Math.min(freeW / (x1 - x0 || 1), freeH / (y1 - y0 + lift || 1), live.current.closest);
      look((x0 + x1) / 2, (y0 - lift + y1) / 2, k, animate);
    },
    flyTo(lng, lat, minZoom = 3) {
      const [x, y] = project([lng, lat]);
      look(x, y, Math.max(live.current.t.k, minZoom), true);
    },
    zoomBy(factor) {
      const z = zoomer.current;
      if (!z || !svg.current) return;
      const sel = select(svg.current);
      if (still()) sel.call(z.scaleBy, factor); else sel.transition().duration(250).call(z.scaleBy, factor);
    },
  };
  useImperativeHandle(ref, () => ({
    fit: (...a) => handle.current.fit(...a),
    flyTo: (...a) => handle.current.flyTo(...a),
    zoomBy: (...a) => handle.current.zoomBy(...a),
  }), []);

  // The world may slide out from under what is laid over the map, and no further.
  const bound = (min: number) => {
    const pad = live.current.inset ?? {};
    zoomer.current?.translateExtent([
      [-(pad.left ?? 0) / min, -(pad.top ?? 0) / min],
      [WIDTH + (pad.right ?? 0) / min, HEIGHT + (pad.bottom ?? 0) / min],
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
      layer.current?.setAttribute("transform", ev.transform.toString());
      setT(ev.transform);
    });
    zoomer.current = z;
    if (interactive) select(svg.current!).call(z).on("dblclick.zoom", null);
    const measure = () => {
      const { clientWidth: w, clientHeight: h } = el;
      if (!w || !h) return;
      const [ow, oh] = live.current.size;
      if (w === ow && h === oh) return;
      const old = live.current.t;
      const centre = ow ? old.invert([ow / 2, oh / 2]) : null;
      const min = Math.max(w / WIDTH, (h / HEIGHT) * 0.86);
      z.extent([[0, 0], [w, h]]).scaleExtent([min, 48]);
      bound(min);
      live.current.size = [w, h];
      setSize([w, h]);
      if (centre) {
        const k = Math.max(old.k, min);
        select(svg.current!).call(z.transform, zoomIdentity.translate(w / 2 - centre[0] * k, h / 2 - centre[1] * k).scale(k));
      } else {
        select(svg.current!).call(z.transform, zoomIdentity.translate(w / 2 - (WIDTH / 2) * min, h / 2 - (HEIGHT / 2) * min).scale(min));
      }
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => { observer.disconnect(); select(drawing).on(".zoom", null); };
  }, [interactive]);

  // The first look, once there is a size and something to look at.
  useEffect(() => {
    if (looked.current || !size[0] || hold) return;
    if (start) {
      const [x, y] = project([start.lng, start.lat]);
      look(x, y, start.zoom);
      looked.current = true;
    } else if (placed.length) {
      handle.current.fit(false, first);
      looked.current = true;
    }
  }, [size, placed, start, hold]);  // eslint-disable-line react-hooks/exhaustive-deps -- look() reads the latest values itself

  const [w, h] = size;
  const small = w < 480;
  // Screen positions, and which names fit without running into a pin or another name.
  const drawn = useMemo(() => {
    const at = placed.map((p) => {
      const r = p.aside ? 5 : ((p.count ?? 1) > 1 ? 10 : 7) - (small ? 1 : 0) + (p.key === selected ? 2 : 0);
      const [sx, sy] = zoomed.apply([p.x, p.y]);
      return { ...p, r, sx, sy, wide: p.label.length * 7 + 4, side: "" as "" | "start" | "end" };
    });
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
    // Side pins are drawn first, so a main pin and its number stay on top and take the tap.
    return [...at.filter((p) => p.aside), ...main];
  }, [placed, zoomed, selected, small, w, h]);

  const pick = (key: string | null) => onSelect?.(key);
  const picked = selected !== null;
  return (
    <div ref={frame} className={`map ${interactive ? "" : "still "}${className}`}>
      <svg ref={svg} viewBox={`0 0 ${w || 1} ${h || 1}`} role="group" aria-label={label}
        onClick={(ev) => { if (interactive && !(ev.target as Element).closest(".pin")) pick(null); }}>
        <g ref={layer} className="world">
          {world && <Outlines world={world} countries={countries} />}
          {world && <Arcs arcs={arcs} picked={picked && arcs.some((a) => a.active)} />}
        </g>
        <g className={`pins${picked ? " picked" : ""}`}>
          {drawn.map((p) => (
            <g key={p.key} className={`pin ${p.className ?? ""}${p.key === selected ? " on" : ""}`}
              transform={`translate(${p.sx.toFixed(1)},${p.sy.toFixed(1)})`}
              {...(interactive ? {
                role: "button", tabIndex: 0, "aria-label": p.title, "aria-pressed": p.key === selected,
                onClick: () => pick(p.key),
                onKeyDown: (ev: React.KeyboardEvent) => {
                  if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); pick(p.key); }
                  if (ev.key === "Escape") pick(null);
                },
              } : {})}>
              {p.halo && <circle className="halo" r={p.r + 5} />}
              <circle className="back" r={p.r} />
              <circle className="fill" r={p.r} style={p.ring ? { stroke: p.ring } : undefined} />
              {(p.count ?? 1) > 1 && <text className="count" dy="0.35em">{p.count}</text>}
              {p.side && <text className="name" dy="0.35em" textAnchor={p.side} x={p.side === "start" ? p.r + 5 : -p.r - 5}>{p.label}</text>}
              {interactive && <circle className="hit" r={p.aside ? 12 : 20} />}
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
      {children}
    </div>
  );
}
