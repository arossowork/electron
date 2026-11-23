import { existsSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

// Demo mode (VITE_DEMO=1, no backend): `npm run e2e:demo`. It opens every workspace tab of the finished run and checks
// that the viewers draw their files, with no console error. The finished run is the tube preamp (see src/demo/fixtures.ts).
const PASS = "0191a3e8-9b44-7000-8000-00000000d002";
const LIVE = "0191c7a2-5e10-7000-8000-00000000d001";
const FAIL = "0191b0d5-31c9-7000-8000-00000000d003";

// The sample board's files are generated, not in git (`npm run demo:assets`, src/demo/assets/README.md): a test that needs
// one is skipped without it, and the last test checks what the viewers say when it is missing.
const ASSETS = new URL("../src/demo/assets/", import.meta.url).pathname;
const has = (...names: string[]) => names.every((n) => existsSync(ASSETS + n));
const PCB_SVGS = ["pcb_f_cu.svg", "pcb_b_cu.svg", "pcb_f_silks.svg", "pcb_b_silks.svg", "pcb_edge_cuts.svg"];
const needs = (...names: string[]) => test.skip(!has(...names), `demo assets missing (${names.filter((n) => !has(n)).join(", ")}): run npm run demo:assets -- <project>/build`);

const errors = new WeakMap<Page, string[]>();
test.beforeEach(async ({ page }) => {
  const list: string[] = [];
  errors.set(page, list);
  page.on("pageerror", (e) => list.push(`pageerror: ${e.message}`));
  page.on("console", (m) => {
    if (m.type() === "error") list.push(`console: ${m.text()}`);
  });
  page.on("requestfailed", (r) => list.push(`request failed: ${r.url()}`));
  // a strict CSP reports here; the dev server has none, the production build served with the nginx header does
  await page.addInitScript(() => {
    document.addEventListener("securitypolicyviolation", (e) => console.error(`CSP: ${e.violatedDirective} ${e.blockedURI}`));
  });
});
test.afterEach(({ page }) => {
  expect(errors.get(page), "console errors").toEqual([]);
});

const open = async (page: Page, id: string, tab = "") => {
  await page.goto(`/runs/${id}${tab ? `?tab=${tab}` : ""}`);
  await expect(page.getByRole("tablist", { name: "Canvas views" })).toBeVisible();
};

test("overview shows the verdict and the score of the tube preamp", async ({ page }) => {
  await open(page, PASS);
  await expect(page.getByRole("tab", { name: "Overview" })).toBeVisible();
  await expect(page.locator(".tiles")).toContainText("309");
});

test("schematic: the SVG is drawn and can be zoomed", async ({ page }) => {
  needs("sch.svg");
  await open(page, PASS, "schematic");
  const svg = page.locator(".sch-viewer svg.viewer-svg-schematic");
  await expect(svg).toBeAttached({ timeout: 30_000 });
  expect(await svg.locator("*").count()).toBeGreaterThan(1000);
  await expect(page.locator(".viewer-fig")).toContainText("FIG. 01");
  const before = await page.locator(".zoom-readout").innerText();
  await page.getByRole("button", { name: "Zoom in" }).click();
  await expect.poll(() => page.locator(".zoom-readout").innerText()).not.toBe(before);
});

// ---- schematic net highlight (net map `sch/sch_nets`, schematic mm) ----
const PX_PER_MM = 96 / 25.4;
/** Screen position of a point of the sheet in mm, from the transform of the pan and zoom stage. */
const screenOf = (page: Page, x: number, y: number) =>
  page.evaluate(
    ([x, y, k]) => {
      const st = document.querySelector<HTMLElement>(".pz-stage")!;
      const vp = document.querySelector(".pz-viewport")!.getBoundingClientRect();
      const m = /translate\(([-\d.e]+)px, ([-\d.e]+)px\) scale\(([-\d.e]+)\)/.exec(st.style.transform)!;
      return { x: vp.left + +m[1] + x * k * +m[3], y: vp.top + +m[2] + y * k * +m[3], scale: +m[3] };
    },
    [x, y, PX_PER_MM] as const,
  );
// pins of the demo sheet (src/demo/assets/sch_nets.json): ref, pin, mm position, net
const R128_1 = { x: 622.3, y: 124.46, net: "BASS_W_L" };
const openSchematic = async (page: Page) => {
  await open(page, PASS, "schematic");
  await expect(page.locator(".sch-viewer svg.viewer-svg-schematic")).toBeAttached({ timeout: 30_000 });
  await expect(page.locator(".sch-search")).toBeVisible({ timeout: 15_000 });
};
/** Zoom with the wheel around a sheet point until the pins are a few px apart on screen. */
const zoomOn = async (page: Page, x: number, y: number, steps = 9) => {
  const s = await screenOf(page, x, y);
  await page.mouse.move(s.x, s.y);
  for (let i = 0; i < steps; i++) {
    await page.mouse.wheel(0, -120);
    await page.waitForTimeout(30);
  }
  await expect.poll(async () => (await screenOf(page, x, y)).scale).toBeGreaterThan(1.5);
};

test("schematic: fit and the first view show the drawing, not the A1 page", async ({ page }) => {
  needs("sch.svg");
  await page.setViewportSize({ width: 1440, height: 900 });
  await openSchematic(page);
  const vp = (await page.locator(".pz-viewport").boundingBox())!;
  const pageFit = Math.min((vp.width - 56) / (841 * PX_PER_MM), (vp.height - 100 - 56) / (594 * PX_PER_MM));
  const fitted = (await screenOf(page, 0, 0)).scale;
  expect(fitted).toBeGreaterThan(pageFit * 1.05);
  // the whole drawing is on screen: its corners (the dashed frames) are inside the viewport
  for (const [x, y] of [[22.86, 22.86], [780, 440]]) {
    const p = await screenOf(page, x, y);
    expect(p.x).toBeGreaterThan(vp.x);
    expect(p.x).toBeLessThan(vp.x + vp.width);
    expect(p.y).toBeGreaterThan(vp.y);
    expect(p.y).toBeLessThan(vp.y + vp.height);
  }
  // after a zoom, Fit goes back to the same view
  await page.getByRole("button", { name: "Zoom in" }).click();
  await page.getByRole("button", { name: "Fit to view" }).click();
  await expect.poll(async () => (await screenOf(page, 0, 0)).scale).toBeCloseTo(fitted, 5);
});

test("schematic: hovering a pin highlights its net and the chip names the pins", async ({ page }) => {
  needs("sch.svg", "sch_nets.json");
  await openSchematic(page);
  await zoomOn(page, R128_1.x, R128_1.y);
  const s = await screenOf(page, R128_1.x, R128_1.y);
  await page.mouse.move(s.x - 40, s.y - 40);
  await page.mouse.move(s.x, s.y, { steps: 4 });
  const chip = page.getByTestId("sch-chip");
  await expect(chip).toContainText("BASS_W_L");
  await expect(chip).toContainText("R128.1");
  await expect(chip).toContainText("4.7k");
  await expect(chip).toContainText("R128.1, C122.2, C123.1, J11.2");
  await expect(page.locator(".sch-hl-core")).toBeAttached(); // the net's wires
  await expect(page.locator(".sch-hl-hot")).toBeAttached(); // the pin under the pointer
  await expect(page.locator(".sch-hl-veil")).toBeAttached(); // the rest is dimmed
  await page.mouse.move(s.x + 300, s.y + 300); // empty paper far from anything
  await expect(chip).toHaveCount(0);
  await expect(page.locator(".sch-hl-core")).toHaveCount(0);
});

test("schematic: a click pins the net, Escape and a click on empty paper clear it, a part shows ref and value", async ({ page }) => {
  needs("sch.svg", "sch_nets.json");
  await openSchematic(page);
  await zoomOn(page, R128_1.x, R128_1.y);
  const s = await screenOf(page, R128_1.x, R128_1.y);
  await page.mouse.move(s.x, s.y, { steps: 3 });
  await page.mouse.click(s.x, s.y);
  await page.mouse.move(s.x + 300, s.y + 300);
  const chip = page.getByTestId("sch-chip");
  await expect(chip).toHaveAttribute("data-mode", "pinned");
  await expect(chip).toContainText("BASS_W_L");
  await expect(page.locator(".sch-hl-core")).toBeAttached();
  await page.keyboard.press("Escape");
  await expect(chip).toHaveCount(0);
  // pin again, clear with a click on empty paper
  await page.mouse.click(s.x, s.y);
  await page.mouse.move(s.x + 300, s.y + 300);
  await expect(chip).toHaveAttribute("data-mode", "pinned");
  await page.getByRole("button", { name: "Fit to view" }).click();
  const empty = await screenOf(page, 680, 360); // under the LINE frame, right of the ERC FLAGS frame: bare paper
  await page.mouse.click(empty.x, empty.y);
  await expect(chip).toHaveCount(0);
  await zoomOn(page, R128_1.x, R128_1.y);
  // the body of a part: ref and value, no net
  const body = await screenOf(page, 626.11, 124.46); // R128, 4.7k
  await page.mouse.move(body.x - 4, body.y - 12);
  await page.mouse.move(body.x, body.y, { steps: 3 });
  await expect(chip).toContainText("R128");
  await expect(chip).toContainText("4.7k");
});

test("schematic: the search finds a part and a net, flies to it and keeps it highlighted", async ({ page }) => {
  needs("sch.svg", "sch_nets.json");
  await openSchematic(page);
  const chip = page.getByTestId("sch-chip");
  const zoom = () => page.locator(".zoom-readout").innerText();
  const before = await zoom();
  await page.keyboard.press("/");
  await expect(page.getByRole("combobox", { name: /Find a part or a net/ })).toBeFocused();
  await page.keyboard.type("v4a");
  const matches = page.getByRole("listbox", { name: "Matches" }).getByRole("option");
  await expect(matches.first()).toContainText("V4A");
  await page.keyboard.press("Enter");
  await expect(chip).toContainText("V4A");
  await expect(chip).toContainText("ECC83");
  await expect(chip).toHaveAttribute("data-mode", "pinned");
  await expect.poll(zoom).not.toBe(before);
  await expect(page.locator(".sch-hl-box")).toHaveCount(1);
  await page.keyboard.press("Escape");
  await expect(chip).toHaveCount(0);
  await page.keyboard.press("/");
  await page.keyboard.type("bass_w_l");
  await matches.filter({ hasText: "BASS_W_L" }).first().click();
  await expect(chip).toContainText("BASS_W_L");
  await expect(chip).toContainText("4 pins");
  await expect(page.locator(".sch-hl-core")).toBeAttached();
});

test("schematic: without a net map the sheet still shows, with no highlight and no error", async ({ page }) => {
  needs("sch.svg");
  // the asset itself (the dev server also serves it as a module under `?url`: that request is left alone; a build hashes the name)
  await page.route((u) => /sch_nets[^/]*\.json$/.test(u.pathname) && !u.search, (r) => r.fulfill({ status: 200, contentType: "application/json", body: "this is not json" }));
  await open(page, PASS, "schematic");
  await expect(page.locator(".sch-viewer svg.viewer-svg-schematic")).toBeAttached({ timeout: 30_000 });
  await page.waitForTimeout(800);
  await expect(page.locator(".sch-search")).toHaveCount(0);
  await expect(page.locator(".sch-hl")).toHaveCount(0);
  await page.mouse.move(700, 500);
  await page.mouse.wheel(0, -300);
  await expect(page.getByTestId("sch-chip")).toHaveCount(0);
});

test("pcb: the layers are drawn, tracks first (pours off), the layer panel works", async ({ page }) => {
  needs(...PCB_SVGS);
  await open(page, PASS, "pcb");
  const layers = page.locator(".pcb-layer");
  await expect(layers).toHaveCount(5, { timeout: 30_000 });
  for (const id of ["fcu", "bcu", "fsilk", "bsilk", "edge"]) await expect(page.locator(`.pcb-layer[data-layer="${id}"] svg`)).toBeAttached();
  await expect(page.locator(".pcb-layers")).toHaveAttribute("data-pours", "off");
  await expect(page.getByLabel("Copper pours")).not.toBeChecked();
  await page.getByRole("button", { name: "Top", exact: true }).click();
  await expect(layers).toHaveCount(3);
  await page.getByRole("button", { name: "Flip board" }).click();
  await expect(page.locator(".pcb-layers")).toHaveAttribute("data-view", "bottom");
  await expect(page.locator(".viewer-fig")).toContainText(/tube_preamp/i);
});

test("bom: every column is visible at 1440 px and the totals match the board", async ({ page }) => {
  needs("bom.csv");
  await open(page, PASS, "bom");
  const rows = page.locator(".bom-table tbody tr");
  await expect(rows.first()).toBeVisible({ timeout: 30_000 });
  expect(await rows.count()).toBeGreaterThan(60);
  const scroll = (await page.locator(".bom-scroll").boundingBox())!;
  for (const name of ["Comment", "Designator", "Footprint", "MPN", "LCSC", "Qty", "Unit USD", "Ext."]) {
    const th = page.getByRole("columnheader", { name: new RegExp(name, "i") });
    await expect(th).toBeVisible();
    const box = (await th.boundingBox())!;
    expect(box.x + box.width, `${name} inside the table area`).toBeLessThanOrEqual(scroll.x + scroll.width + 1);
  }
  expect(await page.evaluate(() => { const s = document.querySelector(".bom-scroll")!; return s.scrollWidth <= s.clientWidth + 1; })).toBe(true);
  await expect(page.locator(".bom-stats")).toContainText("211");
  await expect(page.locator(".bom-stats")).toContainText("309.29");
  await page.getByLabel("Filter parts").fill("12AX7");
  await expect(rows).toHaveCount(1);
});

test("3d: the canvas draws the board and a selection shows value and part number", async ({ page }) => {
  needs("board.glb", "bom.csv");
  await page.emulateMedia({ reducedMotion: "reduce" }); // no intro turn: the camera is at the isometric view at once
  await open(page, PASS, "3d");
  await expect(page.locator(".three-stage")).toHaveAttribute("data-state", "ready", { timeout: 60_000 });
  const canvas = page.locator(".three-stage canvas");
  await expect(canvas).toBeVisible();
  expect(await canvas.evaluate((c: HTMLCanvasElement) => c.width * c.height)).toBeGreaterThan(10_000);
  await expect(page.locator(".three-dims")).toContainText("202 parts");
  await page.waitForTimeout(1000);
  const box = (await canvas.boundingBox())!;
  // the 10000u reservoir capacitor is the biggest blue can in the isometric view
  await page.mouse.click(box.x + box.width * 0.51, box.y + box.height * 0.573);
  const chip = page.locator(".three-chip");
  await expect(chip).toContainText("C7", { timeout: 10_000 });
  await expect(chip).toContainText("10000u");
  await expect(chip).toContainText("LGU1J103MELB");
});

test("report, files and log tabs render", async ({ page }) => {
  needs("board.glb");
  await open(page, PASS, "report");
  await expect(page.locator("article.doc")).toContainText("tube_preamp");
  await page.getByRole("tab", { name: "Files" }).click();
  await expect(page.getByRole("cell", { name: "fab/board_glb", exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Log" }).click();
  await expect(page.locator(".log-full")).toBeVisible();
});

test("tabs keep their state while hidden, and the tab list follows the arrow keys", async ({ page }) => {
  needs("bom.csv", ...PCB_SVGS);
  await open(page, PASS, "bom");
  await expect(page.locator(".bom-table tbody tr").first()).toBeVisible({ timeout: 30_000 });
  await page.getByLabel("Filter parts").fill("wima");
  const filtered = await page.locator(".bom-table tbody tr").count();
  await page.getByRole("tab", { name: "PCB" }).click();
  await expect(page.locator(".pcb-layer")).toHaveCount(5, { timeout: 30_000 });
  await page.getByLabel("Copper pours").check();
  await page.getByRole("tab", { name: "BOM" }).click();
  await expect(page.getByLabel("Filter parts")).toHaveValue("wima");
  expect(await page.locator(".bom-table tbody tr").count()).toBe(filtered);
  await page.getByRole("tab", { name: "PCB" }).click();
  await expect(page.getByLabel("Copper pours")).toBeChecked();

  await page.getByRole("tab", { name: "PCB" }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "3D" })).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("End");
  await expect(page.getByRole("tab", { name: "Log" })).toBeFocused();
  await page.keyboard.press("Home");
  await expect(page.getByRole("tab", { name: "Overview" })).toHaveAttribute("aria-selected", "true");
  // a hidden tab panel is not exposed
  await expect(page.locator('[role="tabpanel"]:not([hidden])')).toHaveCount(1);
});

test("the running run and the failed run render their canvas", async ({ page }) => {
  await open(page, LIVE);
  await expect(page.getByTestId("run-status").first()).toBeVisible();
  await page.getByRole("tab", { name: "PCB" }).click();
  await expect(page.locator(".canvas-empty")).toContainText(/stage/i);
  await open(page, FAIL, "schematic");
  await expect(page.locator(".canvas-empty")).toBeVisible();
});

test("every icon-only control has an accessible name", async ({ page }) => {
  needs("sch.svg", "bom.csv", "board.glb", ...PCB_SVGS);
  for (const tab of ["schematic", "pcb", "3d", "bom"]) {
    await open(page, PASS, tab);
    await page.waitForTimeout(tab === "3d" ? 6000 : 1500);
    const nameless = await page.evaluate(() =>
      Array.from(document.querySelectorAll("button, a[href], input, select, textarea, [role=button], [role=tab]"))
        .filter((el) => !(el as HTMLElement).closest("[hidden]"))
        .filter((el) => {
          const label = el.getAttribute("aria-label") || el.getAttribute("aria-labelledby") || el.getAttribute("title") || "";
          const labelled = (el as HTMLInputElement).labels?.length ? true : false;
          return !(el.textContent ?? "").trim() && !label && !labelled;
        })
        .map((el) => el.outerHTML.slice(0, 120)),
    );
    expect(nameless, `${tab}: controls without a name`).toEqual([]);
  }
});

test("without the generated files the viewers say so and point to npm run demo:assets", async ({ page }) => {
  test.skip(has("sch.svg", "bom.csv", "board.glb", ...PCB_SVGS), "all demo assets are present");
  const tabs: [string, string[]][] = [["schematic", ["sch.svg"]], ["pcb", PCB_SVGS], ["3d", ["board.glb"]], ["bom", ["bom.csv"]]];
  for (const [tab, files] of tabs) {
    if (has(...files)) continue;
    await open(page, PASS, tab);
    const empty = page.locator(".canvas-empty");
    await expect(empty, `${tab}: the empty state`).toBeVisible({ timeout: 15_000 });
    await expect(empty).toContainText("npm run demo:assets");
  }
  await open(page, PASS, "report");
  await expect(page.locator("article.doc")).toContainText("tube_preamp");
});
