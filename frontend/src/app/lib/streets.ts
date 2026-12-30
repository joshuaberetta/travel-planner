/* The street map drawn under a map once it is zoomed in. Only loaded then: the
   drawing code is large and most visits never need it. The tiles are free ones
   made from OpenStreetMap (OpenFreeMap) and come through our own server
   (/map-tiles/, see deploy/gate/Caddyfile), so nobody else learns who looks at
   what. The colours are the app's own, for each of its themes. */
import { Map as StreetMap, setWorkerUrl, type StyleSpecification } from "maplibre-gl";
import workerUrl from "maplibre-gl/dist/maplibre-gl-worker.mjs?url";
import { language } from "../../i18n";
import { flat, type LngLat, WIDTH } from "./world";

setWorkerUrl(new URL(workerUrl, location.origin).href);

type Layer = StyleSpecification["layers"][number];
/* eslint-disable @typescript-eslint/no-explicit-any -- style expressions are plain nested lists */
const grow = (...stops: number[]): any => ["interpolate", ["exponential", 1.4], ["zoom"], ...stops];
const kind = (...names: string[]): any => ["match", ["get", "class"], names, true, false];

/** One theme's street map, from the colours the page is drawn in. */
export function streetStyle(css: (name: string) => string, lang: string, origin: string): StyleSpecification {
  const [sea, land, border, muted, ink, raised, green] = ["--sea", "--land", "--border", "--muted", "--ink", "--raised", "--personal"].map(css);
  const mix = (a: string, b: string, share: number) => blend(a, b, share);
  const road = mix(border, land, 0.42), main = mix(border, land, 0.62), casing = mix(border, land, 0.9);
  // In the reader's language where the map has it, else in letters they can read, else as written there.
  const name: any = lang === "ar"
    ? ["coalesce", ["get", "name:ar"], ["get", "name"]]
    : ["coalesce", ["get", `name:${lang}`], ["get", `name_${lang}`], ["get", "name:latin"], ["get", "name"]];
  const words = { "text-color": muted, "text-halo-color": land, "text-halo-width": 1.4 };
  const from = { source: "map" } as const;
  const line = (id: string, filter: any, colour: string, width: any, more: object = {}): Layer => ({
    id, ...from, "source-layer": "transportation", type: "line", filter,
    layout: { "line-cap": "round", "line-join": "round" }, paint: { "line-color": colour, "line-width": width, ...more },
  });
  const label = (id: string, layer: string, filter: any, size: any, more: object = {}, paint: object = {}, minzoom = 0): Layer => ({
    id, ...from, "source-layer": layer, type: "symbol", minzoom, ...(filter ? { filter } : {}),
    layout: { "text-field": name, "text-font": ["Noto Sans Regular"], "text-size": size, "text-max-width": 8, ...more },
    paint: { ...words, ...paint },
  } as Layer);
  const big = kind("motorway", "trunk"), middle = kind("primary", "secondary", "tertiary"), minor = kind("minor", "service", "track");
  return {
    version: 8,
    sources: { map: { type: "vector", tiles: [`${origin}/map-tiles/planet/latest/{z}/{x}/{y}.pbf`], maxzoom: 14 } },
    glyphs: `${origin}/map-tiles/fonts/{fontstack}/{range}.pbf`,
    layers: [
      { id: "land", type: "background", paint: { "background-color": land } },
      { id: "built", ...from, "source-layer": "landuse", type: "fill", filter: kind("residential", "commercial", "industrial", "retail"), paint: { "fill-color": mix(border, land, 0.1) } },
      { id: "wood", ...from, "source-layer": "landcover", type: "fill", filter: kind("wood", "grass"), paint: { "fill-color": mix(green, land, 0.3) } },
      { id: "sand", ...from, "source-layer": "landcover", type: "fill", filter: kind("sand"), paint: { "fill-color": mix(css("--visited"), land, 0.3) } },
      { id: "park", ...from, "source-layer": "park", type: "fill", paint: { "fill-color": mix(green, land, 0.3) } },
      { id: "water", ...from, "source-layer": "water", type: "fill", filter: ["!=", ["get", "brunnel"], "tunnel"], paint: { "fill-color": sea } },
      { id: "shore", ...from, "source-layer": "water", type: "line", filter: ["!=", ["get", "brunnel"], "tunnel"], paint: { "line-color": mix(border, sea, 0.6), "line-width": 0.8 } },
      { id: "river", ...from, "source-layer": "waterway", type: "line", filter: ["!=", ["get", "brunnel"], "tunnel"], paint: { "line-color": mix(border, sea, 0.35), "line-width": grow(8, 0.6, 14, 2, 18, 6) } },
      { id: "runway", ...from, "source-layer": "aeroway", type: "line", minzoom: 11, filter: kind("runway", "taxiway"), paint: { "line-color": road, "line-width": grow(11, 1, 16, 14) } },
      { id: "building", ...from, "source-layer": "building", type: "fill", minzoom: 14, paint: { "fill-color": mix(border, land, 0.22), "fill-outline-color": mix(border, land, 0.5), "fill-opacity": ["interpolate", ["linear"], ["zoom"], 14, 0, 15, 1] } },
      line("path", kind("path", "pedestrian"), road, grow(14, 0.6, 18, 2.4), { "line-dasharray": [2, 1.5] }),
      line("rail", kind("rail", "transit"), mix(muted, land, 0.6), grow(10, 0.5, 18, 2), { "line-dasharray": [4, 2] }),
      line("minor-edge", minor, casing, grow(13, 0.8, 16, 7.5, 19, 26)),
      line("middle-edge", middle, casing, grow(8, 0.8, 14, 6.5, 19, 32)),
      line("big-edge", big, casing, grow(6, 0.8, 14, 8, 19, 36)),
      line("minor", minor, raised, grow(13, 0.3, 16, 6, 19, 24)),
      line("middle", middle, mix(raised, main, 0.72), grow(8, 0.4, 14, 5, 19, 30)),
      line("big", big, mix(css("--visited"), raised, 0.6), grow(6, 0.4, 14, 6.5, 19, 34)),
      { id: "region", ...from, "source-layer": "boundary", type: "line", filter: ["all", ["==", ["get", "admin_level"], 4], ["!=", ["get", "maritime"], 1]], paint: { "line-color": mix(border, land, 0.7), "line-width": 0.7, "line-dasharray": [2, 3] } },
      { id: "border", ...from, "source-layer": "boundary", type: "line", filter: ["all", ["==", ["get", "admin_level"], 2], ["!=", ["get", "maritime"], 1]], paint: { "line-color": mix(muted, land, 0.8), "line-width": 1.1, "line-dasharray": [3, 3] } },
      label("street-name", "transportation_name", kind("primary", "secondary", "tertiary", "trunk", "minor", "service", "pedestrian", "path"), grow(13, 10.5, 18, 14), { "symbol-placement": "line", "text-max-angle": 30, "text-field": ["coalesce", ["get", "name"], ""] }, {}, 13),
      label("water-name", "water_name", null, 11.5, { "text-font": ["Noto Sans Italic"] }, { "text-halo-color": sea }),
      label("station", "poi", kind("railway"), 11, { "text-optional": true }, {}, 14),
      label("quarter", "place", kind("suburb", "quarter", "neighbourhood"), grow(11, 10.5, 16, 14), { "text-letter-spacing": 0.05 }, {}, 11),
      label("village", "place", kind("village", "hamlet"), grow(9, 10, 15, 15), {}, {}, 9),
      label("town", "place", kind("town"), grow(7, 11, 14, 17), {}, { "text-color": ink }, 7),
      label("city", "place", kind("city"), grow(4, 11.5, 12, 20), { "text-font": ["Noto Sans Bold"] }, { "text-color": ink }),
      { ...label("country", "place", kind("country"), 13, { "text-font": ["Noto Sans Bold"], "text-letter-spacing": 0.08 }), maxzoom: 7 } as Layer,
    ],
  };
}
/* eslint-enable @typescript-eslint/no-explicit-any */

/** `share` of `a` over `b`, both written #rrggbb. */
export function blend(a: string, b: string, share: number): string {
  const parts = (hex: string) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
  const [x, y] = [parts(a), parts(b)];
  return `#${x.map((v, i) => Math.round(v * share + y[i] * (1 - share)).toString(16).padStart(2, "0")).join("")}`;
}

/** The address of the tile a place is on. */
export function tileAt(at: LngLat, zoom: number): string {
  const z = Math.max(0, Math.min(14, Math.floor(zoom)));
  const [x, y] = flat(at).map((v) => Math.min(2 ** z - 1, Math.max(0, Math.floor((v / WIDTH) * 2 ** z))));
  return `/map-tiles/planet/latest/${z}/${x}/${y}.pbf`;
}

export interface Streets { move: (at: LngLat, zoom: number) => void; remove: () => void }

/** Draw streets in `el`. `onReady` is called once there is something to see, `onFail` when nothing could be fetched. */
export function drawStreets(el: HTMLElement, at: LngLat, zoom: number, onReady: () => void, onFail: () => void): Streets {
  const root = document.documentElement;
  const style = () => {
    const now = getComputedStyle(root);
    return streetStyle((name) => now.getPropertyValue(name).trim(), language().slice(0, 2), location.origin);
  };
  const map = new StreetMap({
    container: el, style: style(), center: at, zoom, interactive: false, attributionControl: false,
    renderWorldCopies: false, maxZoom: 20, fadeDuration: 150,
  });
  // A missing tile is drawn as an empty one, so ask for the middle one ourselves: without it, keep the outlines.
  let there = false, drawn = false, ready = false;
  const show = () => { if (there && drawn && !ready) { ready = true; onReady(); } };
  fetch(tileAt(at, zoom)).then((r) => { if (r.ok) { there = true; show(); } else onFail(); }, onFail);
  map.on("data", (ev) => {
    if (ev.dataType === "source" && (ev as { tile?: { state?: string } }).tile?.state === "loaded") { drawn = true; show(); }
  });
  map.on("error", () => { /* one tile less; the rest still shows */ });
  const themes = new MutationObserver(() => map.setStyle(style()));
  themes.observe(root, { attributes: true, attributeFilter: ["data-theme"] });
  return {
    move: (centre, z) => { map.jumpTo({ center: centre, zoom: z }); },
    remove: () => { themes.disconnect(); map.remove(); },
  };
}
