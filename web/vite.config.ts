/// <reference types="vitest/config" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Dev: the API runs on 127.0.0.1:8080 (hwplatform-api); /api is proxied so the browser sees one origin.
// Path prefix: `vite build --base /platform/` (web/Dockerfile WEB_BASE) for the VPS host nginx; default "/".
export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": "http://127.0.0.1:8080" } },
  // assetsInlineLimit 0: no data: URIs for fonts or images, the CSP allows data: for img-src only
  build: { sourcemap: false, target: "es2022", assetsInlineLimit: 0 },
  test: { environment: "jsdom", include: ["src/**/*.test.ts", "src/**/*.test.tsx"] },
});
