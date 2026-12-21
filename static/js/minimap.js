(function () {
  "use strict";
  const el = document.getElementById("mini-map");
  if (!el || !window.maplibregl) return;
  const center = [parseFloat(el.dataset.lng), parseFloat(el.dataset.lat)];
  const map = new maplibregl.Map({ container: el, style: el.dataset.style, center, zoom: parseFloat(el.dataset.zoom || "5"), attributionControl: { compact: true } });
  new maplibregl.Marker({ color: el.dataset.colour }).setLngLat(center).addTo(map);
})();
