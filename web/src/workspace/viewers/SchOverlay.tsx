import { memo } from "react";
import { mmToSvg, type ViewBox } from "./overlay";
import type { Highlight } from "./netmap";

/**
 * The net highlight, drawn over the schematic in the `.sch-overlay` layer. One SVG in schematic mm (its viewBox is the
 * sheet's), so it pans and zooms with the drawing and is never a restyle of the 48 000 paths below. A veil of paper
 * colour dims the drawing (with a hole over each part on the net); the net's wires, pins, labels and power symbols are drawn on top in the accent colour. Stroke
 * widths are screen pixels (`vector-effect: non-scaling-stroke`, widths in viewers.css), so the glow looks the same at
 * every zoom. Pin dots are zero-length lines with round caps for the same reason.
 */
export const SchOverlay = memo(function SchOverlay({ vb, size, highlight }: { vb: ViewBox; size: { w: number; h: number }; highlight: Highlight | null }) {
  const pt = (x: number, y: number) => {
    const p = mmToSvg(x, y, vb);
    return `${p.x.toFixed(3)} ${p.y.toFixed(3)}`;
  };
  const veil = highlight
    ? `M0 0H${size.w}V${size.h}H0Z` +
      highlight.holes
        .map((h) => {
          const a = mmToSvg(h[0], h[1], vb);
          return `M${a.x.toFixed(3)} ${a.y.toFixed(3)}h${(h[2] - h[0]).toFixed(3)}v${(h[3] - h[1]).toFixed(3)}h${(h[0] - h[2]).toFixed(3)}Z`;
        })
        .join("")
    : "";
  const lines = highlight?.segments.map((s) => `M${pt(s[0], s[1])}L${pt(s[2], s[3])}`).join("") ?? "";
  const dots = highlight?.pins.filter((p) => !p.hot).map((p) => `M${pt(p.x, p.y)}h0`).join("") ?? "";
  const hot = highlight?.pins.filter((p) => p.hot).map((p) => `M${pt(p.x, p.y)}h0`).join("") ?? "";
  return (
    <svg className="sch-hl" data-active={highlight ? "" : undefined} viewBox={`0 0 ${size.w} ${size.h}`} width="100%" height="100%" aria-hidden="true" focusable="false">
      {highlight && (
        <>
          <path className="sch-hl-veil" d={veil} fillRule="evenodd" />
          {highlight.boxes.map((b, i) => {
            const a = mmToSvg(b[0], b[1], vb);
            return <rect key={i} className="sch-hl-box" x={a.x} y={a.y} width={b[2] - b[0]} height={b[3] - b[1]} vectorEffect="non-scaling-stroke" />;
          })}
          {lines && <path className="sch-hl-glow" d={lines} vectorEffect="non-scaling-stroke" />}
          {lines && <path className="sch-hl-core" d={lines} vectorEffect="non-scaling-stroke" />}
          {dots && <path className="sch-hl-pin-glow" d={dots} vectorEffect="non-scaling-stroke" />}
          {dots && <path className="sch-hl-pin" d={dots} vectorEffect="non-scaling-stroke" />}
          {hot && <path className="sch-hl-hot-glow" d={hot} vectorEffect="non-scaling-stroke" />}
          {hot && <path className="sch-hl-hot" d={hot} vectorEffect="non-scaling-stroke" />}
        </>
      )}
    </svg>
  );
});
