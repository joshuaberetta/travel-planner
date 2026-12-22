/* Light or dark. static/js/theme.js sets it before the first paint; this
   changes it. It follows the device until the person picks the other one;
   picking the device's own again goes back to following it. */
export function toggleTheme() {
  const root = document.documentElement;
  const device = matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
  const next = root.dataset.theme === "dark" ? "light" : "dark";
  try {
    if (next === device) localStorage.removeItem("theme");
    else localStorage.setItem("theme", next);
  } catch { /* private mode: lasts for this page */ }
  root.dataset.theme = next;
}

export function remember(key: string, value: string) {
  try { localStorage.setItem(key, value); } catch { /* private mode */ }
}
