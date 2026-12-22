/* The small map on a stay's page: one pin, no controls. */
(function () {
  "use strict";
  const el = document.getElementById("mini-map");
  if (!el || !window.WorldMap) return;
  const { lat, lng, zoom, colour, country, place, category } = el.dataset;
  const map = new WorldMap(el, { interactive: false });
  map.load().then(() => {
    map.show({
      pins: [{ lng: +lng, lat: +lat, label: place, ring: colour, className: category ? `cat-${category}` : "" }],
      countries: [country],
    });
    map.centre(+lng, +lat, +zoom);
  }).catch((err) => { console.error(err); el.hidden = true; });
})();
