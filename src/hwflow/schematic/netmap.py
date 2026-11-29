"""The net map: where every pin and symbol of the schematic is, for the web viewer.

Coordinates are millimetres on the sheet, the same system as the `.kicad_sch` and the SVG that `kicad-cli sch export
svg` writes (origin at the top left corner of the page, x to the right, y down).
"""

from __future__ import annotations

import json
from pathlib import Path

from ..core.design import natkey
from .geom import G, mm, text_width, u

SCHEMA = "hwflow.sch_nets/1"
LABEL_H = 1.4  # mm, half the height of a global label box
LABEL_TAIL = 2.4  # mm, the pointed end of a global label beyond its text
POWER_R = 2.6  # mm, reach of a power symbol (arrow, bar and name) round its connection point
_DIR = {0: (1, 0), 90: (0, -1), 180: (-1, 0), 270: (0, 1)}  # label angle -> screen direction of the text


def net_map(built) -> dict:
    """{"schema", "paper": {"name", "width_mm", "height_mm"}, "nets": {net: [{ref, pin, x, y}]}, "symbols": [{ref,
    unit, value, x, y, bbox: [x0, y0, x1, y1]}], "wires": {net: [[x0, y0, x1, y1]]}, "wired": [net], "labels": {net: [[x0, y0, x1, y1]]},
    "powers": {net: [[x0, y0, x1, y1]]}}. `wired` lists the nets that have at least one wire segment; the others are
    drawn with power symbols or labels only. `labels` and `powers` are boxes in mm: a global label (its anchor, its
    text and its pointed end) and a power symbol (its connection point, arrow and name). A multi-unit
    part is one symbol per unit; a pin is listed once, at its first unit."""
    plan, w = built.plan, built.plan.cv
    nets: dict[str, list] = {}
    seen: set = set()
    for part in sorted(plan.parts, key=lambda p: (natkey(p.ref), p.unit)):
        for pin in part.pins:
            if not pin.net or (part.ref, pin.num) in seen:
                continue
            seen.add((part.ref, pin.num))
            x, y = part.tip_u(pin)
            nets.setdefault(pin.net, []).append({"ref": part.ref, "pin": pin.num, "x": mm(x), "y": mm(y)})
    for lst in nets.values():
        lst.sort(key=lambda e: (natkey(e["ref"]), natkey(e["pin"])))
    symbols = []
    for part in sorted(plan.parts, key=lambda p: (natkey(p.ref), p.unit)):
        x0, y0, x1, y1 = part.rect_abs()
        symbols.append({"ref": part.ref, "unit": part.unit, "value": str(part.comp.get("value") or ""),
                        "x": mm(part.gx * G), "y": mm(part.gy * G), "bbox": [mm(x0), mm(y0), mm(x1), mm(y1)]})
    wires: dict[str, list] = {}
    for a, b, net in w.wires:
        wires.setdefault(net, []).append([mm(a[0] * G), mm(a[1] * G), mm(b[0] * G), mm(b[1] * G)])
    wired = sorted({net for net in wires})
    labels: dict[str, list] = {}
    for lb in w.labels:
        dx, dy = _DIR[lb.angle % 360]
        length = u(LABEL_TAIL) + text_width(lb.net)
        ex, ey = lb.x + dx * length, lb.y + dy * length
        pad = u(LABEL_H)
        x0, x1 = sorted((lb.x, ex))
        y0, y1 = sorted((lb.y, ey))
        if dx:
            y0, y1 = y0 - pad, y1 + pad
        else:
            x0, x1 = x0 - pad, x1 + pad
        labels.setdefault(lb.net, []).append([mm(x0), mm(y0), mm(x1), mm(y1)])
    powers: dict[str, list] = {}
    for ps in w.powers:
        px, py = ps.node[0] * G, ps.node[1] * G
        x0, y0, x1, y1 = px - u(POWER_R), py - u(POWER_R), px + u(POWER_R), py + u(POWER_R)
        if ps.text:
            x0, x1 = min(x0, ps.text[0] - text_width(ps.net) // 2), max(x1, ps.text[0] + text_width(ps.net) // 2)
            y0, y1 = min(y0, ps.text[1] - u(1)), max(y1, ps.text[1] + u(1))
        powers.setdefault(ps.net, []).append([mm(x0), mm(y0), mm(x1), mm(y1)])
    for boxes in (*labels.values(), *powers.values()):
        boxes.sort()
    return {"schema": SCHEMA,
            "paper": {"name": plan.paper[0], "width_mm": plan.paper[1], "height_mm": plan.paper[2]},
            "nets": dict(sorted(nets.items())), "symbols": symbols, "wires": dict(sorted(wires.items())),
            "wired": wired,
            "labels": dict(sorted(labels.items())), "powers": dict(sorted(powers.items()))}


def write_net_map(built, path: Path) -> Path:
    path = Path(path)
    path.write_text(json.dumps(net_map(built), indent=1, sort_keys=False) + "\n")
    return path
