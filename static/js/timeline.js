/* Timeline page: one row per person, stays as ranges, events as diamonds. */
(function () {
  "use strict";
  const el = document.getElementById("timeline");
  const dataUrl = el.dataset.url;
  const newStayUrl = el.dataset.newStayUrl;
  const groups = new vis.DataSet();
  const items = new vis.DataSet();
  let urls = {};
  let firstLoad = true;

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));

  const timeline = new vis.Timeline(el, items, groups, {
    stack: true,
    orientation: { axis: "both" },
    zoomMin: 1000 * 60 * 60 * 24 * 7,
    zoomMax: 1000 * 60 * 60 * 24 * 366 * 3,
    margin: { item: { horizontal: 2, vertical: 4 } },
    groupOrder: "order",
    tooltip: { followMouse: true, overflowMethod: "cap" },
    // All strings are escaped above, and group labels need inline styles.
    xss: { disabled: true },
  });

  function fmt(iso) {
    return new Date(iso + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short" });
  }

  function render(data) {
    urls = {};
    groups.clear();
    items.clear();
    groups.add(data.people.map((p, i) => ({
      id: p.id,
      order: i,
      content: `<span class="dot" style="background:${esc(p.colour)}"></span>${esc(p.name)}`,
      style: `border-left: 4px solid ${p.colour}`,
    })));
    const stayItems = data.stays.map((s) => {
      urls[`s${s.id}`] = s.url;
      const where = s.place ? `${s.place.name}${s.place.country ? ", " + s.place.country : ""}` : "";
      return {
        id: `s${s.id}`,
        group: s.person,
        start: s.start,
        end: s.end_exclusive,
        content: esc(s.title),
        className: `cat-${s.category} status-${s.status}`,
        title: `<strong>${esc(s.title)}</strong><br>${esc(where)}<br>${fmt(s.start)} – ${fmt(s.end)}<br>${esc(s.category)} · ${esc(s.status)}`,
      };
    });
    const eventItems = data.events.map((e) => {
      if (e.url) urls[`e${e.id}`] = e.url;
      return {
        id: `e${e.id}`,
        group: e.person,
        start: e.start,
        end: e.end_exclusive,
        content: `◆ ${esc(e.title)}`,
        className: `event cat-${e.category} status-${e.status}`,
        title: `<strong>${esc(e.title)}</strong><br>${fmt(e.start)} – ${fmt(e.end)}`,
      };
    });
    items.add([...stayItems, ...eventItems]);
    document.getElementById("timeline-empty").hidden = items.length > 0;
    if (firstLoad && items.length) {
      firstLoad = false;
      const today = new Date();
      const starts = data.stays.map((s) => new Date(s.start));
      const first = new Date(Math.max(today - 1000 * 60 * 60 * 24 * 14, Math.min(...starts)));
      const end = new Date(first.getTime() + 1000 * 60 * 60 * 24 * 120);
      timeline.setWindow(first, end, { animation: false });
    }
  }

  async function load() {
    try {
      render(await TravelFilters.fetchData(dataUrl));
    } catch (err) {
      console.error(err);
      document.getElementById("timeline-error").hidden = false;
    }
  }

  timeline.on("click", (props) => {
    if (props.item && urls[props.item]) window.location = urls[props.item];
  });
  timeline.on("doubleClick", (props) => {
    if (!props.item && props.time) {
      const d = props.time;
      const iso = `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
      window.location = `${newStayUrl}?start=${iso}`;
    }
  });

  const range = (days) => () => {
    const now = new Date();
    timeline.setWindow(new Date(now - 1000 * 60 * 60 * 24 * 7), new Date(now.getTime() + 1000 * 60 * 60 * 24 * days));
  };
  document.querySelector("[data-tl=today]").addEventListener("click", range(90));
  document.querySelector("[data-tl=year]").addEventListener("click", range(365));
  document.querySelector("[data-tl=fit]").addEventListener("click", () => timeline.fit());

  TravelFilters.onChange(load);
  load();
})();
