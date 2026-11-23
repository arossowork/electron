// @vitest-environment jsdom
import { act, useState } from "react";
import { createRoot, type Root } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ConfirmDialog, Crumbs, Dialog, Segmented, fmtAgo, fmtDuration } from "../components/ui";
import { annotateReport } from "./EvalsPage";
import { nameFromBrief } from "./ProjectsPage";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let root: Root | undefined;
let host: HTMLElement | undefined;
afterEach(() => {
  act(() => root?.unmount());
  host?.remove();
  root = host = undefined;
});
function mount(el: React.ReactElement) {
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
  act(() => root!.render(el));
}
const key = (k: string, init: KeyboardEventInit = {}) => act(() => void document.dispatchEvent(new KeyboardEvent("keydown", { key: k, bubbles: true, cancelable: true, ...init })));

describe("Dialog", () => {
  function Harness({ onClose }: { onClose: () => void }) {
    const [open, setOpen] = useState(false);
    return (
      <>
        <button id="opener" onClick={() => setOpen(true)}>
          open
        </button>
        {open && (
          <ConfirmDialog title="Sure?" confirm="Do it" onConfirm={() => undefined} onClose={() => (setOpen(false), onClose())}>
            <p>body</p>
          </ConfirmDialog>
        )}
      </>
    );
  }
  it("focuses the first control, traps Tab, closes on Escape and restores focus", () => {
    const onClose = vi.fn();
    mount(<Harness onClose={onClose} />);
    const opener = document.getElementById("opener") as HTMLButtonElement;
    opener.focus();
    act(() => opener.click());
    const dlg = document.querySelector('[role="dialog"]') as HTMLElement;
    expect(dlg.getAttribute("aria-label")).toBe("Sure?");
    const [cancel, ok] = Array.from(dlg.querySelectorAll("button"));
    expect(document.activeElement).toBe(cancel);
    ok.focus();
    key("Tab"); // last control: wraps to the first
    expect(document.activeElement).toBe(cancel);
    key("Tab", { shiftKey: true }); // first control: wraps to the last
    expect(document.activeElement).toBe(ok);
    key("Escape");
    expect(onClose).toHaveBeenCalledTimes(1);
    expect(document.querySelector('[role="dialog"]')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });
  it("closes on a click on the backdrop but not inside the card", () => {
    const onClose = vi.fn();
    mount(
      <Dialog onClose={onClose}>
        <button>inside</button>
      </Dialog>,
    );
    const bg = document.querySelector(".dialog-bg") as HTMLElement;
    act(() => void bg.querySelector("button")!.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })));
    expect(onClose).not.toHaveBeenCalled();
    act(() => void bg.dispatchEvent(new MouseEvent("mousedown", { bubbles: true })));
    expect(onClose).toHaveBeenCalledTimes(1);
  });
});

describe("Segmented", () => {
  it("is a radio group that reports the chosen value", () => {
    const seen: string[] = [];
    mount(<Segmented label="Kind" value="build" options={[{ value: "build", label: "Build" }, { value: "design", label: "Design" }]} onChange={(v) => seen.push(v)} />);
    const group = document.querySelector('[role="radiogroup"]')!;
    expect(group.getAttribute("aria-label")).toBe("Kind");
    const radios = Array.from(group.querySelectorAll<HTMLInputElement>("input[type=radio]"));
    expect(radios.map((r) => r.checked)).toEqual([true, false]);
    act(() => radios[1].click());
    expect(seen).toEqual(["design"]);
  });
});

describe("Crumbs", () => {
  it("links the parents and marks the current page", () => {
    mount(
      <MemoryRouter>
        <Crumbs items={[{ to: "/projects", label: "Projects" }, { label: "Board" }]} />
      </MemoryRouter>,
    );
    expect(document.querySelector("a")!.getAttribute("href")).toBe("/projects");
    expect(document.querySelector('[aria-current="page"]')!.textContent).toBe("Board");
  });
});

describe("report annotation", () => {
  it("colours deltas by sign and marks numbers", () => {
    const html = annotateReport(
      "<table><tr><td>a</td><td>+1.5 IMPROVED</td><td>-3.0 REGRESSION</td><td>+0.0 same</td><td>$27.94</td><td>x</td></tr></table>",
    );
    const cells = Array.from(new DOMParser().parseFromString(html, "text/html").querySelectorAll("td"));
    expect(cells.map((c) => c.className)).toEqual(["", "num delta-pos", "num delta-neg", "", "num", ""]);
  });
});

describe("helpers", () => {
  it("derives a project name from a brief", () => {
    expect(nameFromBrief("  a battery-powered desk thermostat with a BLE report. ")).toBe("A battery-powered desk thermostat with a");
    expect(nameFromBrief("")).toBe("");
  });
  it("formats durations and ages", () => {
    expect(fmtDuration("2026-01-01T00:00:00Z", "2026-01-01T00:04:10Z")).toBe("4 min 10 s");
    expect(fmtDuration("2026-01-01T00:00:00Z", "2026-01-01T01:05:00Z")).toBe("1 h 05 min");
    expect(fmtDuration(null, "2026-01-01T00:00:00Z")).toBe("");
    const now = Date.parse("2026-01-10T12:00:00Z");
    expect(fmtAgo("2026-01-10T11:50:00Z", now)).toBe("10 min ago");
    expect(fmtAgo("2026-01-08T12:00:00Z", now)).toBe("2 d ago");
  });
});
