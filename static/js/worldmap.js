/* A drawn world map in the Equal Earth projection: country outlines, pins, and
   arcs between them. Colours come from the page's CSS variables, so it follows
   the light and dark themes. Used by map.js and minimap.js. */
(function () {
  "use strict";
  const WIDTH = 1000; // the world's width in map units; everything is drawn once and then zoomed
  const PHONE = 480;
  const projection = geo.geoEqualEarth().fitWidth(WIDTH, { type: "Sphere" });
  const path = geo.geoPath(projection).digits(2);
  const HEIGHT = path.bounds({ type: "Sphere" })[1][1];
  const still = matchMedia("(prefers-reduced-motion: reduce)");

  const node = (tag, attrs, parent) => {
    const n = document.createElementNS("http://www.w3.org/2000/svg", tag);
    for (const [k, v] of Object.entries(attrs)) n.setAttribute(k, v);
    if (parent) parent.append(n);
    return n;
  };

  /* A flight path: a curve that lifts to the north. The `nth` trip between the same two places lifts
     further, so both show. Where the short way round crosses the edge of the map, the great circle
     is drawn instead, which leaves on one side and comes back on the other. */
  function arc(a, b, nth) {
    if (Math.abs(a[0] - b[0]) > 180) return path({ type: "LineString", coordinates: [a, b] });
    const [x1, y1] = projection(a), [x2, y2] = projection(b);
    const lift = 0.2 + 0.12 * nth;
    let nx = y2 - y1, ny = x1 - x2;
    if (ny > 0) { nx = -nx; ny = -ny; }
    const f = (n) => n.toFixed(2);
    return `M${f(x1)},${f(y1)}Q${f((x1 + x2) / 2 + nx * lift * 2)},${f((y1 + y2) / 2 + ny * lift * 2)} ${f(x2)},${f(y2)}`;
  }

  window.WorldMap = class {
    constructor(el, { interactive = true } = {}) {
      this.el = el;
      this.interactive = interactive;
      this.pins = [];
      this.svg = node("svg", { role: "group", "aria-label": el.dataset.label || "Map" }, el);
      this.world = node("g", { class: "world" }, this.svg);
      this.top = node("g", {}, this.svg);
      this.zoom = geo.zoom().on("zoom", (ev) => this.place(ev.transform));
      this.sel = geo.select(this.svg);
      if (interactive) {
        this.sel.call(this.zoom);
        this.controls();
        this.svg.addEventListener("click", (ev) => { if (!ev.target.closest(".pin")) this.close(); });
        el.addEventListener("keydown", (ev) => { if (ev.key === "Escape") this.close(true); });
      }
      this.t = geo.zoomIdentity;
      this.resize();
      new ResizeObserver(() => this.resize()).observe(el);
    }

    async load() {
      const r = await fetch(this.el.dataset.world);
      if (!r.ok) throw new Error(`World outlines: HTTP ${r.status}`);
      const topo = await r.json();
      const all = topo.objects.countries;
      this.countries = geo.feature(topo, all).features;
      node("path", { class: "sea", d: path({ type: "Sphere" }) }, this.world);
      node("path", { class: "land", d: path(geo.merge(topo, all.geometries)) }, this.world);
      this.visited = node("g", { class: "visited" }, this.world);
      node("path", { class: "borders", d: path(geo.mesh(topo, all, (a, b) => a !== b)) }, this.world);
      this.arcs = node("g", { class: "arcs" }, this.world);
    }

    /* pins: [{lng, lat, label, title, className, ring, count, halo, popup}]
       arcs: [{from: [lng, lat], to: [lng, lat], colour, tentative}]
       countries: ISO codes to tint */
    show({ pins, arcs = [], countries = [] }) {
      this.close();
      const codes = new Set(countries);
      this.visited.replaceChildren();
      this.countries.filter((c) => codes.has(c.id)).forEach((c) => node("path", { d: path(c) }, this.visited));

      const seen = {};
      this.arcs.replaceChildren();
      for (const a of arcs) {
        const key = [a.from, a.to].map(String).sort().join("|");
        const nth = (seen[key] = (seen[key] ?? -1) + 1);
        const line = node("path", { d: arc(a.from, a.to, nth), class: a.tentative ? "tentative" : "" }, this.arcs);
        line.style.stroke = a.colour;
      }

      this.top.replaceChildren();
      this.pins = pins.map((p) => {
        const g = node("g", { class: `pin ${p.className || ""}` }, this.top);
        const r = (p.count > 1 ? 10 : 7) - (this.w < PHONE ? 1.5 : 0);
        if (p.halo) node("circle", { class: "halo", r: r + 5 }, g);
        node("circle", { class: "back", r }, g);
        const dot = node("circle", { class: "fill", r }, g);
        if (p.ring) dot.style.stroke = p.ring;
        if (p.count > 1) node("text", { class: "count", dy: "0.35em" }, g).textContent = p.count;
        const label = node("text", { class: "name", dy: "0.35em" }, g);
        label.textContent = p.label || "";
        if (p.popup) {
          node("circle", { class: "hit", r: 18 }, g);
          g.setAttribute("tabindex", "0");
          g.setAttribute("role", "button");
          g.setAttribute("aria-label", p.title);
          const open = () => this.open(pin);
          g.addEventListener("click", open);
          g.addEventListener("keydown", (ev) => {
            if (ev.key === "Enter" || ev.key === " ") { ev.preventDefault(); open(); }
          });
        }
        const [x, y] = projection([p.lng, p.lat]);
        const pin = { ...p, x, y, r, g, text: label, wide: label.getBBox().width };
        return pin;
      });
      this.place(this.t);
    }

    /* Move the pins and the popup with the map, and hide the names that would run into others. */
    place(t) {
      this.t = t;
      this.world.setAttribute("transform", t);
      const boxes = [];
      const free = (b) => boxes.every((o) => b[0] > o[2] || b[2] < o[0] || b[1] > o[3] || b[3] < o[1]);
      for (const p of this.pins) {
        [p.sx, p.sy] = t.apply([p.x, p.y]);
        p.g.setAttribute("transform", `translate(${p.sx.toFixed(1)},${p.sy.toFixed(1)})`);
        boxes.push([p.sx - p.r, p.sy - p.r, p.sx + p.r, p.sy + p.r]);
      }
      for (const p of this.pins) {
        const gap = p.r + 5;
        const at = [[p.sx + gap, "start"], [p.sx - gap - p.wide, "end"]].find(([x]) =>
          x > 4 && x + p.wide < this.w - 4 && free([x, p.sy - 8, x + p.wide, p.sy + 8]));
        p.text.style.display = at ? "" : "none";
        if (!at) continue;
        p.text.setAttribute("text-anchor", at[1]);
        p.text.setAttribute("x", at[1] === "start" ? gap : -gap);
        boxes.push([at[0], p.sy - 8, at[0] + p.wide, p.sy + 8]);
      }
      if (this.popup) this.movePopup();
    }

    resize() {
      const { clientWidth: w, clientHeight: h } = this.el;
      if (!w || !h || (w === this.w && h === this.h)) return;
      const centre = this.w && this.t.invert([this.w / 2, this.h / 2]);
      const k = this.t.k;
      Object.assign(this, { w, h });
      this.svg.setAttribute("viewBox", `0 0 ${w} ${h}`);
      const min = Math.min(w / WIDTH, h / HEIGHT) * 0.96;
      this.zoom.extent([[0, 0], [w, h]]).scaleExtent([min, 40]).translateExtent([[-40, -40], [WIDTH + 40, HEIGHT + 40]]);
      if (centre) this.look(centre, Math.max(k, min)); else this.look([WIDTH / 2, HEIGHT / 2], min);
    }

    look([x, y], k, animate) {
      const t = geo.zoomIdentity.translate(this.w / 2 - x * k, this.h / 2 - y * k).scale(k);
      (animate && !still.matches ? this.sel.transition().duration(450) : this.sel).call(this.zoom.transform, t);
    }

    /* Show all pins, with room for the arcs and names around them. */
    fit(animate) {
      if (!this.pins.length) return;
      const xs = this.pins.map((p) => p.x), ys = this.pins.map((p) => p.y);
      const [x0, x1, y0, y1] = [Math.min(...xs), Math.max(...xs), Math.min(...ys), Math.max(...ys)];
      const pad = this.w < PHONE ? 36 : 80;
      const lift = (x1 - x0) * 0.12; // arcs rise above the pins
      const k = Math.min((this.w - pad * 2) / (x1 - x0 || 1), (this.h - pad * 2) / (y1 - y0 + lift || 1), 7);
      this.look([(x0 + x1) / 2, (y0 - lift + y1) / 2], Math.max(k, this.zoom.scaleExtent()[0]), animate);
    }

    centre(lng, lat, k) { this.look(projection([lng, lat]), k); }

    controls() {
      const box = document.createElement("div");
      box.className = "map-controls";
      const button = (text, label, run) => {
        const b = document.createElement("button");
        Object.assign(b, { type: "button", textContent: text, title: label, onclick: run });
        b.setAttribute("aria-label", label);
        box.append(b);
      };
      const by = (f) => () => (still.matches ? this.sel : this.sel.transition().duration(250)).call(this.zoom.scaleBy, f);
      button("+", "Zoom in", by(1.8));
      button("−", "Zoom out", by(1 / 1.8));
      button("⤢", "Show all stays", () => this.fit(true));
      this.el.append(box);
    }

    open(pin) {
      this.close();
      // Zoomed out, pins sit on top of each other: list every place under the tap, nearest first.
      const near = this.pins.map((p) => [Math.hypot(p.sx - pin.sx, p.sy - pin.sy), p])
        .filter(([d]) => d < 20).sort((a, b) => a[0] - b[0]).map(([, p]) => p);
      const box = document.createElement("div");
      box.className = "map-popup";
      box.setAttribute("role", "dialog");
      box.setAttribute("aria-label", pin.title);
      box.tabIndex = -1;
      box.innerHTML = `<button type="button" class="map-close" aria-label="Close">×</button>${near.map((p) => `<section>${p.popup}</section>`).join("")}`;
      box.querySelector(".map-close").onclick = () => this.close(true);
      this.el.append(box);
      this.popup = { box, pin };
      this.movePopup();
      box.focus({ preventScroll: true });
    }

    movePopup() {
      const { box, pin } = this.popup;
      const [bw, bh] = [box.offsetWidth, box.offsetHeight];
      const x = Math.max(8, Math.min(this.w - bw - 8, pin.sx - bw / 2));
      const above = pin.sy - bh - pin.r - 10;
      const y = above > 8 ? above : Math.min(pin.sy + pin.r + 10, this.h - bh - 8);
      box.style.transform = `translate(${Math.round(x)}px, ${Math.round(Math.max(8, y))}px)`;
      box.style.visibility = pin.sx < 0 || pin.sx > this.w || pin.sy < 0 || pin.sy > this.h ? "hidden" : "";
    }

    close(refocus) {
      if (!this.popup) return;
      this.popup.box.remove();
      if (refocus) this.popup.pin.g.focus();
      this.popup = null;
    }
  };
})();
