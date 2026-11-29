// The conversation in the left rail: the chat with the agent, the open question cards (answered inline), the answers
// that were defaulted after a timeout (#54, ADR 0001 7.7) and the composer.
import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { runs, type ChatMessage, type Question, type QuestionItem } from "../api/api";
import { IconArrowUp, IconMark } from "../components/icons";
import { Markdown } from "../components/Markdown";
import { ErrorBox, fmtTime } from "../components/ui";

/** The badge on a question nobody answered in time: the agent's recommended option was used. */
export function DefaultBadge({ q }: { q: Pick<Question, "auto_answered"> }) {
  if (!q.auto_answered) return null;
  return (
    <span className="badge warn" data-testid="default-badge" title="No answer in time: the agent's recommended option was used. You can still replace it.">
      answered by default
    </span>
  );
}

/** Questions that were answered by default, with the answer used and a form to replace it. */
export function DefaultedQuestions({ qs, active, onChanged }: { qs: Question[]; active: boolean; onChanged: () => Promise<void> }) {
  const shown = qs.filter((q) => q.auto_answered);
  if (!shown.length) return null;
  return (
    <section className="qcard" aria-label="Answered by default" data-testid="defaulted">
      <h2>Answered by default</h2>
      <p className="muted">
        Nobody answered in time, so the agent used its recommended option and went on.
        {active ? " Choose another one and the stage that asked, and the stages after it, run again." : ""}
      </p>
      {shown.map((q) => (
        <DefaultedQuestion key={q.id} q={q} active={active} onChanged={onChanged} />
      ))}
    </section>
  );
}

function DefaultedQuestion({ q, active, onChanged }: { q: Question; active: boolean; onChanged: () => Promise<void> }) {
  const items = q.questions as unknown as QuestionItem[];
  const used = (q.answers ?? {}) as Record<string, string>;
  const [vals, setVals] = useState<Record<string, string>>(() => ({ ...used }));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>();
  const changed = items.some((i) => vals[i.id] !== used[i.id]);
  async function submit() {
    setBusy(true);
    setErr(undefined);
    try {
      await runs.answer(q.id, vals);
      await onChanged();
    } catch (x) {
      setErr(x);
    }
    setBusy(false);
  }
  return (
    <div>
      <h3>
        Stage {q.stage} <DefaultBadge q={q} />
      </h3>
      {items.map((i) => (
        <div key={i.id}>
          <label htmlFor={`d-${q.id}-${i.id}`}>{i.text}</label>
          {active && i.options?.length ? (
            <select id={`d-${q.id}-${i.id}`} value={vals[i.id] ?? ""} onChange={(e) => setVals({ ...vals, [i.id]: e.target.value })}>
              {i.options.map((o) => (
                <option key={o}>{o}</option>
              ))}
            </select>
          ) : (
            <p id={`d-${q.id}-${i.id}`}>
              <strong>{used[i.id]}</strong>
            </p>
          )}
        </div>
      ))}
      <ErrorBox error={err} />
      {active && (
        <button className="primary" type="button" onClick={submit} disabled={busy || !changed}>
          Replace the default
        </button>
      )}
    </div>
  );
}

/** An open question of the run, answered inline. */
export function QuestionCard({ q, onAnswered, waitingCritical = false }: { q: Question; onAnswered: () => Promise<void>; waitingCritical?: boolean }) {
  const items = q.questions as unknown as QuestionItem[];
  const [vals, setVals] = useState<Record<string, string>>(() => Object.fromEntries(items.map((i) => [i.id, i.recommended ?? i.default ?? ""])));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>();
  const missing = items.some((i) => !vals[i.id] && i.default === undefined && i.recommended === undefined);
  const anyCritical = items.some((i) => i.critical);
  async function submit() {
    setBusy(true);
    setErr(undefined);
    try {
      const answers = Object.fromEntries(items.filter((i) => vals[i.id] !== "").map((i) => [i.id, vals[i.id]]));
      await runs.answer(q.id, answers);
      await onAnswered();
    } catch (x) {
      setErr(x);
    }
    setBusy(false);
  }
  return (
    <section className={`qcard open${waitingCritical ? " critical" : ""}`} aria-label="Open questions" data-testid="questions">
      <div className="qcard-head">
        <span className="label">Question · stage {q.stage}</span>
        {waitingCritical && (
          <span className="badge bad" data-testid="critical-waiting">
            critical: waiting for you
          </span>
        )}
      </div>
      <h2>The run needs your answers</h2>
      {!anyCritical && <p className="muted">If nobody answers in time, the agent goes on with its recommended option (you can still replace it).</p>}
      {items.map((i) => (
        <div key={i.id}>
          <label htmlFor={`q-${q.id}-${i.id}`}>
            {i.text}
            {i.critical && <span className="badge bad"> critical</span>}
            {i.recommended && <span className="muted"> (recommended: {i.recommended})</span>}
          </label>
          {i.options?.length ? (
            <select id={`q-${q.id}-${i.id}`} value={vals[i.id]} onChange={(e) => setVals({ ...vals, [i.id]: e.target.value })}>
              {i.default === undefined && <option value="">Choose…</option>}
              {i.options.map((o) => (
                <option key={o}>{o}</option>
              ))}
            </select>
          ) : (
            <input id={`q-${q.id}-${i.id}`} value={vals[i.id]} onChange={(e) => setVals({ ...vals, [i.id]: e.target.value })} />
          )}
        </div>
      ))}
      <ErrorBox error={err} />
      <div className="row qcard-actions">
        <button className="primary" type="button" onClick={submit} disabled={busy || missing}>
          Send answers
        </button>
      </div>
    </section>
  );
}

/** The thread: the person's messages (queued until the agent's next turn) and the agent's replies. */
export function ChatThread({ messages }: { messages: ChatMessage[] }) {
  if (!messages.length)
    return (
      <p className="muted chat-empty" data-testid="chat-empty">
        No message yet. The agent reads what you write between its turns.
      </p>
    );
  return (
    <div className="chat" role="log" aria-label="Chat with the agent">
      {messages.map((m) => (
        <div key={m.id} className={`msg ${m.role}`} data-testid={`msg-${m.role}`}>
          <div className="who">
            {m.role === "agent" && <IconMark />}
            <span>
              {m.role === "user" ? "You" : "Agent"}
              {m.stage ? ` (${m.stage})` : ""}
            </span>
            <span className="when">{fmtTime(m.created_at)}</span>
            {m.role === "user" && !m.delivered_at && (
              <span className="badge" data-testid="queued">
                queued
              </span>
            )}
          </div>
          <div className="body">{m.role === "agent" ? <Markdown text={m.body} /> : m.body}</div>
        </div>
      ))}
    </div>
  );
}

export interface ComposerProps {
  runId: string;
  /** False: the box is disabled and `reason` says why. */
  enabled: boolean;
  reason?: string;
  onSent: () => Promise<void>;
}

/** The composer docked at the bottom of the rail. Enter sends, Shift+Enter adds a line. */
export function Composer({ runId, enabled, reason, onSent }: ComposerProps) {
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>();
  const box = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [text]);
  async function send(e?: FormEvent) {
    e?.preventDefault();
    const t = text.trim();
    if (!t || busy || !enabled) return;
    setBusy(true);
    setErr(undefined);
    try {
      await runs.sendChat(runId, t);
      setText("");
      await onSent();
    } catch (x) {
      setErr(x);
    }
    setBusy(false);
  }
  function onKey(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send();
    }
  }
  return (
    <div className="composer-dock" data-testid="chat">
      <ErrorBox error={err} />
      <form className={`composer${enabled ? "" : " disabled"}`} onSubmit={send}>
        <label className="sr-only" htmlFor="chat-text">
          Message
        </label>
        <textarea
          id="chat-text"
          ref={box}
          rows={1}
          maxLength={4000}
          value={text}
          disabled={!enabled}
          onKeyDown={onKey}
          onChange={(e) => setText(e.target.value)}
          placeholder="Message the agent"
        />
        <button className="primary icon-btn send" type="submit" aria-label="Send" title="Send" disabled={!enabled || busy || !text.trim()}>
          <IconArrowUp />
        </button>
      </form>
      <p className="composer-note">{enabled ? "The agent reads it at the end of its current turn. Enter sends, Shift+Enter adds a line." : reason}</p>
    </div>
  );
}
