// Theme preference: "light", "dark" or "system" (follow the OS). Stored in localStorage, applied as `data-theme` on
// <html>. `initTheme()` runs in the entry module before React renders (the CSP forbids an inline script).

import { useCallback, useSyncExternalStore } from "react";

export type ThemePref = "light" | "dark" | "system";
export type ResolvedTheme = "light" | "dark";

export const THEME_KEY = "hwflow.theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

export function parsePref(v: string | null | undefined): ThemePref {
  return v === "light" || v === "dark" || v === "system" ? v : "system";
}

export function readPref(): ThemePref {
  try {
    return parsePref(localStorage.getItem(THEME_KEY));
  } catch {
    return "system"; // storage blocked
  }
}

function systemDark(): boolean {
  return typeof matchMedia === "function" && matchMedia(DARK_QUERY).matches;
}

export function resolveTheme(pref: ThemePref, prefersDark: boolean): ResolvedTheme {
  return pref === "system" ? (prefersDark ? "dark" : "light") : pref;
}

/** Write `data-theme` (and the UA colour scheme) on <html>; returns what was applied. */
export function applyTheme(pref: ThemePref, root: HTMLElement = document.documentElement): ResolvedTheme {
  const t = resolveTheme(pref, systemDark());
  root.dataset.theme = t;
  root.style.colorScheme = t;
  return t;
}

const listeners = new Set<() => void>();
let current: ThemePref | null = null;
let watching = false;

export function getPref(): ThemePref {
  return (current ??= readPref());
}

export function setPref(pref: ThemePref): void {
  current = pref;
  try {
    localStorage.setItem(THEME_KEY, pref);
  } catch {
    /* the choice then lasts until reload */
  }
  applyTheme(pref);
  listeners.forEach((l) => l());
}

/** Apply the stored preference now and follow OS changes while the preference is "system". */
export function initTheme(): void {
  current = readPref();
  applyTheme(current);
  if (!watching && typeof matchMedia === "function") {
    watching = true;
    matchMedia(DARK_QUERY).addEventListener("change", () => {
      if (getPref() === "system") {
        applyTheme("system");
        listeners.forEach((l) => l());
      }
    });
  }
}

function subscribe(l: () => void): () => void {
  listeners.add(l);
  return () => listeners.delete(l);
}

export function useTheme(): { pref: ThemePref; resolved: ResolvedTheme; setPref: (p: ThemePref) => void } {
  const pref = useSyncExternalStore(subscribe, getPref, () => "system" as ThemePref);
  const resolved = useSyncExternalStore(
    subscribe,
    () => resolveTheme(getPref(), systemDark()),
    () => "light" as ResolvedTheme,
  );
  return { pref, resolved, setPref: useCallback((p: ThemePref) => setPref(p), []) };
}
