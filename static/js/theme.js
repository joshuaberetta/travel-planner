/* Before the first paint, so nothing flashes or jumps: light or dark (the
   device's choice until the person picks the other), and whether the sidebar
   is folded. The app (frontend/src/app/lib/theme.ts) changes both later. */
(function () {
  "use strict";
  var root = document.documentElement;
  var get = function (key) { try { return localStorage.getItem(key); } catch (e) { return null; } };
  var dark = matchMedia("(prefers-color-scheme: dark)");
  var apply = function () { root.dataset.theme = get("theme") || (dark.matches ? "dark" : "light"); };
  apply();
  dark.addEventListener("change", apply);
  addEventListener("storage", apply); // another tab changed it
  var side = get("sidebar");
  if (side ? side === "small" : innerWidth < 1100) root.classList.add("side-small");
  // Pages without the app (sign-in) have a plain button for the theme.
  document.addEventListener("click", function (ev) {
    if (!ev.target.closest || !ev.target.closest("[data-theme-toggle]")) return;
    var next = root.dataset.theme === "dark" ? "light" : "dark";
    try {
      if (next === (dark.matches ? "dark" : "light")) localStorage.removeItem("theme");
      else localStorage.setItem("theme", next);
    } catch (e) { /* private mode: lasts for this page */ }
    root.dataset.theme = next;
  });
})();
