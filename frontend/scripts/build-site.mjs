// Build the homepage into ../site: the scripts and styles (Vite), then the
// page's own HTML, rendered here from the same React components.
//
//   npm run build:site
//
// site/ is committed, because the web server serves it straight from the
// checkout. CI runs this and fails if the result differs from what is there.
import { readFileSync, rmSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";
import { createElement } from "react";
import { renderToString } from "react-dom/server";
import { build } from "vite";

const here = fileURLToPath(new URL("..", import.meta.url));
const out = join(here, "..", "site");
const configFile = join(here, "vite.site.config.ts");

rmSync(join(out, "assets"), { recursive: true, force: true });
await build({ configFile, logLevel: "warn" });

// The same page, built to run here.
const tmp = join(here, "node_modules", ".site-build"); // inside node_modules, so it finds React
await build({
  configFile,
  logLevel: "warn",
  build: { ssr: join(here, "src/site/Home.tsx"), outDir: tmp, emptyOutDir: true, rollupOptions: { output: { entryFileNames: "home.mjs" } } },
});
const { default: Home } = await import(pathToFileURL(join(tmp, "home.mjs")).href);
rmSync(tmp, { recursive: true, force: true });

const file = join(out, "index.html");
const html = readFileSync(file, "utf8");
if (!html.includes("<!--app-->")) throw new Error("index.html has no <!--app--> mark");
writeFileSync(file, html.replace("<!--app-->", renderToString(createElement(Home))));
console.log("site/index.html written");
