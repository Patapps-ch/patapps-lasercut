/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Configuration Vite : plugin React, proxy dev vers le backend (port 8200),
// build statique dans "dist" (servi par FastAPI en prod), tests via Vitest.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      // En dev, l'API et le WebSocket sont relayés vers le backend FastAPI.
      "/api": {
        target: "http://localhost:8200",
        changeOrigin: true,
      },
      "/ws": {
        target: "http://localhost:8200",
        changeOrigin: true,
        ws: true,
      },
    },
  },
  build: {
    outDir: "dist",
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/setupTests.ts"],
  },
});
