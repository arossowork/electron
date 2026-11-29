// Turns an SVG exported by `kicad-cli` into a DOM node that is safe to inline under the production CSP
// (`style-src 'self'`: no inline `style` attributes, no <style> elements):
//   1. parse with DOMParser (an XML document: nothing runs). Under that CSP even a detached parsed document reports a
//      violation for every `style="..."` it sees, so the attribute is renamed to `data-hw-style` in the text first,
//   2. sanitize in place with DOMPurify (SVG profile; no script, foreignObject, style, links, images, event handlers),
//   3. turn every inline `style="a:b;..."` into presentation attributes. Known colours become CSS classes whose rules
//      read custom properties (`.sch-s-wire { stroke: var(--sch-wire) }`), so the theme toggle recolours the drawing
//      without parsing it again; unknown colours stay as attributes.

import DOMPurify from "dompurify";

const SVG_NS = "http://www.w3.org/2000/svg";

/** Style properties that become attributes. Anything else in a `style` is dropped. */
export const STYLE_PROPS = new Set([
  "fill",
  "fill-opacity",
  "fill-rule",
  "stroke",
  "stroke-width",
  "stroke-opacity",
  "stroke-linecap",
  "stroke-linejoin",
  "stroke-dasharray",
  "stroke-miterlimit",
  "opacity",
  "font-size",
  "font-family",
  "font-weight",
  "font-style",
  "text-anchor",
  "dominant-baseline",
]);

/** `a: b; c: d` to pairs. Splits on `;` outside parentheses and on the first `:`. */
export function parseStyle(style: string): Array<[string, string]> {
  const out: Array<[string, string]> = [];
  let depth = 0;
  let start = 0;
  const flush = (end: number) => {
    const decl = style.slice(start, end);
    const i = decl.indexOf(":");
    if (i > 0) {
      const prop = decl.slice(0, i).trim().toLowerCase();
      const value = decl.slice(i + 1).replace(/!important\s*$/i, "").trim();
      if (prop && value) out.push([prop, value]);
    }
  };
  for (let i = 0; i < style.length; i++) {
    const c = style[i];
    if (c === "(") depth++;
    else if (c === ")") depth = Math.max(0, depth - 1);
    else if (c === ";" && depth === 0) {
      flush(i);
      start = i + 1;
    }
  }
  flush(style.length);
  return out;
}

/** A value that is safe as an attribute: no external URL, no script, no comment or escape tricks. */
export function safeValue(v: string): boolean {
  if (v.length > 200) return false;
  if (/[<>"\\]|\/\*|expression|javascript:|@import/i.test(v)) return false;
  const urls = v.match(/url\(([^)]*)\)/gi);
  return !urls || urls.every((u) => /^url\(\s*['"]?#[\w-]+['"]?\s*\)$/i.test(u));
}

export type Prop = "fill" | "stroke";
/** Returns a class to add (colour from CSS) or a replacement attribute value; undefined keeps the value as it is. */
export type ColorMapper = (prop: Prop, value: string) => { cls?: string; value?: string } | undefined;

const HEX = /^#([0-9a-f]{6})$/i;

/** Rewrites the `style` attribute of `root` and of every descendant into attributes (and classes via `mapColor`). */
export function convertStyles(root: Element, mapColor?: ColorMapper): number {
  let n = 0;
  const visit = (el: Element) => {
    const style = el.getAttribute(STYLE_ATTR) ?? el.getAttribute("style");
    if (style !== null) {
      el.removeAttribute(STYLE_ATTR);
      el.removeAttribute("style");
      n++;
      for (const [prop, value] of parseStyle(style)) {
        if (!STYLE_PROPS.has(prop) || !safeValue(value)) continue;
        let v = value;
        if ((prop === "fill" || prop === "stroke") && mapColor) {
          const m = mapColor(prop, value);
          if (m?.cls) {
            el.classList.add(m.cls);
            continue;
          }
          if (m?.value !== undefined) v = m.value;
        }
        el.setAttribute(prop, v);
      }
    }
  };
  visit(root);
  // getElementsByTagName("*") is a live list but cheap to walk; querySelectorAll("[style]") would need a snapshot
  const all = root.getElementsByTagName("*");
  for (let i = 0; i < all.length; i++) visit(all[i]);
  return n;
}

// ---- schematic colours (KiCad default theme) -> roles; the palette itself lives in styles/viewers.css ----
export const SCH_ROLES: Record<string, string> = {
  "#f5f4ef": "paper", // background
  "#840000": "body", // symbol outline, power symbols
  "#ffffc2": "fill", // symbol body fill
  "#006464": "text", // reference, value, pin names
  "#a90000": "pin", // pin numbers
  "#009600": "wire", // wires, junctions
  "#008400": "wire",
  "#000084": "bus", // buses, no-connect
  "#0000c2": "note", // notes, graphic lines
  "#0f0f0f": "label", // net labels
  "#000000": "label",
  "#840084": "sheet", // hierarchical sheets
  "#725600": "hier", // hierarchical labels
  "#969696": "frame", // the dashed frame of a group (hwflow draws it in this grey)
};
export const schematicColor: ColorMapper = (prop, value) => {
  const role = SCH_ROLES[value.trim().toLowerCase()];
  return role ? { cls: `sch-${prop === "fill" ? "f" : "s"}-${role}` } : undefined;
};

/**
 * Per-layer PCB SVGs hold one layer in one colour. Everything coloured becomes `currentColor` (the layer colour is
 * a CSS variable on the wrapper). White is how KiCad draws drill holes: it becomes black. Black stays black.
 */
export const layerColor: ColorMapper = (_prop, value) => {
  const v = value.trim().toLowerCase();
  if (v === "none" || v === "transparent") return undefined;
  if (v === "#ffffff" || v === "white") return { value: "#000000" };
  if (v === "#000000" || v === "black") return undefined;
  if (HEX.test(v) || /^rgb/.test(v)) return { value: "currentColor" };
  return undefined;
};

export type SvgMode = "schematic" | "layer" | "plain";

const FORBID_TAGS = ["script", "foreignObject", "style", "a", "image", "use", "animate", "animateMotion", "animateTransform", "set", "iframe", "object", "embed", "link", "feImage"];
const FORBID_ATTR = ["href", "xlink:href", "src"];

/** The attribute that carries the original `style` through the parser (see the header of this file). */
export const STYLE_ATTR = "data-hw-style";

/** `style="..."` to `data-hw-style="..."`, inside tags only (text content is left alone). */
export function hideStyleAttrs(text: string): string {
  return text.replace(/<[A-Za-z][^>]*>/g, (tag) => (/style/i.test(tag) ? tag.replace(/(\s)style(\s*=\s*["'])/gi, `$1${STYLE_ATTR}$2`) : tag));
}

/** Parse and sanitize SVG text in place. Throws when the text is not an SVG document. */
export function sanitizeSvg(text: string): SVGSVGElement {
  const doc = new DOMParser().parseFromString(hideStyleAttrs(text), "image/svg+xml");
  const root = doc.documentElement;
  if (!root || root.localName !== "svg" || doc.getElementsByTagName("parsererror").length) {
    throw new Error("not a valid SVG document");
  }
  // sanitize in place: no serialisation round trip for a 3 MB, 48 000 node tree
  DOMPurify.sanitize(root as unknown as Node, {
    IN_PLACE: true,
    USE_PROFILES: { svg: true },
    FORBID_TAGS,
    FORBID_ATTR,
  });
  // belt and braces on top of DOMPurify: no script or foreign content may survive, on-handlers least of all
  if (root.querySelector("script, foreignObject, style, iframe, object, embed, use, image, a")) throw new Error("unsafe SVG");
  const cleanAttrs = (el: Element) => {
    const attrs = el.attributes;
    for (let j = attrs.length - 1; j >= 0; j--) {
      const attr = attrs[j];
      const name = attr.name.toLowerCase();
      if (
        name.startsWith("on") ||
        name === "href" ||
        name === "xlink:href" ||
        name === "style" ||
        (name !== STYLE_ATTR && /url\s*\(/i.test(attr.value) && !safeValue(attr.value))
      ) {
        el.removeAttribute(attr.name);
      }
    }
  };
  cleanAttrs(root);
  const all = root.getElementsByTagName("*");
  for (let i = 0; i < all.length; i++) cleanAttrs(all[i]);
  return root as unknown as SVGSVGElement;
}

/** A filled polygon this long is a copper pour (zone fill), not a pad: pads are a few dozen coordinates. */
export const POUR_MIN_D = 1200;

/** Tags the zone fills of a copper layer with `pour`, so the viewer can dim or hide them and let the tracks stand out. */
export function markPours(svg: Element): number {
  let n = 0;
  for (const p of Array.from(svg.querySelectorAll('path[fill-rule="evenodd"]'))) {
    if ((p.getAttribute("d")?.length ?? 0) >= POUR_MIN_D && p.getAttribute("stroke") !== "currentColor") {
      p.classList.add("pour");
      n++;
    }
  }
  return n;
}

export interface Bounds {
  x: number;
  y: number;
  w: number;
  h: number;
}

const NUM = "(-?\\d+(?:\\.\\d+)?)";
const RECT_RE = new RegExp(`<rect\\s+x="${NUM}"\\s+y="${NUM}"\\s+width="${NUM}"\\s+height="${NUM}"`, "g");
const CIRCLE_RE = new RegExp(`<circle\\s+cx="${NUM}"\\s+cy="${NUM}"\\s+r="${NUM}"`, "g");
const PATH_RE = /\sd="([^"]*)"/g;
const POINT_RE = new RegExp(`[ML]\\s*${NUM}[\\s,]+${NUM}`, "g");

/**
 * The box that holds the drawing, in user units (mm for KiCad), read from the SVG text: rects, circles and the M/L points
 * of paths. A sheet is a page (A1: 841 x 594 mm) with a drawing on a part of it; "fit" shows this box, not the page. A rect
 * as big as the page (a background) does not count. Null when the text has no geometry.
 */
export function svgContentBounds(text: string, page: { w: number; h: number }): Bounds | null {
  let x0 = Infinity;
  let y0 = Infinity;
  let x1 = -Infinity;
  let y1 = -Infinity;
  const add = (x: number, y: number) => {
    if (x < x0) x0 = x;
    if (x > x1) x1 = x;
    if (y < y0) y0 = y;
    if (y > y1) y1 = y;
  };
  for (const m of text.matchAll(RECT_RE)) {
    const [x, y, w, h] = [+m[1], +m[2], +m[3], +m[4]];
    if (w >= page.w * 0.95 && h >= page.h * 0.95) continue;
    add(x, y);
    add(x + w, y + h);
  }
  for (const m of text.matchAll(CIRCLE_RE)) {
    const [x, y, r] = [+m[1], +m[2], +m[3]];
    add(x - r, y - r);
    add(x + r, y + r);
  }
  for (const m of text.matchAll(PATH_RE)) {
    for (const p of m[1].matchAll(POINT_RE)) add(+p[1], +p[2]);
  }
  if (!(x1 > x0 || y1 > y0)) return null;
  const x = Math.max(0, x0);
  const y = Math.max(0, y0);
  return { x, y, w: Math.min(page.w, x1) - x, h: Math.min(page.h, y1) - y };
}

export interface ProcessedSvg {
  svg: SVGSVGElement;
  /** The drawing's own box in user units, for the schematic (see svgContentBounds). */
  bounds: Bounds | null;
  /** viewBox size in user units (KiCad: mm). */
  vbW: number;
  vbH: number;
  /** Name of the exported sheet or board from the SVG title, if any. */
  name: string | null;
}

/** CSS px of one KiCad mm at 100 %: actual size on a 96 dpi screen. */
export const PX_PER_MM = 96 / 25.4;

export function viewBoxOf(svg: Element): { w: number; h: number } | null {
  const vb = svg.getAttribute("viewBox")?.trim().split(/[\s,]+/).map(Number);
  if (vb && vb.length === 4 && vb.every(Number.isFinite) && vb[2] > 0 && vb[3] > 0) return { w: vb[2], h: vb[3] };
  const w = parseFloat(svg.getAttribute("width") ?? "");
  const h = parseFloat(svg.getAttribute("height") ?? "");
  return w > 0 && h > 0 ? { w, h } : null;
}

/** `SVG Image created as tube_preamp.svg date ...` -> `tube_preamp` (a layer suffix like `-F_Cu` is dropped). */
export function sheetName(title: string | null | undefined): string | null {
  const m = title?.match(/created as\s+(.+?)\.svg/i);
  return m ? m[1].replace(/-(F|B|In\d+)_[A-Za-z]+$|-Edge_Cuts$/, "") : null;
}

/** Full pipeline: sanitize, convert styles, size the root in px. The node belongs to the current document. */
export function processSvg(text: string, mode: SvgMode): ProcessedSvg {
  const svg = sanitizeSvg(text);
  const vb = viewBoxOf(svg);
  if (!vb) throw new Error("SVG without size");
  const bounds = mode === "schematic" ? svgContentBounds(text, vb) : null;
  const title = svg.getElementsByTagNameNS(SVG_NS, "title")[0]?.textContent ?? svg.getElementsByTagName("title")[0]?.textContent;
  convertStyles(svg, mode === "schematic" ? schematicColor : mode === "layer" ? layerColor : undefined);
  if (mode === "layer") markPours(svg);
  // title and desc of the root are metadata; the drawing is the only content
  for (const el of Array.from(svg.children)) if (el.localName === "title" || el.localName === "desc") el.remove();
  svg.setAttribute("width", String(vb.w * PX_PER_MM));
  svg.setAttribute("height", String(vb.h * PX_PER_MM));
  svg.setAttribute("focusable", "false");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", `viewer-svg viewer-svg-${mode}`);
  document.adoptNode(svg);
  return { svg, bounds, vbW: vb.w, vbH: vb.h, name: sheetName(title) };
}
