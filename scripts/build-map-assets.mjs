// Rebuild the map's two files in static/vendor: a small d3 bundle and the world's outlines.
//
//   mkdir /tmp/map && cd /tmp/map && npm init -y
//   npm i d3-geo@3.1.2 d3-zoom@3.0.1 d3-selection@3.0.1 topojson-client@3.1.0 topojson-simplify@3.0.3 \
//     world-atlas@2.0.2 i18n-iso-countries esbuild
//   cp <repo>/scripts/build-map-assets.mjs . && node build-map-assets.mjs <repo>/static/vendor
//
// Outlines are Natural Earth 1:50m (public domain), simplified. Natural Earth draws who controls a
// place; here Crimea is put with Ukraine, Somaliland with Somalia and northern Cyprus with Cyprus,
// as UN maps have them.
import { readFileSync, writeFileSync } from "node:fs";
import { build } from "esbuild";
import { geoContains } from "d3-geo";
import { mergeArcs, feature, quantize } from "topojson-client";
import { presimplify, simplify, quantile } from "topojson-simplify";
import iso from "i18n-iso-countries";

const out = process.argv[2];
await build({
  stdin: {
    contents: `export { geoPath, geoEqualEarth, geoCentroid, geoDistance } from "d3-geo";
      export { zoom, zoomIdentity } from "d3-zoom";
      export { select } from "d3-selection";
      import "d3-transition";
      export { feature, mesh, merge } from "topojson-client";`,
    resolveDir: process.cwd(),
  },
  bundle: true, minify: true, format: "iife", globalName: "geo", target: "es2020",
  legalComments: "none", outfile: `${out}/d3-map-3.min.js`,
  banner: { js: "/* d3-geo 3.1.2, d3-zoom 3.0.1, d3-selection 3.0.1, d3-transition 3, topojson-client 3.1.0; ISC, Mike Bostock */" },
});

let world = JSON.parse(readFileSync("node_modules/world-atlas/countries-50m.json"));
const list = world.objects.countries.geometries;
const find = (name) => list.find((g) => g.properties.name === name);
const polygons = (g) => (g.type === "Polygon" ? [g.arcs] : g.arcs);

const russia = find("Russia");
const [crimea, rest] = [[], []];
for (const arcs of polygons(russia)) {
  const shape = feature(world, { type: "Polygon", arcs });
  (geoContains(shape, [34.1, 45.2]) ? crimea : rest).push(arcs);
}
if (crimea.length !== 1) throw new Error("Crimea is not a polygon of its own in this data");
Object.assign(russia, { type: "MultiPolygon", arcs: rest });
const join = (name, parts) => {
  const merged = mergeArcs(world, [find(name), ...parts]);
  Object.assign(find(name), { type: merged.type, arcs: merged.arcs });
};
join("Ukraine", [{ type: "MultiPolygon", arcs: crimea }]);
join("Somalia", [find("Somaliland")]);
join("Cyprus", [find("N. Cyprus")]);

const countries = list
  .filter((g) => !["Somaliland", "N. Cyprus"].includes(g.properties.name))
  .map((g) => ({
    type: g.type, arcs: g.arcs,
    id: g.properties.name === "Kosovo" ? "XK" : (g.id && iso.numericToAlpha2(g.id)) || undefined,
    properties: { name: g.properties.name },
  }));
world = { type: "Topology", bbox: world.bbox, transform: world.transform, arcs: world.arcs,
  objects: { countries: { type: "GeometryCollection", geometries: countries } } };
let topo = presimplify(world);
topo = quantize(simplify(topo, quantile(topo, 0.45)), 2e4);
writeFileSync(`${out}/world-50m.json`, JSON.stringify(topo));
console.log(countries.length, "countries,", countries.filter((c) => !c.id).map((c) => c.properties.name).join(", "), "without a code");
