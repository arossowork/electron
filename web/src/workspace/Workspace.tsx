import { useCallback, useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent } from "react";
import { useSearchParams } from "react-router-dom";
import { ErrorBox } from "../components/ui";
import { Canvas } from "./Canvas";
import { Rail } from "./Rail";
import { DEFAULT_TAB, parseTab } from "./tabs";
import type { TabId } from "./types";
import type { RunData } from "./useRunData";

const W_KEY = "hwflow.rail.width";
const C_KEY = "hwflow.rail.collapsed";
export const RAIL_DEFAULT = 380;
export const RAIL_MIN = 280;
export const RAIL_MAX = 640;

export const clampRail = (w: number) => Math.min(RAIL_MAX, Math.max(RAIL_MIN, Math.round(w)));

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}
function write(key: string, v: string): void {
  try {
    localStorage.setItem(key, v);
  } catch {
    /* kept for this session only */
  }
}

/**
 * Full-height two-pane workspace: the rail (resizable, collapsible) and the canvas with its tabs. Below 900 px the two
 * become views you switch between. The selected tab is `?tab=` in the URL.
 */
export function Workspace({ runId, data }: { runId: string; data: RunData }) {
  const { run, questions, chat, artifacts, critical, log, stream } = data;
  const [params, setParams] = useSearchParams();
  const tab = parseTab(params.get("tab"));
  const setTab = useCallback(
    (t: TabId) =>
      setParams(
        (p) => {
          const n = new URLSearchParams(p);
          if (t === DEFAULT_TAB) n.delete("tab");
          else n.set("tab", t);
          return n;
        },
        { replace: true },
      ),
    [setParams],
  );

  const [width, setWidth] = useState(() => clampRail(Number(read(W_KEY)) || RAIL_DEFAULT));
  const [collapsed, setCollapsed] = useState(() => read(C_KEY) === "1");
  const r = run.data;
  const [view, setView] = useState<"rail" | "canvas">("canvas");
  const viewSet = useRef(false);
  useEffect(() => {
    // narrow screens: a design run opens on the conversation, a build run on the canvas (until the person chooses)
    if (r && !viewSet.current) setView(r.kind === "design" ? "rail" : "canvas");
  }, [r]);

  useEffect(() => write(W_KEY, String(width)), [width]);
  useEffect(() => write(C_KEY, collapsed ? "1" : "0"), [collapsed]);

  const drag = useRef<{ x: number; w: number } | null>(null);
  const onDown = (e: PointerEvent<HTMLDivElement>) => {
    drag.current = { x: e.clientX, w: width };
    e.currentTarget.setPointerCapture(e.pointerId);
  };
  const onMove = (e: PointerEvent<HTMLDivElement>) => {
    if (drag.current) setWidth(clampRail(drag.current.w + e.clientX - drag.current.x));
  };
  const onUp = () => {
    drag.current = null;
  };
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 48 : 16;
    if (e.key === "ArrowLeft") setWidth((w) => clampRail(w - step));
    else if (e.key === "ArrowRight") setWidth((w) => clampRail(w + step));
    else if (e.key === "Home") setWidth(RAIL_MIN);
    else if (e.key === "End") setWidth(RAIL_MAX);
    else if (e.key === "Enter") setWidth(RAIL_DEFAULT);
    else return;
    e.preventDefault();
  };

  const pick = (v: "rail" | "canvas") => {
    viewSet.current = true;
    setView(v);
  };

  return (
    <div
      className={`workspace${collapsed ? " collapsed" : ""}`}
      data-view={view}
      style={{ "--rail-w": `${width}px` } as CSSProperties}
    >
      <div className="ws-switch" role="group" aria-label="View">
        <button type="button" aria-pressed={view === "rail"} onClick={() => pick("rail")}>
          Conversation
        </button>
        <button type="button" aria-pressed={view === "canvas"} onClick={() => pick("canvas")}>
          Canvas
        </button>
      </div>
      <ErrorBox error={run.error} />
      <div className="ws-panes">
        <Rail
          runId={runId}
          run={r}
          questions={questions.data ?? []}
          chat={chat.data ?? []}
          critical={critical}
          stream={stream}
          onChat={chat.reload}
          onQuestions={async () => {
            await questions.reload();
            await run.reload();
          }}
          onCollapse={() => setCollapsed(true)}
        />
        {!collapsed && (
          <div
            className="rail-handle"
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize conversation panel"
            aria-valuemin={RAIL_MIN}
            aria-valuemax={RAIL_MAX}
            aria-valuenow={width}
            tabIndex={0}
            onPointerDown={onDown}
            onPointerMove={onMove}
            onPointerUp={onUp}
            onPointerCancel={onUp}
            onKeyDown={onKey}
            onDoubleClick={() => setWidth(RAIL_DEFAULT)}
          />
        )}
        {r ? (
          <Canvas
            key={r.id}
            tab={tab}
            onTab={setTab}
            ctx={{ run: r, artifacts, log, onChanged: run.reload }}
            railCollapsed={collapsed}
            onShowRail={() => setCollapsed(false)}
          />
        ) : (
          <section className="canvas" aria-label="Canvas">
            <p className="muted pad">Loading…</p>
          </section>
        )}
      </div>
    </div>
  );
}
