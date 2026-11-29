// Persistence of the user-created demo state in `sessionStorage`, under one versioned key. It holds metadata only:
// projects, design versions (the demo never keeps the bytes of an upload), runs with their progress, chat, questions and
// event log. A broken, foreign or outdated entry is ignored; a storage that throws (private mode, quota) never breaks
// the app, the demo then simply does not survive a reload.

import type { ChatMessage, DesignVersion, Project, Question, Run } from "../api/api";
import type { DemoEvent } from "./hub";

/** Bump when the shape below changes: an entry of another version is dropped. */
export const STORE_KEY = "hwflow-demo/v1";

/** Where a scripted run stood: the script is rebuilt and resumed after `cursor` steps. */
export interface StoredSim {
  kind: "design" | "build";
  brief: string;
  cursor: number;
  /** When the last step ran (ms since epoch): the next one is due `delayMs` after it. */
  lastAt: number;
  /** When the open question falls back to the recommended options (ms since epoch). */
  deadline?: number;
}
export interface StoredRun {
  run: Run;
  chat: ChatMessage[];
  questions: Question[];
  events: DemoEvent[];
  sim?: StoredSim;
}
export interface Snapshot {
  v: 1;
  projects: Project[];
  versions: DesignVersion[];
  runs: StoredRun[];
}

export type Store = Pick<Storage, "getItem" | "setItem" | "removeItem">;

/** `sessionStorage` when the browser lets us touch it. */
export function browserStore(): Store | undefined {
  try {
    return typeof sessionStorage === "undefined" ? undefined : sessionStorage;
  } catch {
    return undefined;
  }
}

const isObj = (x: unknown): x is Record<string, unknown> => typeof x === "object" && x !== null;

function valid(x: unknown): x is Snapshot {
  if (!isObj(x) || x.v !== 1 || !Array.isArray(x.projects) || !Array.isArray(x.versions) || !Array.isArray(x.runs)) return false;
  return x.runs.every(
    (r) => isObj(r) && isObj(r.run) && typeof r.run.id === "string" && Array.isArray(r.chat) && Array.isArray(r.questions) && Array.isArray(r.events) && Array.isArray((r.run as { stages?: unknown }).stages),
  );
}

export function readSnapshot(store: Store): Snapshot | undefined {
  try {
    const raw = store.getItem(STORE_KEY);
    if (!raw) return undefined;
    const snap: unknown = JSON.parse(raw);
    if (valid(snap)) return snap;
    store.removeItem(STORE_KEY);
  } catch {
    /* unreadable: start from the fixtures */
  }
  return undefined;
}

export function writeSnapshot(store: Store, snap: Snapshot): void {
  try {
    store.setItem(STORE_KEY, JSON.stringify(snap));
  } catch {
    /* quota or a locked-down browser: the state stays in memory */
  }
}

export function clearSnapshot(store: Store): void {
  try {
    store.removeItem(STORE_KEY);
  } catch {
    /* nothing to clear */
  }
}
