import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { applyTheme, parsePref, readPref, resolveTheme, THEME_KEY } from "./theme";

// initTheme keeps module state (the OS listener), so each test of it gets a fresh module
const fresh = async () => {
  vi.resetModules();
  return import("./theme");
};

function stubMedia(dark: boolean) {
  const listeners: ((e: unknown) => void)[] = [];
  const mq = { matches: dark, addEventListener: (_: string, l: (e: unknown) => void) => listeners.push(l) };
  vi.stubGlobal("matchMedia", () => mq);
  return {
    flip(next: boolean) {
      mq.matches = next;
      listeners.forEach((l) => l({}));
    },
  };
}

beforeEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset.theme;
});
afterEach(() => vi.unstubAllGlobals());

describe("theme preference", () => {
  it("accepts light, dark and system, anything else is system", () => {
    expect(["light", "dark", "system", "x", null, undefined].map(parsePref)).toEqual(["light", "dark", "system", "system", "system", "system"]);
  });
  it("resolves system by the OS preference and keeps an explicit choice", () => {
    expect(resolveTheme("system", true)).toBe("dark");
    expect(resolveTheme("system", false)).toBe("light");
    expect(resolveTheme("light", true)).toBe("light");
    expect(resolveTheme("dark", false)).toBe("dark");
  });
  it("reads the stored value", () => {
    expect(readPref()).toBe("system");
    localStorage.setItem(THEME_KEY, "dark");
    expect(readPref()).toBe("dark");
  });
});

describe("applying the theme", () => {
  it("sets data-theme on <html> from the stored preference before anything renders", async () => {
    const { initTheme } = await fresh();
    stubMedia(false);
    localStorage.setItem(THEME_KEY, "dark");
    initTheme();
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(document.documentElement.style.colorScheme).toBe("dark");
  });
  it("follows the OS while the preference is system and persists a manual choice", async () => {
    const { initTheme, getPref, setPref } = await fresh();
    const mq = stubMedia(true);
    initTheme();
    expect(getPref()).toBe("system");
    expect(document.documentElement.dataset.theme).toBe("dark");
    mq.flip(false);
    expect(document.documentElement.dataset.theme).toBe("light");
    setPref("dark");
    expect(localStorage.getItem(THEME_KEY)).toBe("dark");
    expect(document.documentElement.dataset.theme).toBe("dark");
    mq.flip(false); // a manual choice ignores the OS
    expect(document.documentElement.dataset.theme).toBe("dark");
    setPref("system");
  });
  it("applyTheme returns what it applied", () => {
    stubMedia(true);
    expect(applyTheme("system")).toBe("dark");
    expect(applyTheme("light")).toBe("light");
    expect(document.documentElement.dataset.theme).toBe("light");
  });
});
