import { useCallback, useEffect, useId, useRef, useState, type ReactNode } from "react";
import { Link } from "react-router-dom";
import { ApiError } from "../api/client";
import { IconAlert } from "./icons";

export function errText(e: unknown): string {
  if (e instanceof ApiError) return e.detail;
  return e instanceof Error ? e.message : String(e);
}

const TONE: Record<string, string> = {
  succeeded: "ok",
  PASS: "ok",
  pass: "ok",
  completed: "ok",
  failed: "bad",
  FAIL: "bad",
  fail: "bad",
  blocked: "bad",
  error: "bad",
  cancelled: "warn",
  running: "run",
  queued: "",
  waiting: "warn",
  open: "warn",
  skipped: "",
  valid: "ok",
  invalid: "bad",
  revoked: "bad",
  owner: "accent",
  admin: "accent",
  member: "",
};

/** A status as a pill with a dot (`plain`: no dot, for roles and other labels that are not a state). */
export function Badge({ value, plain }: { value: string | null | undefined; plain?: boolean }) {
  if (!value) return null;
  return (
    <span className={`badge ${TONE[value] ?? ""}`}>
      {plain ? null : <span className="dot" aria-hidden="true" />}
      {value}
    </span>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <div className="err" role="alert">
      <IconAlert />
      <span>{errText(error)}</span>
    </div>
  );
}

export function fmtTime(s?: string | null): string {
  if (!s) return "";
  const d = new Date(s);
  return Number.isNaN(d.getTime()) ? s : d.toLocaleString();
}

export function fmtBytes(n: number): string {
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)} KiB`;
  return `${(n / 1048576).toFixed(1)} MiB`;
}

export interface Loaded<T> {
  data: T | undefined;
  error: unknown;
  loading: boolean;
  reload: () => Promise<void>;
}

/** Load once per key and on demand; keeps the previous data while reloading. */
export function useLoad<T>(fn: () => Promise<T>, key: string): Loaded<T> {
  const [data, setData] = useState<T>();
  const [error, setError] = useState<unknown>();
  const [loading, setLoading] = useState(true);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const seq = useRef(0);
  const reload = useCallback(async () => {
    const my = ++seq.current;
    try {
      const v = await fnRef.current();
      if (my === seq.current) {
        setData(v);
        setError(undefined);
      }
    } catch (e) {
      if (my === seq.current) setError(e);
    } finally {
      if (my === seq.current) setLoading(false);
    }
  }, []);
  useEffect(() => {
    setLoading(true);
    void reload();
    return () => {
      seq.current++;
    };
  }, [key, reload]);
  return { data, error, loading, reload };
}

const FOCUSABLE = 'a[href], button:not(:disabled), input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])';

/**
 * A modal dialog: focus moves into it, Tab stays inside, Escape and a click on the backdrop close it, and focus goes
 * back to the element that had it when it opened. Put the least destructive control first in the markup (it gets the
 * initial focus).
 */
export function Dialog({ children, onClose, label }: { children: ReactNode; onClose: () => void; label?: string }) {
  const box = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  useEffect(() => {
    const node = box.current;
    if (!node) return;
    const before = document.activeElement as HTMLElement | null;
    const list = () => Array.from(node.querySelectorAll<HTMLElement>(FOCUSABLE));
    (list()[0] ?? node).focus();
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close.current();
      } else if (e.key === "Tab") {
        const f = list();
        if (!f.length) return e.preventDefault();
        const first = f[0];
        const last = f[f.length - 1];
        const at = document.activeElement;
        if (!node.contains(at)) {
          e.preventDefault();
          first.focus();
        } else if (e.shiftKey && at === first) {
          e.preventDefault();
          last.focus();
        } else if (!e.shiftKey && at === last) {
          e.preventDefault();
          first.focus();
        }
      }
    };
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      if (before && document.contains(before)) before.focus();
    };
  }, []);
  return (
    <div className="dialog-bg" onMouseDown={(e) => e.target === e.currentTarget && onClose()} role="presentation">
      <div className="card" role="dialog" aria-modal="true" aria-label={label} tabIndex={-1} ref={box}>
        {children}
      </div>
    </div>
  );
}

/** A confirmation in a Dialog: Cancel first (initial focus), then the action. */
export function ConfirmDialog({
  title,
  children,
  confirm,
  danger,
  busy,
  onConfirm,
  onClose,
}: {
  title: string;
  children?: ReactNode;
  confirm: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Dialog label={title} onClose={onClose}>
      <h2 className="dialog-title">{title}</h2>
      {children ? <div className="dialog-body">{children}</div> : null}
      <div className="dialog-actions">
        <button type="button" onClick={onClose}>
          Cancel
        </button>
        <button type="button" className={danger ? "danger solid" : "primary"} onClick={onConfirm} disabled={busy}>
          {confirm}
        </button>
      </div>
    </Dialog>
  );
}

/** A grey bar that shimmers; the size comes from CSS variables so it needs no inline layout. */
export function Skeleton({ w, h }: { w?: number | string; h?: number | string }) {
  return <span className="skel" aria-hidden="true" style={{ width: w, height: h }} />;
}

/** Placeholder rows while a list loads. Announces "Loading" once to assistive technology. */
export function SkeletonRows({ rows = 3, label = "Loading" }: { rows?: number; label?: string }) {
  return (
    <div className="skel-rows" role="status" aria-busy="true">
      <span className="sr-only">{label}</span>
      {Array.from({ length: rows }, (_, i) => (
        <div className="skel-row" key={i} aria-hidden="true">
          <Skeleton w={`${38 + ((i * 17) % 30)}%`} h={12} />
          <Skeleton w={64} h={12} />
          <Skeleton w={84} h={12} />
        </div>
      ))}
    </div>
  );
}

export interface SegmentedOption<T extends string> {
  value: T;
  label: string;
  hint?: string;
}

/** A segmented control on native radio inputs: arrow keys, one tab stop, real form semantics. */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
  name,
  disabled,
}: {
  value: T;
  options: SegmentedOption<T>[];
  onChange: (v: T) => void;
  label: string;
  name?: string;
  disabled?: boolean;
}) {
  const auto = useId();
  const group = name ?? auto;
  return (
    <div className="seg" role="radiogroup" aria-label={label}>
      {options.map((o) => (
        <label key={o.value} className={value === o.value ? "on" : ""} title={o.hint}>
          <input type="radio" name={group} value={o.value} checked={value === o.value} disabled={disabled} onChange={() => onChange(o.value)} />
          <span>{o.label}</span>
        </label>
      ))}
    </div>
  );
}

/** Breadcrumb: links resolve against the router basename. The last item is the current page. */
export function Crumbs({ items }: { items: { to?: string; label: string }[] }) {
  return (
    <nav className="crumbs" aria-label="Breadcrumb">
      {items.map((c, i) => (
        <span key={i} className="crumb">
          {c.to ? <Link to={c.to}>{c.label}</Link> : <span aria-current="page">{c.label}</span>}
          {i < items.length - 1 ? <span className="sep" aria-hidden="true">/</span> : null}
        </span>
      ))}
    </nav>
  );
}

/** An empty list: a dot-grid field with an engineering-figure caption, a short headline and an optional action. */
export function EmptyState({ fig, title, children }: { fig: string; title: ReactNode; children?: ReactNode }) {
  return (
    <div className="empty">
      <span className="empty-fig caption">{fig}</span>
      <p className="empty-title display">{title}</p>
      {children ? <div className="empty-body">{children}</div> : null}
    </div>
  );
}

/** "3 min ago", "2 d ago"; older than 30 days: the date. */
export function fmtAgo(s?: string | null, now: number = Date.now()): string {
  if (!s) return "";
  const t = new Date(s).getTime();
  if (Number.isNaN(t)) return s;
  const sec = Math.max(0, Math.round((now - t) / 1000));
  if (sec < 45) return "just now";
  if (sec < 3600) return `${Math.round(sec / 60)} min ago`;
  if (sec < 86400) return `${Math.round(sec / 3600)} h ago`;
  if (sec < 30 * 86400) return `${Math.round(sec / 86400)} d ago`;
  return new Date(t).toLocaleDateString();
}

/** Elapsed time between two timestamps, "12 s", "4 min 10 s", "1 h 05 min"; empty when either is missing. */
export function fmtDuration(from?: string | null, to?: string | null): string {
  if (!from || !to) return "";
  const sec = Math.round((new Date(to).getTime() - new Date(from).getTime()) / 1000);
  if (!Number.isFinite(sec) || sec < 0) return "";
  if (sec < 60) return `${sec} s`;
  if (sec < 3600) return `${Math.floor(sec / 60)} min ${String(sec % 60).padStart(2, "0")} s`;
  return `${Math.floor(sec / 3600)} h ${String(Math.floor((sec % 3600) / 60)).padStart(2, "0")} min`;
}
