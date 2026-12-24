/// <reference types="vitest/config" />
import tailwindcss from "@tailwindcss/vite";
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const target = "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react(), tailwindcss()],
  server: {
    // `SENTINEL_TOKEN=$(python3 scripts/gui_server.py token) npm run dev`
    proxy: {
      "/api": {
        target,
        changeOrigin: true,
        headers: process.env.SENTINEL_TOKEN
          ? { "X-Sentinel-Token": process.env.SENTINEL_TOKEN }
          : undefined,
      },
    },
  },
  build: { outDir: "dist", assetsInlineLimit: 0 },
  test: { environment: "jsdom", setupFiles: ["src/test/setup.ts"], testTimeout: 20_000 },
});
