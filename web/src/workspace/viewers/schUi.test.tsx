// @vitest-environment jsdom
import { act, createRef } from "react";
import { createRoot, type Root } from "react-dom/client";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { assetText } from "../../demo/assets";
import { chipOf, highlightOf, NetIndex, parseNetMap, type SearchResult } from "./netmap";
import { SchChip } from "./SchChip";
import { SchOverlay } from "./SchOverlay";
import { SchSearch } from "./SchSearch";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;
// the demo net map is a generated asset (npm run demo:assets): these tests run when it is there
const netsText = assetText("sch_nets.json");
let index: NetIndex;
beforeAll(() => {
  if (netsText) index = new NetIndex(parseNetMap(JSON.parse(netsText))!);
});

let root: Root | null = null;
let host: HTMLElement | null = null;
afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = host = null;
});
function mount(node: React.ReactNode) {
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  act(() => root!.render(node));
  return host;
}
function type(input: HTMLInputElement, value: string) {
  const set = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value")!.set!;
  act(() => {
    set.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
  });
}
const key = (el: Element, k: string) => act(() => void el.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true })));

describe.skipIf(!netsText)("SchSearch", () => {
  it("lists parts and nets, Enter takes the first, arrows move, Escape clears", () => {
    const picked: SearchResult[] = [];
    const ref = createRef<HTMLInputElement>();
    const h = mount(<SchSearch index={index} inputRef={ref} onPick={(r) => picked.push(r)} />);
    const input = h.querySelector("input")!;
    type(input, "r128");
    const rows = [...h.querySelectorAll('[role="option"]')];
    expect(rows[0].textContent).toContain("R128");
    expect(rows[0].textContent).toContain("PART");
    key(input, "Enter");
    expect(picked).toEqual([expect.objectContaining({ kind: "ref", name: "R128" })]);
    expect(h.querySelector('[role="listbox"]')).toBeNull(); // closed after a pick

    type(input, "bass");
    expect([...h.querySelectorAll('[role="option"]')].map((r) => r.textContent)).toEqual(expect.arrayContaining([expect.stringContaining("BASS_W_L")]));
    key(input, "ArrowDown");
    key(input, "Enter");
    expect(picked.at(-1)?.kind).toBe("net");
    expect(picked.at(-1)?.name).not.toBe("");

    type(input, "zzzqq");
    expect(h.textContent).toContain("No part or net matches");
    key(input, "Escape");
    expect(input.value).toBe("");
  });
  it("is a labelled combobox", () => {
    const h = mount(<SchSearch index={index} inputRef={createRef()} onPick={vi.fn()} />);
    expect(h.querySelector('[role="search"] input[role="combobox"]')?.getAttribute("aria-label")).toMatch(/Find a part or a net/);
  });
});

describe.skipIf(!netsText)("SchChip and SchOverlay", () => {
  it("shows the net, the pin and the pin list, and a clear button only when pinned", () => {
    const data = chipOf(index, { kind: "net", net: "BASS_W_L", pin: { ref: "R128", pin: "1" } })!;
    const hover = renderToStaticMarkup(<SchChip data={data} mode="hover" />);
    expect(hover).toContain("BASS_W_L");
    expect(hover).toContain("R128.1, C122.2, C123.1, J11.2");
    expect(hover).not.toContain("Clear selection");
    expect(renderToStaticMarkup(<SchChip data={data} mode="pinned" />)).toContain("Clear selection");
    const gnd = renderToStaticMarkup(<SchChip data={chipOf(index, { kind: "net", net: "GND" })!} mode="hover" />);
    expect(gnd).toContain("+69 more");
  });
  it("draws nothing without a highlight and a veil, wires, pins and boxes with one", () => {
    const vb = { x: 0, y: 0, w: 0, h: 0 };
    const none = renderToStaticMarkup(<SchOverlay vb={vb} size={{ w: 841, h: 594 }} highlight={null} />);
    expect(none).not.toContain("sch-hl-veil");
    const hl = highlightOf(index, { kind: "net", net: "BASS_W_L", pin: { ref: "R128", pin: "1" } });
    const on = renderToStaticMarkup(<SchOverlay vb={vb} size={{ w: 841, h: 594 }} highlight={hl} />);
    for (const c of ["sch-hl-veil", "sch-hl-core", "sch-hl-glow", "sch-hl-pin", "sch-hl-hot", "sch-hl-box"]) expect(on).toContain(c);
    expect(on).toContain("M622.300 124.460h0"); // the hot pin, at its mm position
    expect(on).toContain('viewBox="0 0 841 594"');
  });
});
