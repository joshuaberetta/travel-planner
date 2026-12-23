/* Before the first paint, so nothing flashes or jumps: paper (light), sepia
   or night (dark; the device's choice of light or dark until the person picks
   another), and whether the sidebar is folded. The app (frontend/src/app/lib/theme.ts) changes both later. */
(function () {
  "use strict";
  var root = document.documentElement;
  var get = function (key) { try { return localStorage.getItem(key); } catch (e) { return null; } };
  var dark = matchMedia("(prefers-color-scheme: dark)");
  var looks = ["light", "sepia", "dark"];
  var apply = function () {
    var saved = get("theme");
    root.dataset.theme = looks.indexOf(saved) >= 0 ? saved : dark.matches ? "dark" : "light";
  };
  apply();
  dark.addEventListener("change", apply);
  addEventListener("storage", apply); // another tab changed it
  var side = get("sidebar");
  if (side ? side === "small" : innerWidth < 1100) root.classList.add("side-small");
  // Pages without the app (sign-in) have a plain button for the theme.
  document.addEventListener("click", function (ev) {
    if (!ev.target.closest || !ev.target.closest("[data-theme-toggle]")) return;
    var next = looks[(looks.indexOf(root.dataset.theme) + 1) % looks.length];
    try {
      if (next === (dark.matches ? "dark" : "light")) localStorage.removeItem("theme");
      else localStorage.setItem("theme", next);
    } catch (e) { /* private mode: lasts for this page */ }
    root.dataset.theme = next;
  });
})();
