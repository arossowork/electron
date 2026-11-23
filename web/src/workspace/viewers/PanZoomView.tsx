import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type KeyboardEvent as ReactKeyboardEvent, type ReactNode, type Ref } from "react";
import {
  fitView,
  formatPercent,
  NO_INSETS,
  type Insets,
  limitPan,
  panBy,
  pinchView,
  wheelFactor,
  zoomAt,
  type Size,
  type View,
} from "./panzoom";
import type { Rect } from "./netmap";
import { IconActual, IconExitFullscreen, IconFit, IconFullscreen, IconZoomIn, IconZoomOut } from "../../components/icons";
import "../../styles/viewers.css";

/** What a viewer on top of PanZoomView may ask of it (the schematic's hover and fly-to). */
export interface PanZoomHandle {
  /** The element that gets the pointer events (coordinates are relative to its box). */
  viewport(): HTMLElement | null;
  /** The whole viewer (keyboard events of its controls bubble up to it). */
  root(): HTMLElement | null;
  /** The current view (content px to viewport px). */
  view(): View;
  /** Move to a box of the content, in content px: animated, zoomed to fill the view, never past `maxScale`. */
  flyTo(box: Rect, opts?: { maxScale?: number; pad?: number }): void;
  fit(): void;
}

export interface PanZoomProps {
  /** The handle (see PanZoomHandle). */
  handleRef?: Ref<PanZoomHandle>;
  /** Called with the view after every paint of a gesture or fit (once per animation frame): for a viewer that restyles its
   * overlay by zoom level. Keep it cheap. */
  onView?: (v: View) => void;
  /** The part of the content that "fit" and the first view show (content px); default: the whole content. */
  fitBox?: Rect;
  /** Content box in CSS px at 100 % (here: the SVG at actual size, 96 dpi). */
  width: number;
  height: number;
  /** The drawing. It is laid out in a box of `width` x `height` and transformed as one piece. */
  children: ReactNode;
  /** Engineering caption, top left ("FIG. 01 · SCHEMATIC · name"). */
  caption?: ReactNode;
  /** Extra controls in the toolbar, after the zoom group. */
  actions?: ReactNode;
  /** Overlay panel (the PCB layers), top left under the caption. */
  panel?: ReactNode;
  /** Refit when this changes (a different drawing). */
  resetKey: string;
  /** The content is mirrored left to right (bottom view of a board). */
  flipped?: boolean;
  /** Room the overlays take; "fit" keeps the drawing clear of them. */
  insets?: Partial<Insets>;
  /** Largest scale the fit may reach (a tiny board must not fill the screen at 5000 %). */
  maxFit?: number;
  maxZoom?: number;
  className?: string;
  label: string;
  /** Passed to the content wrapper (the paper or the board backdrop). */
  stageClassName?: string;
}

const PAD = 28;

/** A pan and zoom viewport. One CSS transform on one wrapper; gestures are applied once per animation frame. */
export function PanZoomView({
  handleRef,
  onView,
  fitBox,
  width,
  height,
  children,
  caption,
  actions,
  panel,
  resetKey,
  flipped = false,
  insets,
  maxFit = 4,
  maxZoom = 40,
  className = "",
  label,
  stageClassName = "",
}: PanZoomProps) {
  const rootRef = useRef<HTMLDivElement>(null);
  const vpRef = useRef<HTMLDivElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);
  const readoutRef = useRef<HTMLButtonElement>(null);
  const view = useRef<View>({ scale: 1, x: 0, y: 0 });
  const fitted = useRef(true); // follow the viewport size until the user moves the drawing
  const frame = useRef(0);
  const idle = useRef<ReturnType<typeof setTimeout>>(undefined);
  const content = useRef<Size>({ w: width, h: height });
  content.current = { w: width, h: height };
  const box = useRef<Rect | undefined>(fitBox);
  box.current = fitBox;
  const boxKey = fitBox ? `${fitBox.x},${fitBox.y},${fitBox.w},${fitBox.h}` : "";
  const fly = useRef(0);
  const onViewRef = useRef(onView);
  onViewRef.current = onView;
  const inset = useRef<Insets>(NO_INSETS);
  inset.current = { ...NO_INSETS, ...insets };
  const insetKey = `${inset.current.l},${inset.current.t},${inset.current.r},${inset.current.b}`;
  const [full, setFull] = useState(false);
  const [dragging, setDragging] = useState(false);

  const vpSize = (): Size => {
    const r = vpRef.current?.getBoundingClientRect();
    return { w: r?.width ?? 0, h: r?.height ?? 0 };
  };
  const minScale = (): number => Math.min(fitView(vpSize(), content.current, PAD, maxFit).scale * 0.5, 0.05);

  const paint = useCallback(() => {
    frame.current = 0;
    const v = view.current;
    const s = stageRef.current;
    if (s) s.style.transform = `translate(${v.x.toFixed(2)}px, ${v.y.toFixed(2)}px) scale(${v.scale})`;
    if (readoutRef.current) readoutRef.current.textContent = formatPercent(v.scale);
    onViewRef.current?.(v);
  }, []);

  /** Set the view and schedule one paint. `moving` keeps the layer promoted while gestures run, then drops it so the
   * browser rasterizes the drawing again at the final scale (crisp lines at rest). */
  const commit = useCallback(
    (v: View, user = true) => {
      if (user) cancelAnimationFrame(fly.current); // a gesture ends a fly-to
      view.current = limitPan(v, vpSize(), content.current);
      if (user) fitted.current = false;
      const s = stageRef.current;
      if (s && user) {
        s.classList.add("moving");
        clearTimeout(idle.current);
        idle.current = setTimeout(() => s.classList.remove("moving"), 160);
      }
      if (!frame.current) frame.current = requestAnimationFrame(paint);
    },
    [paint],
  );

  const fit = useCallback(() => {
    cancelAnimationFrame(fly.current);
    fitted.current = true;
    const b = box.current;
    if (b && b.w > 0 && b.h > 0) {
      const v = fitView(vpSize(), { w: b.w, h: b.h }, PAD, maxFit, inset.current);
      view.current = { scale: v.scale, x: v.x - b.x * v.scale, y: v.y - b.y * v.scale };
    } else view.current = fitView(vpSize(), content.current, PAD, maxFit, inset.current);
    stageRef.current?.classList.remove("moving");
    paint();
  }, [maxFit, paint]);

  const flyTo = useCallback(
    (b: Rect, opts?: { maxScale?: number; pad?: number }) => {
      cancelAnimationFrame(fly.current);
      const sz = vpSize();
      if (sz.w <= 0 || sz.h <= 0) return;
      const target = fitView(sz, { w: Math.max(b.w, 1), h: Math.max(b.h, 1) }, opts?.pad ?? 48, Math.min(opts?.maxScale ?? maxZoom, maxZoom), inset.current);
      const from = view.current;
      const cx1 = b.x + b.w / 2;
      const cy1 = b.y + b.h / 2;
      const ax = inset.current.l + (sz.w - inset.current.l - inset.current.r) / 2; // where the target centre goes on screen
      const ay = inset.current.t + (sz.h - inset.current.t - inset.current.b) / 2;
      const cx0 = (sz.w / 2 - from.x) / from.scale; // the content point at the centre now
      const cy0 = (sz.h / 2 - from.y) / from.scale;
      fitted.current = false;
      const reduce = typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;
      const ms = reduce ? 0 : 420;
      const t0 = performance.now();
      const step = (now: number) => {
        const k = ms === 0 ? 1 : Math.min(1, (now - t0) / ms);
        const e = 1 - Math.pow(1 - k, 3);
        const scale = from.scale * Math.pow(target.scale / from.scale, e);
        // the centre moves from (cx0, cy0) at the middle of the view to (cx1, cy1) at the middle of the free area
        const px = sz.w / 2 + (ax - sz.w / 2) * e;
        const py = sz.h / 2 + (ay - sz.h / 2) * e;
        const cx = cx0 + (cx1 - cx0) * e;
        const cy = cy0 + (cy1 - cy0) * e;
        view.current = limitPan({ scale, x: px - cx * scale, y: py - cy * scale }, sz, content.current);
        const s = stageRef.current;
        if (s) {
          s.classList.add("moving");
          clearTimeout(idle.current);
          idle.current = setTimeout(() => s.classList.remove("moving"), 160);
        }
        paint();
        if (k < 1) fly.current = requestAnimationFrame(step);
      };
      fly.current = requestAnimationFrame(step);
    },
    [maxZoom, paint],
  );

  useImperativeHandle(
    handleRef,
    () => ({
      viewport: () => vpRef.current,
      root: () => rootRef.current,
      view: () => view.current,
      flyTo,
      fit,
    }),
    [flyTo, fit],
  );

  const zoomBy = useCallback(
    (factor: number, px?: number, py?: number) => {
      const sz = vpSize();
      commit(zoomAt(view.current, factor, px ?? sz.w / 2, py ?? sz.h / 2, minScale(), maxZoom));
    },
    [commit, maxZoom],
  );

  const actual = useCallback(() => {
    const sz = vpSize();
    const cur = view.current;
    // 100 % around the middle of what is on screen
    const z = zoomAt(cur, 1 / cur.scale, sz.w / 2, sz.h / 2, 0.001, maxZoom);
    commit(z);
  }, [commit, maxZoom]);

  // refit when the drawing changes
  useLayoutEffect(() => {
    fit();
  }, [resetKey, width, height, fit]);
  // the box that "fit" shows changed (a late measurement): follow it only while the user has not moved the drawing
  useLayoutEffect(() => {
    if (fitted.current) fit();
  }, [boxKey, fit]);
  // a panel opened or closed: re-fit only while the user has not moved the drawing
  useLayoutEffect(() => {
    if (fitted.current) fit();
  }, [insetKey, fit]);

  // follow the viewport size while the drawing is still fitted; keep the centre otherwise
  useEffect(() => {
    const vp = vpRef.current;
    if (!vp || typeof ResizeObserver === "undefined") return;
    let last = vpSize();
    const ro = new ResizeObserver(() => {
      const now = vpSize();
      if (now.w <= 0 || now.h <= 0) return;
      if (fitted.current) fit();
      else {
        view.current = panBy(view.current, (now.w - last.w) / 2, (now.h - last.h) / 2);
        paint();
      }
      last = now;
    });
    ro.observe(vp);
    return () => ro.disconnect();
  }, [fit, paint]);

  useEffect(
    () => () => {
      cancelAnimationFrame(frame.current);
      cancelAnimationFrame(fly.current);
      clearTimeout(idle.current);
    },
    [],
  );

  // wheel needs a non-passive listener to stop the page from scrolling
  useEffect(() => {
    const vp = vpRef.current;
    if (!vp) return;
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const r = vp.getBoundingClientRect();
      zoomBy(wheelFactor(e.deltaY, e.deltaMode, e.ctrlKey), e.clientX - r.left, e.clientY - r.top);
    };
    vp.addEventListener("wheel", onWheel, { passive: false });
    return () => vp.removeEventListener("wheel", onWheel);
  }, [zoomBy]);

  // pointers: one pans, two pinch
  const pointers = useRef(new Map<number, { x: number; y: number }>());
  const pinch = useRef<{ cx: number; cy: number; dist: number } | null>(null);
  const tap = useRef({ t: 0, x: 0, y: 0, moved: 0 });

  const local = (e: { clientX: number; clientY: number }) => {
    const r = vpRef.current!.getBoundingClientRect();
    return { x: e.clientX - r.left, y: e.clientY - r.top };
  };
  const pinchState = () => {
    const [a, b] = [...pointers.current.values()];
    return { cx: (a.x + b.x) / 2, cy: (a.y + b.y) / 2, dist: Math.hypot(a.x - b.x, a.y - b.y) };
  };

  const onPointerDown = (e: React.PointerEvent) => {
    if (e.pointerType === "mouse" && e.button !== 0 && e.button !== 1) return;
    vpRef.current?.setPointerCapture(e.pointerId);
    pointers.current.set(e.pointerId, local(e));
    if (pointers.current.size === 1) tap.current.moved = 0;
    else tap.current.moved = 99;
    if (pointers.current.size === 2) pinch.current = pinchState();
    setDragging(true);
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const prev = pointers.current.get(e.pointerId);
    if (!prev) return;
    const p = local(e);
    pointers.current.set(e.pointerId, p);
    if (pointers.current.size >= 2 && pinch.current) {
      const to = pinchState();
      commit(pinchView(view.current, pinch.current, to, minScale(), maxZoom));
      pinch.current = to;
    } else if (pointers.current.size === 1) {
      tap.current.moved += Math.abs(p.x - prev.x) + Math.abs(p.y - prev.y);
      commit(panBy(view.current, p.x - prev.x, p.y - prev.y));
    }
  };
  const onPointerUp = (e: React.PointerEvent) => {
    if (!pointers.current.delete(e.pointerId)) return;
    pinch.current = pointers.current.size >= 2 ? pinchState() : null;
    if (pointers.current.size === 0) setDragging(false);
    // double tap on touch (dblclick does not fire reliably for touch)
    if (e.pointerType === "touch" && e.type === "pointerup" && tap.current.moved < 8) {
      const p = local(e);
      const now = e.timeStamp;
      if (now - tap.current.t < 320 && Math.hypot(p.x - tap.current.x, p.y - tap.current.y) < 30) {
        zoomBy(2.2, p.x, p.y);
        tap.current.t = 0;
      } else tap.current = { t: now, x: p.x, y: p.y, moved: 0 };
    }
  };
  const onDoubleClick = (e: React.MouseEvent) => {
    const p = local(e);
    zoomBy(e.shiftKey ? 1 / 2.2 : 2.2, p.x, p.y);
  };

  const onKeyDown = (e: ReactKeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    const step = e.shiftKey ? 240 : 80;
    switch (e.key) {
      case "+":
      case "=":
        zoomBy(1.25);
        break;
      case "-":
      case "_":
        zoomBy(1 / 1.25);
        break;
      case "0":
        fit();
        break;
      case "1":
        actual();
        break;
      case "ArrowLeft":
        commit(panBy(view.current, step, 0));
        break;
      case "ArrowRight":
        commit(panBy(view.current, -step, 0));
        break;
      case "ArrowUp":
        commit(panBy(view.current, 0, step));
        break;
      case "ArrowDown":
        commit(panBy(view.current, 0, -step));
        break;
      default:
        return;
    }
    e.preventDefault();
  };

  // fullscreen
  useEffect(() => {
    const on = () => setFull(document.fullscreenElement === rootRef.current);
    document.addEventListener("fullscreenchange", on);
    return () => document.removeEventListener("fullscreenchange", on);
  }, []);
  const toggleFull = () => {
    const el = rootRef.current;
    if (!el) return;
    if (document.fullscreenElement) void document.exitFullscreen();
    else if (el.requestFullscreen) void el.requestFullscreen().catch(() => setFull((f) => !f));
    else setFull((f) => !f); // no Fullscreen API: the CSS fallback class covers the page
  };
  useEffect(() => {
    // the viewport changes size without a window resize when it goes fullscreen; the observer handles the refit
    if (!full) return;
    const esc = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !document.fullscreenElement) setFull(false);
    };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [full]);

  return (
    <div ref={rootRef} className={`viewer ${className}${full ? " is-full" : ""}`} data-flipped={flipped || undefined}>
      <div
        ref={vpRef}
        className={`pz-viewport${dragging ? " dragging" : ""}`}
        tabIndex={0}
        role="group"
        aria-roledescription="pan and zoom view"
        aria-label={`${label}. Drag to pan, scroll to zoom, plus and minus keys zoom, zero fits, arrow keys pan.`}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerCancel={onPointerUp}
        onDoubleClick={onDoubleClick}
        onKeyDown={onKeyDown}
      >
        <div ref={stageRef} className={`pz-stage ${stageClassName}`} style={{ width, height }}>
          <div className="pz-flip">{children}</div>
        </div>
      </div>
      {caption && <div className="viewer-fig label">{caption}</div>}
      {panel}
      <div className="viewer-toolbar" role="toolbar" aria-label="View controls">
        <div className="vgroup">
          <button type="button" className="ghost vbtn icon-btn" aria-label="Zoom out" title="Zoom out (-)" onClick={() => zoomBy(1 / 1.25)}>
            <IconZoomOut />
          </button>
          <button ref={readoutRef} type="button" className="ghost vbtn zoom-readout" aria-label="Zoom level, press for actual size" title="Actual size (1)" onClick={actual}>
            100%
          </button>
          <button type="button" className="ghost vbtn icon-btn" aria-label="Zoom in" title="Zoom in (+)" onClick={() => zoomBy(1.25)}>
            <IconZoomIn />
          </button>
        </div>
        <div className="vgroup">
          <button type="button" className="ghost vbtn icon-btn" aria-label="Fit to view" title="Fit to view (0)" onClick={fit}>
            <IconFit />
          </button>
          <button type="button" className="ghost vbtn icon-btn" aria-label="Actual size" title="Actual size (1)" onClick={actual}>
            <IconActual />
          </button>
          <button type="button" className="ghost vbtn icon-btn" aria-label={full ? "Exit full screen" : "Full screen"} aria-pressed={full} title="Full screen" onClick={toggleFull}>
            {full ? <IconExitFullscreen /> : <IconFullscreen />}
          </button>
        </div>
        {actions}
      </div>
    </div>
  );
}
