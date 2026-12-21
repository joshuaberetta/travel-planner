/* Map page: a pin per stay (fill = category, ring = person), and a line per
   person joining their stays in date order. */
(function () {
  "use strict";
  const el = document.getElementById("map");
  const dataUrl = el.dataset.url;
  const empty = { type: "FeatureCollection", features: [] };

  const map = new maplibregl.Map({
    container: el,
    style: el.dataset.style,
    center: [20, 25],
    zoom: 1.6,
    attributionControl: { compact: true },
  });
  map.addControl(new maplibregl.NavigationControl({ showCompass: false }), "top-right");

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));

  function toGeoJSON(data) {
    const colours = Object.fromEntries(data.people.map((p) => [p.id, p.colour]));
    const names = Object.fromEntries(data.people.map((p) => [p.id, p.name]));
    const points = data.stays.filter((s) => s.place).map((s) => ({
      type: "Feature",
      geometry: { type: "Point", coordinates: [s.place.lng, s.place.lat] },
      properties: {
        title: s.title, place: s.place.name, country: s.place.country,
        start: s.start, end: s.end, dates: s.dates_label, category: s.category, status: s.status,
        url: s.url, colour: colours[s.person], person: names[s.person], overlap: !!s.overlap,
      },
    }));
    const byPerson = {};
    for (const s of data.stays) if (s.place) (byPerson[s.person] ||= []).push(s);
    const lines = [];
    for (const [pid, stays] of Object.entries(byPerson)) {
      stays.sort((a, b) => a.start.localeCompare(b.start));
      for (let i = 1; i < stays.length; i++) {
        const a = stays[i - 1], b = stays[i];
        if (a.place.lat === b.place.lat && a.place.lng === b.place.lng) continue;
        lines.push({
          type: "Feature",
          geometry: { type: "LineString", coordinates: [[a.place.lng, a.place.lat], [b.place.lng, b.place.lat]] },
          properties: { colour: colours[pid], tentative: b.status !== "confirmed" },
        });
      }
    }
    return {
      points: { type: "FeatureCollection", features: points },
      lines: { type: "FeatureCollection", features: lines },
    };
  }

  function fit(points) {
    if (!points.features.length) return;
    const b = new maplibregl.LngLatBounds();
    points.features.forEach((f) => b.extend(f.geometry.coordinates));
    map.fitBounds(b, { padding: 60, maxZoom: 6, duration: 0 });
  }

  map.on("load", async () => {
    const cats = JSON.parse(document.getElementById("category-colours").textContent);
    map.addSource("lines", { type: "geojson", data: empty });
    map.addSource("stays", { type: "geojson", data: empty });
    map.addLayer({
      id: "lines-confirmed", type: "line", source: "lines",
      filter: ["!", ["get", "tentative"]],
      paint: { "line-color": ["get", "colour"], "line-width": 2, "line-opacity": 0.7 },
    });
    map.addLayer({
      id: "lines-tentative", type: "line", source: "lines",
      filter: ["get", "tentative"],
      paint: { "line-color": ["get", "colour"], "line-width": 2, "line-opacity": 0.5, "line-dasharray": [2, 2] },
    });
    map.addLayer({
      id: "overlap-halo", type: "circle", source: "stays",
      filter: ["==", ["get", "overlap"], true],
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, 10, 8, 16],
        "circle-color": "#f59e0b",
        "circle-opacity": 0.35,
        "circle-stroke-color": "#f59e0b",
        "circle-stroke-width": 1.5,
      },
    });
    map.addLayer({
      id: "stays", type: "circle", source: "stays",
      paint: {
        "circle-radius": ["interpolate", ["linear"], ["zoom"], 1, 5, 8, 9],
        "circle-color": ["match", ["get", "category"],
          "work", cats.work, "personal", cats.personal, "joint", cats.joint, "#888"],
        "circle-stroke-color": ["get", "colour"],
        "circle-stroke-width": 2.5,
        "circle-opacity": ["match", ["get", "status"], "confirmed", 0.95, "tentative", 0.6, 0.3],
        "circle-stroke-opacity": ["match", ["get", "status"], "idea", 0.5, 1],
      },
    });

    async function load(isFirst) {
      try {
        const geo = toGeoJSON(await TravelFilters.fetchData(dataUrl));
        map.getSource("stays").setData(geo.points);
        map.getSource("lines").setData(geo.lines);
        document.getElementById("map-empty").hidden = geo.points.features.length > 0;
        if (isFirst) fit(geo.points);
      } catch (err) {
        console.error(err);
        document.getElementById("map-error").hidden = false;
      }
    }

    map.on("click", "stays", (ev) => {
      const rows = ev.features
        .sort((a, b) => a.properties.start.localeCompare(b.properties.start))
        .map((f) => {
          const p = f.properties;
          return `<div class="popup-row"><span class="dot" style="background:${esc(p.colour)}"></span>
            <a href="${esc(p.url)}">${esc(p.title)}</a><br>
            <span class="muted">${esc(p.person)} · ${esc(p.dates)} · ${esc(p.category)}${p.status !== "confirmed" ? " · " + esc(p.status) : ""}</span></div>`;
        }).join("");
      const head = esc(ev.features[0].properties.place);
      new maplibregl.Popup({ maxWidth: "320px" })
        .setLngLat(ev.features[0].geometry.coordinates)
        .setHTML(`<strong>${head}</strong>${rows}`)
        .addTo(map);
    });
    map.on("mouseenter", "stays", () => { map.getCanvas().style.cursor = "pointer"; });
    map.on("mouseleave", "stays", () => { map.getCanvas().style.cursor = ""; });

    TravelFilters.onChange(() => load(false));
    load(true);
  });
})();
