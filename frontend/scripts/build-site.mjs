// Build the homepage into ../site: the scripts and styles (Vite), then each
// language's HTML, rendered here from the same React components: English at
// site/index.html, the others in a folder each (site/fr/index.html).
//
//   npm run build:site
//
// site/ is committed, because the web server serves it straight from the
// checkout. CI runs this and fails if the result differs from what is there.
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { build } from "vite";

const here = fileURLToPath(new URL("..", import.meta.url));
const out = join(here, "..", "site");
const configFile = join(here, "vite.site.config.ts");
const HOME = "https://vagemo.com";

rmSync(join(out, "assets"), { recursive: true, force: true });
await build({ configFile, logLevel: "warn" });

// The same page, built to run here.
const tmp = join(here, "node_modules", ".site-build"); // inside node_modules, so it finds React
await build({
  configFile,
  logLevel: "warn",
  build: { ssr: join(here, "src/site/render.tsx"), outDir: tmp, emptyOutDir: true, rollupOptions: { output: { entryFileNames: "home.mjs" } } },
});
const { LANGUAGES, head, render, setLanguage } = await import(pathToFileURL(join(tmp, "home.mjs")).href);
rmSync(tmp, { recursive: true, force: true });

const html = readFileSync(join(out, "index.html"), "utf8");
const escape = (s) => s.replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;");
const address = (l) => (l.short === "en" ? `${HOME}/` : `${HOME}/${l.short}/`);

/** Swap one piece of the page, and stop if it isn't there exactly once. */
function swap(page, from, to) {
  if (page.split(from).length !== 2) throw new Error(`index.html should have this once: ${from}`);
  return page.replace(from, () => to);
}

setLanguage("en-gb");
const english = head();
const alternates = [...LANGUAGES.map((l) => [l.short, address(l)]), ["x-default", `${HOME}/`]]
  .map(([lang, href]) => `<link rel="alternate" hreflang="${lang}" href="${href}">`).join("\n  ");

for (const l of LANGUAGES) {
  const words = l.short === "en" ? {} : JSON.parse(readFileSync(join(here, "src/i18n/site", `${l.code}.json`), "utf8"));
  setLanguage(l.code, words);
  const mine = head();
  let page = swap(html, "<!--app-->", render());
  page = swap(page, '<html lang="en">', `<html lang="${l.short}"${l.dir === "rtl" ? ' dir="rtl"' : ""}>`);
  page = swap(page, `<title>${english.title}</title>`, `<title>${escape(mine.title)}</title>`);
  for (const name of ['property="og:title"', 'name="description"', 'property="og:description"', 'property="og:image:alt"']) {
    const key = name.includes("title") ? "title" : name.includes("alt") ? "imageAlt" : "description";
    page = swap(page, `<meta ${name} content="${english[key]}">`, `<meta ${name} content="${escape(mine[key])}">`);
  }
  page = swap(page, `<meta property="og:url" content="${HOME}/">`, `<meta property="og:url" content="${address(l)}">`);
  page = swap(page, `<link rel="canonical" href="${HOME}/">`, `<link rel="canonical" href="${address(l)}">\n  ${alternates}`);
  let file = join(out, "index.html");
  if (l.short !== "en") {
    page = page.replaceAll('="./assets/', '="../assets/').replace(/href="(icon\.svg|favicon\.ico|apple-touch-icon\.png)"/g, 'href="../$1"');
    mkdirSync(join(out, l.short), { recursive: true });
    file = join(out, l.short, "index.html");
  }
  writeFileSync(file, page);
}
console.log(`site/ written in ${LANGUAGES.map((l) => l.name).join(", ")}`);
