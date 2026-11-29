// @vitest-environment jsdom
import { act } from "react";
import { createRoot } from "react-dom/client";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { SseMessage } from "../api/sse";

const getRun = vi.fn(async (id: string) => ({ id, status: "running", kind: "design", stages: [], artifacts: [] }));
const getQuestions = vi.fn(async (_id: string) => []);
const getChat = vi.fn(async (_id: string) => []);
const getArtifacts = vi.fn(async (_id: string) => []);

let onMessage: ((m: SseMessage) => void) | undefined;
const followMock = vi.fn((opts: { onMessage: (m: SseMessage) => void }) => {
  onMessage = opts.onMessage;
  return new Promise<void>(() => {});
});

vi.mock("../api/api", async (orig) => {
  const real = await orig<typeof import("../api/api")>();
  return {
    ...real,
    runs: {
      ...real.runs,
      get: (id: string) => getRun(id),
      questions: (id: string) => getQuestions(id),
      chat: (id: string) => getChat(id),
      artifacts: (id: string) => getArtifacts(id),
    },
  };
});

vi.mock("../api/sse", async (orig) => {
  const real = await orig<typeof import("../api/sse")>();
  return { ...real, follow: (opts: { onMessage: (m: SseMessage) => void }) => followMock(opts) };
});

import { useRunData, type RunData } from "./useRunData";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

let latest: RunData | undefined;
function Harness({ runId }: { runId: string }) {
  latest = useRunData(runId);
  return null;
}

let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

beforeEach(() => {
  vi.useFakeTimers();
  getRun.mockClear();
  getQuestions.mockClear();
  getChat.mockClear();
  getArtifacts.mockClear();
  followMock.mockClear();
  onMessage = undefined;
  latest = undefined;
  host = document.createElement("div");
  document.body.appendChild(host);
  root = createRoot(host);
});

afterEach(() => {
  act(() => root.unmount());
  host.remove();
  vi.useRealTimers();
});

describe("useRunData", () => {
  it("reloads chat when agent.message is followed within 250ms by another event", async () => {
    await act(async () => {
      root.render(<Harness runId="run-1" />);
    });
    const initialChatCalls = getChat.mock.calls.length;
    expect(onMessage).toBeDefined();

    await act(async () => {
      onMessage!({ event: "agent.message", data: JSON.stringify({ data: { text: "done" } }) });
      onMessage!({ event: "run.completed", data: JSON.stringify({ data: { verdict: "PASS" } }) });
      vi.advanceTimersByTime(300);
    });

    expect(getChat.mock.calls.length).toBe(initialChatCalls + 1);
  });

  it("resets critical question ids when switching runs", async () => {
    await act(async () => {
      root.render(<Harness runId="run-1" />);
    });
    await act(async () => {
      onMessage!({ event: "question.waiting_critical", data: JSON.stringify({ data: { question_id: "q-crit" } }) });
    });
    expect(latest?.critical.has("q-crit")).toBe(true);

    await act(async () => {
      root.render(<Harness runId="run-2" />);
    });
    expect(latest?.critical.size).toBe(0);
  });
});
