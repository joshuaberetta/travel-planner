/* The world with countries filled in: where someone has been, or two people
   side by side. The same outlines as the plans map, without pins or routes.
   Drag and pinch to move; tap a country to pick it. */
import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { select } from "d3-selection";
import { zoom as d3zoom, zoomIdentity, type D3ZoomEvent } from "d3-zoom";
import { HEIGHT, WIDTH, loadWorld, project, type World } from "@/lib/world";
import { report } from "@/lib/errors";
import "../../styles/history.css";
import { LogoMark } from "./LogoMark";
import { t } from "../../i18n";

interface Props {
  /** What each country is: a class name such as "visited", "lived", "both". Others are plain land. */
  states: Record<string, string>;
  names: Record<string, string>;
  /** Places with no outline of their own, as [lng, lat]: drawn as a dot when they have a state. */
  offMap?: Record<string, [number, number]>;
  /** Words for a state, said beside the country's name. */
  words?: Record<string, string>;
  onPick?: (code: string) => void;
  label: string;
  children?: ReactNode;
}

// Countries smaller than this (in map units) get a dot so they can be seen and tapped.
const SMALL = 14;

export function BeenMap({ states, names, offMap = {}, words = {}, onPick, label, children }: Props) {
  const frame = useRef<HTMLDivElement>(null);
  const svg = useRef<SVGSVGElement>(null);
  const layer = useRef<SVGGElement>(null);
  const [world, setWorld] = useState<World | null>(null);
  const [failed, setFailed] = useState(false);
  const [k, setK] = useState(1);
  const [over, setOver] = useState<string | null>(null);
  const zoomer = useRef<ReturnType<typeof d3zoom<SVGSVGElement, unknown>>>(null);

  useEffect(() => {
    let on = true;
    loadWorld().then((w) => { if (on) setWorld(w); }, (err) => { report(err); if (on) setFailed(true); });
    return () => { on = false; };
  }, []);

  // Start with the whole world across the frame; on a narrow screen the frame is
  // taller than the world, so fill its height and start over where they've been.
  const centre = useRef<number | null>(null);
  if (world && centre.current === null) {
    const xs = Object.keys(states).map((c) => world.spots.get(c)?.x).filter((x): x is number => x !== undefined);
    centre.current = xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : WIDTH / 2;
  }
  useLayoutEffect(() => {
    const el = frame.current!;
    const z = d3zoom<SVGSVGElement, unknown>().on("zoom", (ev: D3ZoomEvent<SVGSVGElement, unknown>) => {
      layer.current?.setAttribute("transform", ev.transform.toString());
      setK(ev.transform.k);
    });
    zoomer.current = z;
    select(svg.current!).call(z).on("dblclick.zoom", null);
    let first = true;
    const measure = () => {
      const { clientWidth: w, clientHeight: h } = el;
      if (!w || !h) return;
      const min = Math.max(w / WIDTH, h / HEIGHT);
      z.extent([[0, 0], [w, h]]).scaleExtent([min, min * 24]).translateExtent([[0, 0], [WIDTH, HEIGHT]]);
      if (first) {
        const cx = centre.current ?? WIDTH / 2;
        select(svg.current!).call(z.transform, zoomIdentity.translate(w / 2 - cx * min, h / 2 - (HEIGHT / 2) * min).scale(min));
        first = false;
      } else {
        select(svg.current!).call(z.scaleBy, 1);  // back inside the new limits
      }
    };
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, [world]);

  const zoomBy = (f: number) => {
    if (!zoomer.current || !svg.current) return;
    const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
    const sel = select(svg.current);
    if (still) sel.call(zoomer.current.scaleBy, f); else sel.transition().duration(220).call(zoomer.current.scaleBy, f);
  };

  const wholes = useMemo(() => new Set(world?.whole.values() ?? []), [world]);

  const dots = useMemo(() => {
    if (!world) return [];
    const out: { code: string; x: number; y: number }[] = [];
    for (const code of Object.keys(states)) {
      const spot = world.spots.get(code);
      if (spot && spot.area < SMALL) out.push({ code, x: spot.x, y: spot.y });
      else if (!spot && offMap[code]) { const [x, y] = project(offMap[code]); out.push({ code, x, y }); }
    }
    return out;
  }, [world, states, offMap]);

  const codeAt = (target: EventTarget | null) => (target as Element | null)?.closest?.("[data-code]")?.getAttribute("data-code") ?? null;
  const said = over ? `${names[over] ?? over}${states[over] && words[states[over]] ? ` · ${words[states[over]]}` : ""}` : "";

  return (
    <div className={`been-map${onPick ? " picks" : ""}`} ref={frame}>
      <svg ref={svg} role="img" aria-label={label}
        onPointerMove={(e) => { if (e.pointerType === "mouse") setOver(codeAt(e.target)); }}
        onPointerLeave={() => setOver(null)}
        onClick={(e) => {
          const code = codeAt(e.target);
          setOver(code);
          if (code && onPick) onPick(code);
        }}>
        <g ref={layer}>
          {world && (
            <>
              <path className="grid" d={world.grid} />
              <path className="shore" d={world.land} />
              <g className="lands">
                {[...world.countries].filter(([code]) => !wholes.has(code)).map(([code, d]) => {
                  // A part takes its whole's colour until it has its own: an old "United Kingdom" tick.
                  const state = states[code] ?? states[world.whole.get(code) ?? ""] ?? "";
                  return (
                    <path key={code} d={d} data-code={names[code] ? code : undefined}
                      className={`${state}${over === code ? " over" : ""}`} />
                  );
                })}
              </g>
              <path className="borders" d={world.borders} />
              <path className="coast" d={world.land} />
              <g className="dots">
                {dots.map((p) => (
                  <circle key={p.code} cx={p.x} cy={p.y} r={4.5 / k} data-code={p.code}
                    className={`${states[p.code]}${over === p.code ? " over" : ""}`} style={{ strokeWidth: 1.2 / k }} />
                ))}
              </g>
            </>
          )}
        </g>
      </svg>
      {!world && !failed && <div className="map-wait"><LogoMark working late size={40} /></div>}
      {failed && <p className="been-map-note">{t("The map didn't load. The lists below still work.")}</p>}
      <p className="been-map-said" aria-live="polite">{said}</p>
      <div className="been-map-zoom">
        <button type="button" onClick={() => zoomBy(1.6)} aria-label={t("Zoom in")}>+</button>
        <button type="button" onClick={() => zoomBy(1 / 1.6)} aria-label={t("Zoom out")}>−</button>
      </div>
      {children}
    </div>
  );
}
