import { defineConfig } from "@playwright/test";

// Demo-mode e2e: no backend. It starts its own Vite server with VITE_DEMO=1 (in-memory fixtures, see docs/web.md) on a
// port of its own, so a dev server on 5174 or 5180 can keep running. `npm run e2e:demo`.
// Set E2E_DEMO_URL to test an already served build instead (for example the CSP server of docs/web.md).
const url = process.env.E2E_DEMO_URL;
export default defineConfig({
  testDir: "./e2e",
  testMatch: "demo.spec.ts",
  timeout: 90_000,
  retries: 0,
  workers: 1,
  reporter: [["list"]],
  use: {
    baseURL: url ?? "http://127.0.0.1:5183",
    viewport: { width: 1440, height: 900 },
    trace: "retain-on-failure",
    // WebGL in headless Chromium goes through SwiftShader
    launchOptions: { args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] },
  },
  webServer: url
    ? undefined
    : { command: "VITE_DEMO=1 npx vite --port 5183 --strictPort --host 127.0.0.1", url: "http://127.0.0.1:5183", reuseExistingServer: true, timeout: 60_000 },
});
