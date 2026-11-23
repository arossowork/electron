// Screenshots of the demo (VITE_DEMO=1): every canvas tab of the finished run in dark, the main tabs in light, the
// running run, the pages and three narrow views. Needs a demo server, for example `npm run dev:demo`.
//   node scripts/screenshots.mjs [outDir] [baseUrl]     defaults: /tmp/hwflow-shots http://localhost:5174
import { mkdirSync } from "node:fs";
import { chromium } from "@playwright/test";

const out = process.argv[2] ?? "/tmp/hwflow-shots";
const base = process.argv[3] ?? "http://localhost:5174";
// run and project ids of src/demo/fixtures.ts
const LIVE = "0191c7a2-5e10-7000-8000-00000000d001";
const PASS = "0191a3e8-9b44-7000-8000-00000000d002";
const PROJECT = "01900000-0000-7000-8000-0000000000c1";
const TABS = ["overview", "schematic", "pcb", "3d", "bom", "report", "files", "log"];

mkdirSync(out, { recursive: true });
// WebGL in headless Chromium goes through SwiftShader
const browser = await chromium.launch({ args: ["--use-gl=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"] });
const errors = [];

async function open(scheme, width = 1440, height = 900) {
  // reduced motion: no intro turn of the 3D camera, no frame animation, so shots are repeatable
  const ctx = await browser.newContext({ viewport: { width, height }, colorScheme: scheme, reducedMotion: "reduce" });
  const page = await ctx.newPage();
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => m.type() === "error" && errors.push(m.text()));
  return page;
}

// wait until the viewer of the tab has drawn its file
async function ready(page, tab) {
  if (tab === "schematic") await page.waitForSelector(".sch-viewer svg", { state: "attached", timeout: 30_000 });
  if (tab === "pcb") await page.waitForSelector(".pcb-layer svg", { state: "attached", timeout: 30_000 });
  if (tab === "bom") await page.waitForSelector(".bom-table tbody tr", { timeout: 30_000 });
  if (tab === "3d") {
    await page.waitForSelector('.three-stage[data-state="ready"]', { timeout: 60_000 });
    await page.waitForTimeout(1200);
  }
  if (tab === "report") await page.waitForSelector("article.doc h1", { timeout: 10_000 });
  await page.waitForTimeout(600);
}

for (const scheme of ["dark", "light"]) {
  const page = await open(scheme);
  for (const tab of TABS) {
    if (scheme === "light" && !["overview", "schematic", "pcb", "3d"].includes(tab)) continue;
    await page.goto(`${base}/runs/${PASS}${tab === "overview" ? "" : `?tab=${tab}`}`);
    await ready(page, tab);
    await page.screenshot({ path: `${out}/${scheme}-${tab}.png` });
  }
  await page.context().close();
}

{
  const page = await open("dark");
  await page.goto(`${base}/runs/${LIVE}`);
  await page.waitForSelector('[data-testid="questions"]', { timeout: 30_000 }); // the scripted run asks after a few seconds
  await page.waitForTimeout(600);
  await page.screenshot({ path: `${out}/dark-running.png` });
  for (const [name, path, text] of [
    ["projects", "/projects", "tube-preamp"],
    ["project", `/projects/${PROJECT}`, "Start a run"],
    ["settings", "/settings", "Members"],
  ]) {
    await page.goto(`${base}${path}`);
    await page.getByText(text, { exact: false }).first().waitFor();
    await page.waitForTimeout(500);
    await page.screenshot({ path: `${out}/dark-${name}.png` });
  }
  // demo auth is bypassed: signing out is the way to the login page
  await page.getByRole("button", { name: /sign out/i }).click();
  await page.getByRole("heading", { name: "Sign in" }).waitFor();
  await page.waitForTimeout(500);
  await page.screenshot({ path: `${out}/dark-login.png` });
  await page.context().close();
}

{
  const page = await open("dark", 600, 900);
  for (const tab of ["bom", "pcb", "3d"]) {
    await page.goto(`${base}/runs/${PASS}?tab=${tab}`);
    await page.getByRole("button", { name: "Canvas", exact: true }).click();
    await ready(page, tab);
    await page.screenshot({ path: `${out}/dark-600-${tab}.png` });
  }
  await page.context().close();
}

await browser.close();
console.log(errors.length ? `console errors:\n${errors.join("\n")}` : `wrote shots to ${out}, no console errors`);
process.exitCode = errors.length ? 1 : 0;
