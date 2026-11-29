import { Link } from "react-router-dom";
import { TERMINAL_RUN, type ChatMessage, type Question, type Run } from "../api/api";
import type { StreamState } from "../api/sse";
import { IconChevronLeft, IconPanelLeft } from "../components/icons";
import { Badge } from "../components/ui";
import { ChatThread, Composer, DefaultedQuestions, QuestionCard } from "./Conversation";
import { StageTimeline } from "./StageTimeline";
import { useEffect, useRef } from "react";

export interface RailProps {
  runId: string;
  run?: Run;
  questions: Question[];
  chat: ChatMessage[];
  critical: Set<string>;
  stream: { state: StreamState; info?: string };
  onChat: () => Promise<void>;
  onQuestions: () => Promise<void>;
  onCollapse: () => void;
}

/** The left pane: run title and status, the conversation (design runs) or the stage timeline (build runs), the composer. */
export function Rail({ runId, run, questions, chat, critical, stream, onChat, onQuestions, onCollapse }: RailProps) {
  const done = !!run && TERMINAL_RUN.has(run.status);
  const open = questions.filter((q) => q.status === "open");
  const isDesign = run?.kind === "design";
  const scroller = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [chat.length, open.length]);

  return (
    <aside className="rail" aria-label="Conversation">
      <header className="rail-head">
        {run && (
          <Link className="icon-btn btn ghost" to={`/projects/${run.project_id}`} aria-label="Back to project" title="Back to project">
            <IconChevronLeft />
          </Link>
        )}
        <div className="rail-title">
          <h1>
            {run ? `${run.kind === "design" ? "Design" : run.kind === "build" ? "Build" : "Eval"} run` : "Run"} <code>{runId.slice(0, 8)}</code>
          </h1>
          <div className="rail-sub">
            {run && (
              <span data-testid="run-status" className="row">
                <Badge value={run.status} />
                <Badge value={run.verdict} />
              </span>
            )}
            {!done && (
              <span className="label" aria-live="polite" data-testid="stream-state">
                {stream.state === "open" ? "live" : stream.state}
                {stream.info ? ` (${stream.info})` : ""}
              </span>
            )}
          </div>
        </div>
        <button className="ghost icon-btn" type="button" aria-label="Hide conversation" title="Hide conversation" onClick={onCollapse}>
          <IconPanelLeft />
        </button>
      </header>

      <div className="rail-body" ref={scroller}>
        {!run ? (
          <p className="muted">Loading…</p>
        ) : isDesign ? (
          <>
            <ChatThread messages={chat} />
            {open.map((q) => (
              <QuestionCard key={q.id} q={q} waitingCritical={critical.has(q.id)} onAnswered={onQuestions} />
            ))}
            <DefaultedQuestions qs={questions} active={!done} onChanged={onQuestions} />
          </>
        ) : (
          <>
            <div className="build-note">
              <div className="caption">Build run</div>
              <p className="muted">A build runs stage by stage and has no conversation. Open Log or Report on the canvas for details.</p>
            </div>
            <StageTimeline run={run} compact />
            {open.map((q) => (
              <QuestionCard key={q.id} q={q} waitingCritical={critical.has(q.id)} onAnswered={onQuestions} />
            ))}
          </>
        )}
      </div>

      {isDesign && (
        <Composer
          runId={runId}
          enabled={!done}
          reason={done ? "The run has ended: the chat is read-only." : undefined}
          onSent={onChat}
        />
      )}
    </aside>
  );
}
