import { Component, Suspense, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import type { Run } from "../api/api";
import { IconPanelLeft } from "../components/icons";
import { ViewerError, ViewerLoading } from "./CanvasStates";
import { TABS, type TabContext, type TabDef } from "./tabs";
import type { TabId } from "./types";

export interface CanvasProps {
  tab: TabId;
  onTab: (t: TabId) => void;
  ctx: TabContext;
  /** The rail is collapsed: show a button that brings it back. */
  railCollapsed: boolean;
  onShowRail: () => void;
}

const panelId = (id: string) => `panel-${id}`;

/** A chunk that fails to load (offline, a new deploy removed the old file) must not take the page down. */
class ChunkBoundary extends Component<{ fig: string; what: string; children: ReactNode }, { error: unknown }> {
  state = { error: null as unknown };
  static getDerivedStateFromError(error: unknown) {
    return { error: error ?? new Error("failed to load") };
  }
  render() {
    if (this.state.error === null) return this.props.children;
    // a rejected import stays rejected for this page load, so retrying means loading the page again
    return <ViewerError fig={this.props.fig} what={this.props.what} error={this.state.error} onRetry={() => window.location.reload()} />;
  }
}

/** A tab body; the lazy viewers show a skeleton of their own caption until their chunk has arrived. */
function TabBody({ def, ctx }: { def: TabDef; ctx: TabContext }) {
  if (!def.loading) return <>{def.render(ctx)}</>;
  const { fig, what } = def.loading;
  return (
    <ChunkBoundary fig={fig} what={what}>
      <Suspense fallback={<ViewerLoading fig={fig} what={what} label={`Loading the ${what}`} />}>{def.render(ctx)}</Suspense>
    </ChunkBoundary>
  );
}

/**
 * The right pane: a tab bar and the selected tab. While the run is running an accent frame circles the canvas.
 *
 * The viewers (`keepAlive` in tabs.ts) stay mounted, hidden, once they have been opened: zoom and pan, the 3D camera, the
 * layer choice and the BOM filter survive a switch to another tab. A hidden viewer costs no frames (the 3D scene pauses
 * when it is not visible, the pan and zoom view only paints on input). The other tabs mount fresh each time.
 */
export function Canvas({ tab, onTab, ctx, railCollapsed, onShowRail }: CanvasProps) {
  const run: Run = ctx.run;
  const list = useRef<HTMLDivElement>(null);
  const [kept, setKept] = useState<ReadonlySet<string>>(() => new Set());
  // derived during render, so that the tab is mounted on its first visit and not one render later
  if (!kept.has(tab) && TABS.find((t) => t.id === tab)?.keepAlive) setKept(new Set([...kept, tab]));

  function onKey(e: KeyboardEvent<HTMLDivElement>) {
    // the focused tab, not the selected one: two quick key presses must not both start from the old selection
    const from = (e.target as HTMLElement).closest<HTMLElement>("[role=tab]")?.id.replace(/^tab-/, "") ?? tab;
    const i = TABS.findIndex((t) => t.id === from);
    const to = e.key === "ArrowRight" ? i + 1 : e.key === "ArrowLeft" ? i - 1 : e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1 : null;
    if (to === null) return;
    e.preventDefault();
    const next = TABS[(to + TABS.length) % TABS.length];
    onTab(next.id);
    list.current?.querySelector<HTMLElement>(`#tab-${next.id}`)?.focus();
  }

  const shown = TABS.filter((t) => t.id === tab || (t.keepAlive && kept.has(t.id)));
  return (
    <section className={`canvas${run.status === "running" ? " working" : ""}`} aria-label="Canvas" data-working={run.status === "running"}>
      <div className="canvas-bar">
        {railCollapsed && (
          <button className="ghost icon-btn" type="button" aria-label="Show conversation" title="Show conversation" onClick={onShowRail}>
            <IconPanelLeft />
          </button>
        )}
        <div className="tabs" role="tablist" aria-label="Canvas views" ref={list} onKeyDown={onKey}>
          {TABS.map((t) => {
            const selected = t.id === tab;
            return (
              <button
                key={t.id}
                id={`tab-${t.id}`}
                role="tab"
                type="button"
                className="tab"
                aria-selected={selected}
                aria-controls={shown.some((s) => s.id === t.id) ? panelId(t.id) : undefined}
                tabIndex={selected ? 0 : -1}
                onClick={() => onTab(t.id)}
              >
                {t.icon}
                {t.label}
                {t.live(run) && <span className="dot live tab-live" role="img" aria-label="running" />}
              </button>
            );
          })}
        </div>
      </div>
      {shown.map((t) => (
        <div key={t.id} className="canvas-panel" id={panelId(t.id)} role="tabpanel" aria-labelledby={`tab-${t.id}`} tabIndex={-1} hidden={t.id !== tab}>
          <TabBody def={t} ctx={ctx} />
        </div>
      ))}
    </section>
  );
}
