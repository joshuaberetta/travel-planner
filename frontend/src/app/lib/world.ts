/* The world's outlines in the Equal Earth projection, drawn once in map units
   (1000 wide) and then moved and scaled. Loaded on first use and kept. */
import { geoEqualEarth, geoGraticule10, geoInterpolate, geoPath } from "d3-geo";
import { feature, merge, mesh } from "topojson-client";
import worldUrl from "../../assets/world-50m.json?url";
import partsUrl from "../../assets/uk-nations.json?url";

export const WIDTH = 1000;
export const projection = geoEqualEarth().fitWidth(WIDTH, { type: "Sphere" });
const path = geoPath(projection).digits(2);
export const HEIGHT = path.bounds({ type: "Sphere" })[1][1];

export type LngLat = [number, number];
export const project = (at: LngLat) => projection(at) as [number, number];

/** The middle of a country's largest shape and how big it is, in map units. */
export interface Spot { x: number; y: number; area: number }
/** `whole` says which country a part belongs to: England (XE) is in GB. Travel
    history counts and draws the parts; everything else draws the whole. */
export interface World { land: string; borders: string; grid: string; sphere: string; countries: Map<string, string>; spots: Map<string, Spot>; whole: Map<string, string> }

let loading: Promise<World> | null = null;

export function loadWorld(): Promise<World> {
  loading ??= (async () => {
    const [r, p] = await Promise.all([fetch(worldUrl), fetch(partsUrl)]);
    if (!r.ok || !p.ok) throw new Error(`World outlines: HTTP ${r.ok ? p.status : r.status}`);
    /* eslint-disable @typescript-eslint/no-explicit-any -- TopoJSON's types are looser than its data */
    const topo: any = await r.json();
    const parts: any = await p.json();
    const all = topo.objects.countries;
    const countries = new Map<string, string>();
    const spots = new Map<string, Spot>();
    for (const c of (feature(topo, all) as any).features) {
      if (!c.id) continue;
      const id = String(c.id);
      // A code can have more than one shape (Australia and its far islands): keep them all.
      countries.set(id, (countries.get(id) ?? "") + (path(c) ?? ""));
      const [x, y] = path.centroid(c), area = path.area(c);
      if ((spots.get(id)?.area ?? -1) < area) spots.set(id, { x, y, area });
    }
    // The United Kingdom's four countries, after the rest so they draw on top of it.
    const whole = new Map<string, string>();
    for (const c of parts.features) {
      countries.set(c.id, path(c) ?? "");
      const [x, y] = path.centroid(c);
      spots.set(c.id, { x, y, area: path.area(c) });
      whole.set(c.id, "GB");
    }
    const inner = path({ type: "MultiLineString", coordinates: parts.borders }) ?? "";
    return {
      whole,
      land: path(merge(topo, all.geometries)) ?? "",
      borders: (path(mesh(topo, all, (a: unknown, b: unknown) => a !== b)) ?? "") + inner,
      grid: path(geoGraticule10()) ?? "",
      sphere: path({ type: "Sphere" }) ?? "",
      countries,
      spots,
    };
    /* eslint-enable @typescript-eslint/no-explicit-any */
  })();
  loading.catch(() => { loading = null; });  // let a later visit try again
  return loading;
}

/* A flight path: a curve that lifts to the north. The `nth` trip between the
   same two places lifts further, so both show. Where the short way round
   crosses the edge of the map, the great circle is drawn instead, which
   leaves on one side and comes back on the other. */
export function arcPath(a: LngLat, b: LngLat, nth = 0): string {
  if (Math.abs(a[0] - b[0]) > 180) return path({ type: "LineString", coordinates: [a, b] }) ?? "";
  const [x1, y1] = project(a), [x2, y2] = project(b);
  const lift = 0.2 + 0.12 * nth;
  let nx = y2 - y1, ny = x1 - x2;
  if (ny > 0) { nx = -nx; ny = -ny; }
  const f = (n: number) => n.toFixed(2);
  return `M${f(x1)},${f(y1)}Q${f((x1 + x2) / 2 + nx * lift * 2)},${f((y1 + y2) / 2 + ny * lift * 2)} ${f(x2)},${f(y2)}`;
}

/** Where something is, `t` (0 to 1) of the way along the arc `arcPath` draws
    between two places: for moving a marker along it. In map units. */
export function arcPoint(a: LngLat, b: LngLat, t: number, nth = 0): [number, number] {
  if (Math.abs(a[0] - b[0]) > 180) return project(geoInterpolate(a, b)(t) as LngLat);
  const [x1, y1] = project(a), [x2, y2] = project(b);
  const lift = 0.2 + 0.12 * nth;
  let nx = y2 - y1, ny = x1 - x2;
  if (ny > 0) { nx = -nx; ny = -ny; }
  const cx = (x1 + x2) / 2 + nx * lift * 2, cy = (y1 + y2) / 2 + ny * lift * 2;
  const u = 1 - t;
  return [u * u * x1 + 2 * u * t * cx + t * t * x2, u * u * y1 + 2 * u * t * cy + t * t * y2];
}
