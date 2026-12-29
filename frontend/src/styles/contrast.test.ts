import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

/* A label is read against its own background in every look: 4.5 to 1 at least. */
const css = readFileSync("src/styles/app.css", "utf8");
const block = (selector: string) => {
  const at = css.indexOf(`${selector} {`);
  return Object.fromEntries([...css.slice(at, css.indexOf("\n}", at)).matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})\b/g)].map((m) => [m[1], m[2]]));
};
const light = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: string, b: string) => { const [x, y] = [light(a), light(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };

test.each([["light", ":root"], ["sepia", ':root[data-theme="sepia"]'], ["dark", ':root[data-theme="dark"]']])("labels can be read in %s", (_name, selector) => {
  const c = block(selector);
  expect(contrast(c["info-ink"], c["info-bg"]), "a plain label, such as Shared").toBeGreaterThanOrEqual(4.5);
  for (const wash of ["work", "personal", "joint"]) expect(contrast(c["on-cat"], c[wash]), wash).toBeGreaterThanOrEqual(4.5);
});

test("a label without a category takes the ink made for its background", () => {
  expect(css).toMatch(/\.pill \{[^}]*color: var\(--pill-ink, var\(--info-ink\)\); background: var\(--cat, var\(--info-bg\)\)/);
  for (const rule of css.match(/\{[^}]*--cat: [^}]*\}/g) ?? []) expect(rule).toContain("--pill-ink: var(--on-cat)");
});
