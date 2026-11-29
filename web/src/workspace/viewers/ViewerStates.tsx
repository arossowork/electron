import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { artifactPath, download, type Artifact, type Run } from "../../api/api";
import { IconChevronDown, IconDownload } from "../../components/icons";
import { errText } from "../../components/ui";
import { CanvasEmpty } from "../CanvasStates";
import type { StageState } from "../stages";
import type { Availability } from "./availability";
import "../../styles/viewers.css";

/** Mounts a prepared (cached) SVG node. The node moves here if it was mounted elsewhere before. */
export function SvgMount({ svg, className }: { svg: SVGSVGElement; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const host = ref.current;
    if (!host) return;
    host.replaceChildren(svg);
    return () => {
      if (svg.parentNode === host) host.removeChild(svg);
    };
  }, [svg]);
  return <div ref={ref} className={className} />;
}

/** The shared empty state of a viewer, with the raw KiCad file offered when it exists. */
export function ViewerEmpty({
  fig,
  title,
  run,
  avail,
  rawLabel,
}: {
  fig: string;
  title: string;
  run: Run;
  avail: Extract<Availability, { kind: "empty" }>;
  rawLabel: string;
}) {
  return (
    <CanvasEmpty fig={fig} title={title} state={avail.state as StageState} message={avail.message}>
      {avail.raw && (
        <div className="canvas-actions">
          <DownloadButton run={run} artifact={avail.raw} filename={rawFilename(avail.raw, rawLabel)}>
            Download {rawLabel}
          </DownloadButton>
        </div>
      )}
    </CanvasEmpty>
  );
}

export function rawFilename(a: Artifact, ext: string): string {
  const base = (a.name.split("/").pop() ?? a.name).replace(/\.[^.]+$/, "");
  return `${base || "design"}${ext.startsWith(".") ? ext : ""}`;
}

/** A button that downloads one artifact through the authenticated fetch; shows the error below it. */
export function DownloadButton({ run, artifact, filename, children }: { run: Run; artifact: Artifact; filename: string; children: ReactNode }) {
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>();
  return (
    <>
      <button
        type="button"
        disabled={busy}
        onClick={async () => {
          setBusy(true);
          setErr(undefined);
          try {
            await download(artifactPath(run.id, artifact.name), filename);
          } catch (e) {
            setErr(e);
          } finally {
            setBusy(false);
          }
        }}
      >
        <IconDownload />
        {children}
      </button>
      {err ? (
        <span className="viewer-inline-err" role="alert">
          {errText(err)}
        </span>
      ) : null}
    </>
  );
}

export interface MenuItem {
  key: string;
  label: string;
  hint?: string;
  /** The artifact to download; items without one are shown disabled. */
  artifact?: Artifact;
  filename: string;
}

/** "Download" menu: lists the formats and saves the chosen one. Closes on outside click and Escape. */
export function DownloadMenu({ run, items, label = "Download" }: { run: Run; items: MenuItem[]; label?: string }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState<string>();
  const [err, setErr] = useState<unknown>();
  const root = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!open) return;
    const away = (e: PointerEvent) => {
      if (!root.current?.contains(e.target as Node)) setOpen(false);
    };
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        root.current?.querySelector<HTMLElement>("button")?.focus();
      }
    };
    document.addEventListener("pointerdown", away);
    document.addEventListener("keydown", esc);
    return () => {
      document.removeEventListener("pointerdown", away);
      document.removeEventListener("keydown", esc);
    };
  }, [open]);

  if (!items.length) return null;
  return (
    <div className="dl-menu" ref={root}>
      <button type="button" className="ghost vbtn" aria-haspopup="menu" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        <IconDownload />
        <span className="vbtn-text">{label}</span>
        <IconChevronDown />
      </button>
      {open && (
        <div className="dl-pop" role="menu" aria-label={label}>
          {items.map((it) => (
            <button
              key={it.key}
              type="button"
              role="menuitem"
              className="ghost dl-item"
              disabled={!it.artifact || busy === it.key}
              title={it.artifact ? undefined : "Not available for this run"}
              onClick={async () => {
                if (!it.artifact) return;
                setBusy(it.key);
                setErr(undefined);
                try {
                  await download(artifactPath(run.id, it.artifact.name), it.filename);
                  setOpen(false);
                } catch (e) {
                  setErr(e);
                } finally {
                  setBusy(undefined);
                }
              }}
            >
              <span>{it.label}</span>
              {it.hint && <span className="dl-hint">{it.hint}</span>}
            </button>
          ))}
          {err ? (
            <div className="viewer-inline-err" role="alert">
              {errText(err)}
            </div>
          ) : null}
        </div>
      )}
    </div>
  );
}

export type { StageState };
