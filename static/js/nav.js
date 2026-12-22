/* The app's menu. On a wide screen it is a sidebar that folds to icons, and
   the choice is remembered. On a phone the same menu is a sheet that "More"
   opens from the bottom bar. */
(function () {
  "use strict";
  const root = document.documentElement;
  const side = document.getElementById("sidebar");
  const page = document.getElementById("main");
  const more = document.querySelector("[data-sheet-open]");
  const toggle = document.querySelector("[data-side-toggle]");
  const phone = matchMedia("(max-width: 760px)");

  function showState() {
    const small = root.classList.contains("side-small");
    toggle.setAttribute("aria-expanded", String(!small));
    toggle.setAttribute("aria-label", small ? "Expand menu" : "Collapse menu");
  }
  toggle.addEventListener("click", () => {
    const small = root.classList.toggle("side-small");
    try { localStorage.setItem("sidebar", small ? "small" : "wide"); } catch { /* private mode */ }
    showState();
  });
  showState();

  function sheet(open) {
    root.classList.toggle("sheet-open", open);
    more.setAttribute("aria-expanded", String(open));
    page.inert = open;
    more.parentElement.inert = open;
    if (open) side.focus(); else more.focus();
  }
  more.addEventListener("click", () => sheet(true));
  document.querySelectorAll("[data-sheet-close]").forEach((el) => el.addEventListener("click", () => sheet(false)));
  document.addEventListener("keydown", (ev) => {
    if (ev.key === "Escape" && root.classList.contains("sheet-open")) sheet(false);
  });
  phone.addEventListener("change", () => { if (root.classList.contains("sheet-open")) sheet(false); });
  // Coming back with the browser's Back button should not show an open menu.
  addEventListener("pageshow", (ev) => { if (ev.persisted && root.classList.contains("sheet-open")) sheet(false); });

  // Timeline, Map and List share their filters: keep them when switching.
  document.querySelectorAll(".tabs a").forEach((a) => a.addEventListener("click", () => {
    if (document.querySelector("form.filters")) a.search = location.search;
  }));
})();
