import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vite";

// The homepage (vagemo.com). Built into the repository's site/ folder, which
// the web server serves as it is; scripts/build-site.mjs then writes the
// page's HTML into it, so it reads without JavaScript.
export default defineConfig({
  root: fileURLToPath(new URL("./src/site", import.meta.url)),
  base: "./",
  publicDir: false,
  plugins: [react()],
  build: {
    outDir: fileURLToPath(new URL("../site", import.meta.url)),
    emptyOutDir: false,
    assetsDir: "assets",
    assetsInlineLimit: 0,
  },
});
