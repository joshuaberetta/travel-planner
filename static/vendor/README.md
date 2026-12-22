# Vendored frontend libraries

Copied unmodified (apart from stripped source-map comments) from the npm
packages, so pages make no third-party requests.

| File | Package | Licence |
|---|---|---|
| htmx-2.0.11.min.js | htmx.org@2.0.11 `dist/htmx.min.js` | 0BSD |
| alpinejs-3.17.6.min.js | alpinejs@3.17.6 `dist/cdn.min.js` | MIT |
| d3-map-3.min.js | d3-geo, d3-zoom, d3-selection, d3-transition, topojson-client, bundled by `scripts/build-map-assets.mjs` | ISC |
| world-50m.json | world-atlas@2.0.2 (Natural Earth 1:50m), simplified by the same script | ISC / public domain |
| vis-timeline-8.6.1.min.{js,css} | vis-timeline@8.6.1 `standalone/umd`, `styles` | Apache-2.0 / MIT |

To upgrade: `npm pack <pkg>@<version>`, extract, copy the same files, update
the version in the file name and in `templates/base.html` or the page template.
