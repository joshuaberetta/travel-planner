import { readFileSync } from "node:fs";
import { expect, test } from "vitest";

/* A label is read against its own background in every look: 4.5 to 1 at least. */
const css = readFileSync("src/styles/app.css", "utf8");
const journey = readFileSync("src/styles/journey.css", "utf8");
const block = (selector: string) => {
  const at = css.indexOf(`${selector} {`);
  return Object.fromEntries([...css.slice(at, css.indexOf("\n}", at)).matchAll(/--([\w-]+):\s*(#[0-9a-f]{6})\b/g)].map((m) => [m[1], m[2]]));
};
const light = (hex: string) => {
  const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4));
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: string, b: string) => { const [x, y] = [light(a), light(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };

/** What is really drawn when `top` lies over `under` at this strength. */
const over = (top: string, under: string, alpha: number) => "#" + [1, 3, 5].map((i) => Math.round(parseInt(top.slice(i, i + 2), 16) * alpha + parseInt(under.slice(i, i + 2), 16) * (1 - alpha)).toString(16).padStart(2, "0")).join("");
const LOOKS = [["light", ":root"], ["sepia", ':root[data-theme="sepia"]'], ["dark", ':root[data-theme="dark"]']];

test.each(LOOKS)("labels can be read in %s", (_name, selector) => {
  const c = block(selector);
  expect(contrast(c["info-ink"], c["info-bg"]), "a plain label, such as Shared").toBeGreaterThanOrEqual(4.5);
  for (const wash of ["work", "personal", "joint"]) expect(contrast(c["on-cat"], c[wash]), wash).toBeGreaterThanOrEqual(4.5);
});

test.each(LOOKS)("a stay whose details are hidden can be read in %s", (_name, selector) => {
  const c = block(selector);
  const at = css.indexOf(`${selector} {`);
  const [, r, g, b, alpha] = css.slice(at, css.indexOf("\n}", at)).match(/--stripe: rgba\((\d+), (\d+), (\d+), ([\d.]+)\)/)!;
  const stripe = "#" + [r, g, b].map((n) => Number(n).toString(16).padStart(2, "0")).join("");
  // app.css draws it on --neutral, the timeline on --line; a tentative one is striped, and a tentative pin is let through to the map.
  for (const paper of [c.neutral, c.line]) {
    expect(contrast(c["on-neutral"], paper), "confirmed").toBeGreaterThanOrEqual(4.5);
    expect(contrast(c["on-neutral"], over(stripe, paper, Number(alpha))), "tentative").toBeGreaterThanOrEqual(4.5);
  }
  expect(contrast(c["on-neutral"], over(c.neutral, c.land, 0.6)), "a tentative pin").toBeGreaterThanOrEqual(4.5);
});

test("a label without a category takes the ink made for its background", () => {
  expect(css).toMatch(/\.pill \{[^}]*color: var\(--pill-ink, var\(--info-ink\)\); background: var\(--cat, var\(--info-bg\)\)/);
  for (const rule of `${css}${journey}`.match(/\{[^}]*--cat: [^}]*\}/g) ?? []) expect(rule).toContain(`--pill-ink: var(${/--cat: var\(--(neutral|line)\)/.test(rule) ? "--on-neutral" : "--on-cat"})`);
});
