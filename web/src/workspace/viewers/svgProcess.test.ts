import { describe, expect, it } from "vitest";
import {
  convertStyles,
  hideStyleAttrs,
  layerColor,
  parseStyle,
  processSvg,
  safeValue,
  sanitizeSvg,
  schematicColor,
  sheetName,
  viewBoxOf,
} from "./svgProcess";

const NS = 'xmlns="http://www.w3.org/2000/svg"';
const wrap = (inner: string, attrs = 'viewBox="0 0 100 50" width="100mm" height="50mm"') => `<?xml version="1.0"?><svg ${NS} ${attrs}>${inner}</svg>`;

describe("parseStyle", () => {
  it("splits declarations, trims, lowercases properties and handles line breaks", () => {
    expect(parseStyle("fill:#840000; fill-opacity:1.0000;\nstroke:#840000; stroke-width:0.1524; stroke-linecap:round;fill:none")).toEqual([
      ["fill", "#840000"],
      ["fill-opacity", "1.0000"],
      ["stroke", "#840000"],
      ["stroke-width", "0.1524"],
      ["stroke-linecap", "round"],
      ["fill", "none"],
    ]);
    expect(parseStyle("FILL : red ;; ;stroke:blue !important")).toEqual([
      ["fill", "red"],
      ["stroke", "blue"],
    ]);
  });
  it("keeps semicolons inside parentheses", () => {
    expect(parseStyle("fill:url(data:a;b);stroke:red")).toEqual([
      ["fill", "url(data:a;b)"],
      ["stroke", "red"],
    ]);
  });
});

describe("safeValue", () => {
  it("accepts colours and numbers, local url refs", () => {
    for (const v of ["#840000", "none", "0.1524", "round", "url(#grad)", "rgb(1,2,3)"]) expect(safeValue(v)).toBe(true);
  });
  it("rejects external urls, scripts and escapes", () => {
    for (const v of ["url(http://evil/x.png)", "url(//evil)", "url(data:image/png;base64,AA)", "expression(alert(1))", "red;}</style>", "javascript:alert(1)", "\\75rl(x)"])
      expect(safeValue(v)).toBe(false);
  });
});

describe("convertStyles", () => {
  it("replaces the style attribute with attributes", () => {
    const svg = sanitizeSvg(wrap('<g style="fill:none; stroke:#123456; stroke-width:0.2; stroke-linecap:round;"><path d="M0 0L1 1" style="fill:#abcdef;color:red;position:fixed"/></g>'));
    const n = convertStyles(svg);
    expect(n).toBe(2);
    const g = svg.querySelector("g")!;
    expect(g.hasAttribute("style")).toBe(false);
    expect(g.getAttribute("stroke")).toBe("#123456");
    expect(g.getAttribute("stroke-width")).toBe("0.2");
    expect(g.getAttribute("stroke-linecap")).toBe("round");
    const p = svg.querySelector("path")!;
    expect(p.hasAttribute("style")).toBe(false);
    expect(p.getAttribute("fill")).toBe("#abcdef");
    expect(p.hasAttribute("color")).toBe(false); // not in the allowlist
    expect(p.hasAttribute("position")).toBe(false);
    expect(svg.querySelectorAll("[style]").length).toBe(0);
  });
  it("drops unsafe values", () => {
    const svg = sanitizeSvg(wrap('<path d="M0 0" style="fill:url(http://evil/a);stroke:red"/>'));
    convertStyles(svg);
    const p = svg.querySelector("path")!;
    expect(p.hasAttribute("fill")).toBe(false);
    expect(p.getAttribute("stroke")).toBe("red");
  });
  it("later declarations win (KiCad repeats fill)", () => {
    const svg = sanitizeSvg(wrap('<path d="M0 0" style="fill:none; stroke:red;fill:none"/>'));
    convertStyles(svg);
    expect(svg.querySelector("path")!.getAttribute("fill")).toBe("none");
  });
});

describe("colour remap", () => {
  it("maps the KiCad default schematic colours to classes and leaves unknown ones", () => {
    const svg = sanitizeSvg(wrap('<g style="fill:#F5F4EF; stroke:#840000;"><path d="M0 0" style="fill:none;stroke:#12AB34"/><path d="M1 1" style="fill:#FFFFC2"/></g>'));
    convertStyles(svg, schematicColor);
    const g = svg.querySelector("g")!;
    expect(g.classList.contains("sch-f-paper")).toBe(true);
    expect(g.classList.contains("sch-s-body")).toBe(true);
    expect(g.hasAttribute("stroke")).toBe(false);
    const [a, b] = Array.from(svg.querySelectorAll("path"));
    expect(a.getAttribute("stroke")).toBe("#12AB34"); // unknown stays
    expect(a.getAttribute("fill")).toBe("none");
    expect(b.classList.contains("sch-f-fill")).toBe(true);
  });
  it("layer mode: colours become currentColor, white drill holes black, black and none stay", () => {
    expect(layerColor("fill", "#C83434")).toEqual({ value: "currentColor" });
    expect(layerColor("stroke", "#FFFFFF")).toEqual({ value: "#000000" });
    expect(layerColor("fill", "#000000")).toBeUndefined();
    expect(layerColor("fill", "none")).toBeUndefined();
  });
});

describe("sanitizer", () => {
  it("removes script, foreignObject, style, event handlers and external links", () => {
    const svg = sanitizeSvg(
      wrap(
        '<script>alert(1)</script><foreignObject><div xmlns="http://www.w3.org/1999/xhtml">x</div></foreignObject><style>*{fill:red}</style>' +
          '<a href="https://evil.example"><path id="p" d="M0 0" onclick="alert(1)" onmouseover="x()"/></a>' +
          '<use href="https://evil.example/a.svg#x"/><image href="https://evil.example/a.png"/>' +
          '<g onload="x()"><path d="M1 1" xlink:href="https://evil.example"/></g>',
      ).replace(NS, `${NS} xmlns:xlink="http://www.w3.org/1999/xlink"`),
    );
    const html = new XMLSerializer().serializeToString(svg);
    expect(html).not.toMatch(/script|foreignObject|<style|onclick|onmouseover|onload|evil|<use|<image/i);
    expect(svg.querySelector("path")).not.toBeNull();
  });
  it("strips unsafe attributes on the root svg and external url() presentation attributes", () => {
    const svg = sanitizeSvg(
      `<svg ${NS} viewBox="0 0 100 50" onload="alert(1)" STYLE="fill:red"><path d="M0 0" fill="url(https://evil.example/a#x)" stroke="url(#local)"/></svg>`,
    );
    expect(svg.hasAttribute("onload")).toBe(false);
    expect(svg.hasAttribute("style")).toBe(false);
    const p = svg.querySelector("path")!;
    expect(p.hasAttribute("fill")).toBe(false);
    expect(p.getAttribute("stroke")).toBe("url(#local)");
  });
  it("rejects documents that are not SVG", () => {
    expect(() => sanitizeSvg("<html><body>hi</body></html>")).toThrow();
    expect(() => sanitizeSvg("<svg><g></svg>")).toThrow();
  });
});

describe("processSvg", () => {
  it("returns a sized, class-tagged node with the sheet name", () => {
    const text = `<?xml version="1.0"?><svg ${NS} width="100mm" height="50mm" viewBox="0.0000 0.0000 100.0000 50.0000"><title>SVG Image created as tube_preamp.svg date 2026</title><g style="stroke:#840000;fill:none"><path d="M0 0L5 5"/></g></svg>`;
    const r = processSvg(text, "schematic");
    expect(r.vbW).toBe(100);
    expect(r.name).toBe("tube_preamp");
    expect(parseFloat(r.svg.getAttribute("width")!)).toBeCloseTo(100 * (96 / 25.4));
    expect(r.svg.querySelector("g")!.classList.contains("sch-s-body")).toBe(true);
    expect(r.svg.querySelector("title")).toBeNull();
    expect(r.svg.ownerDocument).toBe(document);
  });
  it("layer mode tags copper pours (long evenodd fills) and not pads", () => {
    const long = "M 0,0 " + "1,1 ".repeat(400) + "Z";
    const text = wrap(
      `<path style="fill:#C83434; stroke:none; fill-rule:evenodd" d="M 0,0 1,1 2,2 Z"/><path style="fill:#C83434; stroke:none; fill-rule:evenodd" d="${long}"/><circle style="fill:#FFFFFF" r="1"/>`,
    );
    const r = processSvg(text, "layer");
    const [pad, pour] = Array.from(r.svg.querySelectorAll("path"));
    expect(pad.classList.contains("pour")).toBe(false);
    expect(pour.classList.contains("pour")).toBe(true);
    expect(pour.getAttribute("fill")).toBe("currentColor");
    expect(r.svg.querySelector("circle")!.getAttribute("fill")).toBe("#000000");
  });
  it("helpers", () => {
    expect(sheetName("SVG Image created as tube_preamp-F_Cu.svg date x")).toBe("tube_preamp");
    expect(sheetName("nothing")).toBeNull();
    expect(viewBoxOf(sanitizeSvg(wrap("", 'width="20" height="10"')))).toEqual({ w: 20, h: 10 });
  });
});

describe("hideStyleAttrs", () => {
  it("renames style attributes so the CSP never sees them, and leaves text and <style> alone", () => {
    const out = hideStyleAttrs('<svg xmlns="x"><g style="fill:red"><text>style="a"</text></g><style>.a{fill:red}</style><path d="M0 0" style = \'stroke:#000\'/></svg>');
    expect(out).toContain('<g data-hw-style="fill:red">');
    expect(out).toContain("<text>style=\"a\"</text>");
    expect(out).toContain("<style>.a{fill:red}</style>");
    expect(out).toContain("data-hw-style = 'stroke:#000'");
    expect(out).not.toMatch(/\sstyle\s*=/);
  });
});
