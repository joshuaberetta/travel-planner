/* Paper (light), sepia or night (dark). static/js/theme.js sets it before the
   first paint; this moves on to the next one. It follows the device until the
   person picks another; coming round to the device's own goes back to following it. */
const LOOKS = ["light", "sepia", "dark"];

export function toggleTheme() {
  const root = document.documentElement;
  const device = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const next = LOOKS[(LOOKS.indexOf(root.dataset.theme ?? "light") + 1) % LOOKS.length];
  try {
    if (next === device) localStorage.removeItem("theme");
    else localStorage.setItem("theme", next);
  } catch { /* private mode: lasts for this page */ }
  root.dataset.theme = next;
}

export function remember(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* private mode */ }
}
