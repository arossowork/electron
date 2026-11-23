import type { SseMessage } from "../api/sse";

export const TERMINAL_EVENTS = new Set(["run.completed", "run.failed", "run.cancelled"]);

/** One line of the live log for an event envelope (CloudEvents, ADR 0001 section 5). */
export function eventLine(m: SseMessage): string | null {
  let d: Record<string, unknown> = {};
  try {
    const env = JSON.parse(m.data) as { data?: Record<string, unknown> };
    d = env.data ?? {};
  } catch {
    return null;
  }
  const key = (d.key as string) ?? (d.stage as string) ?? "";
  switch (m.event) {
    case "stage.progress":
      return `${key}: ${String(d.line ?? "")}`;
    case "stage.started":
      return `${key} started`;
    case "stage.completed":
      return `${key} ${String(d.verdict ?? "done")}${d.cached ? " (cached)" : ""}`;
    case "stage.failed":
      return `${key} failed: ${String((d.error as { message?: string } | undefined)?.message ?? "")}`;
    case "question.asked":
      return "waiting for answers";
    case "question.answered":
      return d.overrides_default ? "answer replaced the default; the stage runs again" : "answers received";
    case "question.auto_answered":
      return "no answer in time: the recommended option was used";
    case "question.waiting_critical":
      return "a critical question is still waiting for you";
    default:
      return m.event.startsWith("run.") ? m.event : null;
  }
}
