import { useEffect, useRef, useState } from "react";
import { runs, TERMINAL_RUN, type Artifact, type ChatMessage, type Question, type Run } from "../api/api";
import { session } from "../api/client";
import { follow, type StreamState } from "../api/sse";
import { useLoad, type Loaded } from "../components/ui";
import { eventLine, TERMINAL_EVENTS } from "./events";

export interface RunData {
  run: Loaded<Run>;
  questions: Loaded<Question[]>;
  chat: Loaded<ChatMessage[]>;
  artifacts: Artifact[];
  /** Question ids still waiting for a critical answer. */
  critical: Set<string>;
  /** The last 200 lines of the event stream. */
  log: string[];
  stream: { state: StreamState; info?: string };
  /** The run ended (succeeded, failed, cancelled). */
  done: boolean;
}

/**
 * Everything the run workspace shows: the run, its questions and chat, the artifacts once it ended, and the event
 * stream (SSE with reconnect, ADR 0001 section 5) that keeps them fresh. Progress lines go to the log only; any other
 * event reloads the run, the questions and (for chat events) the chat after 250 ms.
 */
export function useRunData(runId: string): RunData {
  const run = useLoad(() => runs.get(runId), `run:${runId}`);
  const questions = useLoad(() => runs.questions(runId), `q:${runId}`);
  const chat = useLoad(() => runs.chat(runId), `chat:${runId}`);
  const done = !!run.data && TERMINAL_RUN.has(run.data.status);
  // also while the run is active: the engine records the viewer files (fab/...) as it goes and announces them with `artifact.created`
  const arts = useLoad(() => runs.artifacts(runId).catch(() => [] as Artifact[]), `arts:${runId}:${done}`);
  const [critical, setCritical] = useState<Set<string>>(new Set());
  const [log, setLog] = useState<string[]>([]);
  const [stream, setStream] = useState<{ state: StreamState; info?: string }>({ state: "connecting" });
  const reloads = useRef({ run: run.reload, q: questions.reload, chat: chat.reload, arts: arts.reload });
  reloads.current = { run: run.reload, q: questions.reload, chat: chat.reload, arts: arts.reload };

  useEffect(() => {
    const ac = new AbortController();
    let t: ReturnType<typeof setTimeout> | undefined;
    let artifactsStale = false;
    let chatStale = false;
    setCritical(new Set());
    setLog([]);
    void follow({
      path: `/runs/${runId}/events`,
      signal: ac.signal,
      getToken: session.accessToken,
      refresh: session.refresh,
      isTerminal: (m) => TERMINAL_EVENTS.has(m.event),
      onState: (s, i) =>
        setStream({ state: s, info: i?.error && s === "reconnecting" ? `${i.error}, retry in ${Math.round(i.delayMs / 1000)}s` : undefined }),
      onMessage: (m) => {
        const l = eventLine(m);
        if (l) setLog((old) => [...old.slice(-199), l]);
        if (m.event === "question.waiting_critical") {
          try {
            const id = (JSON.parse(m.data) as { data?: { question_id?: string } }).data?.question_id;
            if (id) setCritical((old) => new Set(old).add(id));
          } catch {
            /* a malformed event is only a missing highlight */
          }
        }
        if (m.event === "artifact.created") artifactsStale = true;
        if (m.event === "user.message" || m.event === "agent.message") chatStale = true;
        if (m.event !== "stage.progress") {
          clearTimeout(t);
          t = setTimeout(() => {
            void reloads.current.run();
            void reloads.current.q();
            if (chatStale) {
              chatStale = false;
              void reloads.current.chat();
            }
            if (artifactsStale) {
              artifactsStale = false;
              void reloads.current.arts();
            }
          }, 250);
        }
      },
    });
    return () => {
      clearTimeout(t);
      ac.abort();
    };
  }, [runId]);

  return { run, questions, chat, artifacts: arts.data ?? [], critical, log, stream, done };
}
