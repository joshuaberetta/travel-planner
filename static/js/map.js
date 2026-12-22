/* Map page: a pin per place (fill = category, ring = person), and an arc per
   person joining their stays in date order. */
(function () {
  "use strict";
  const el = document.getElementById("map");
  const map = new WorldMap(el);

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
  const only = (list) => (new Set(list).size === 1 ? list[0] : null);

  function build(data) {
    const people = Object.fromEntries(data.people.map((p) => [p.id, p]));
    const stays = data.stays.filter((s) => s.place).sort((a, b) => a.start.localeCompare(b.start));

    const places = new Map();
    for (const s of stays) {
      const key = `${s.place.lat},${s.place.lng}`;
      places.set(key, [...(places.get(key) || []), s]);
    }
    const pins = [...places.values()].map((here) => {
      const { place } = here[0];
      const category = only(here.map((s) => s.category));
      const status = ["confirmed", "tentative", "idea"].find((x) => here.some((s) => s.status === x));
      const who = only(here.map((s) => s.person));
      const rows = here.map((s) => `<div class="popup-row"><span class="dot" style="background:${esc(people[s.person].colour)}"></span>
        <a href="${esc(s.url)}">${esc(s.title)}</a><br>
        <span class="muted">${esc(people[s.person].name)} · ${esc(s.dates_label)} · ${esc(s.category)}${s.status !== "confirmed" ? " · " + esc(s.status) : ""}</span></div>`);
      return {
        lng: place.lng, lat: place.lat, label: place.name, count: here.length,
        title: `${place.name}: ${here.length} stay${here.length === 1 ? "" : "s"}`,
        className: `status-${status} ${category ? `cat-${category}` : "cat-mixed"}`,
        ring: who === null ? null : people[who].colour,
        halo: here.some((s) => s.overlap),
        popup: `<strong>${esc(place.name)}</strong>${rows.join("")}`,
      };
    });

    const last = {}, arcs = [];
    for (const s of stays) {
      const from = last[s.person];
      last[s.person] = s;
      if (!from || (from.place.lat === s.place.lat && from.place.lng === s.place.lng)) continue;
      arcs.push({
        from: [from.place.lng, from.place.lat], to: [s.place.lng, s.place.lat],
        colour: people[s.person].colour, tentative: s.status !== "confirmed",
      });
    }
    return { pins, arcs, countries: stays.map((s) => s.place.country) };
  }

  async function load(isFirst) {
    try {
      const [data] = await Promise.all([TravelFilters.fetchData(el.dataset.url), isFirst && map.load()]);
      const shown = build(data);
      map.show(shown);
      document.getElementById("map-empty").hidden = shown.pins.length > 0;
      if (isFirst) map.fit();
    } catch (err) {
      console.error(err);
      document.getElementById("map-error").hidden = false;
    }
  }

  load(true).then(() => TravelFilters.onChange(() => load(false)));
})();
