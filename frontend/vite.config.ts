import react from "@vitejs/plugin-react";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { defineConfig } from "vitest/config";

// The app. Django serves the result from /static/app/ (see travel/assets.py).
export default defineConfig({
  base: "/static/app/",
  plugins: [react()],
  resolve: { alias: { "@": fileURLToPath(new URL("./src/app", import.meta.url)) } },
  build: {
    outDir: "dist/app",
    emptyOutDir: true,
    manifest: true,
    // Besides the app itself: scripts that only some pages name (travel/plug.py).
    // Nothing imports them, so nobody else's browser learns of them.
    rollupOptions: {
      input: ["src/app/main.tsx", "src/freedom/index.tsx"].filter((f) => existsSync(fileURLToPath(new URL(f, import.meta.url)))),
      preserveEntrySignatures: "exports-only",
      // Named by content alone: a name would say what is in it.
      output: { entryFileNames: (chunk) => (chunk.name === "main" ? "assets/main-[hash].js" : "assets/[hash].js") },
    },
  },
  server: { origin: "http://localhost:5173", cors: true },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"] },
});
