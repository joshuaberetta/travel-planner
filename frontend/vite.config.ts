import react from "@vitejs/plugin-react";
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
    rollupOptions: { input: "src/app/main.tsx" },
  },
  server: { origin: "http://localhost:5173", cors: true },
  test: { environment: "jsdom", include: ["src/**/*.test.{ts,tsx}"] },
});
