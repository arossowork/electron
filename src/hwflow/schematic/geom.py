"""Integer geometry of the schematic writer.

All coordinates are integers in units of 0.1 um (`U` per mm), so a wire end and a pin tip are equal or different,
never "almost equal" (KiCad joins items by exact position). `G` is the 1.27 mm connection grid. Screen coordinates
have y pointing down; library symbol coordinates have y pointing up.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..core import sexpr

U = 10000
G = 12700

RIGHT, LEFT, UP, DOWN = (1, 0), (-1, 0), (0, -1), (0, 1)
DIRS = (RIGHT, DOWN, LEFT, UP)


def u(v: float) -> int:
    return int(round(v * U))


def mm(v: int) -> float:
    return round(v / U, 4)


def xf(px: int, py: int, rot: int, mir: str | None) -> tuple[int, int]:
    """Library point (y up) to a screen offset for a symbol placed with `(at x y rot)` and `(mirror mir)`: rotate
    counter-clockwise, then mirror (checked against kicad-cli netlists for all 12 combinations)."""
    x, y = px, py
    for _ in range((rot // 90) % 4):
        x, y = -y, x
    if mir == "x":
        y = -y
    elif mir == "y":
        x = -x
    return x, -y


def out_dir(angle: int, rot: int, mir: str | None) -> tuple[int, int]:
    """Screen direction that points away from the body at a pin whose library angle (tip toward body) is `angle`."""
    vx, vy = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[angle % 360]
    sx, sy = xf(vx, vy, rot, mir)
    return -sx, -sy


@dataclass(frozen=True)
class PinShape:
    number: str
    name: str
    type: str
    hidden: bool
    x: int  # library coordinates, y up
    y: int
    angle: int  # direction from the tip toward the body
    length: int


@dataclass(frozen=True)
class Shape:
    """One unit of a library symbol: its pins, the box of the body graphics (None when it has none) and the box that
    holds the graphics, the pin lines and the tips. Boxes are x0, y0, x1, y1 in library coordinates (y up)."""

    pins: tuple[PinShape, ...]
    body: tuple[int, int, int, int] | None
    box: tuple[int, int, int, int]


def _points(item: list) -> list[tuple[float, float]]:
    k = item[0]
    pts: list[tuple[float, float]] = []

    def xy(node):
        return float(node[1]), float(node[2])

    if k == "rectangle":
        s, e = sexpr.find(item, "start"), sexpr.find(item, "end")
        pts = [xy(s), xy(e)]
    elif k in ("polyline", "bezier"):
        pts = [xy(p) for p in sexpr.find_all(sexpr.find(item, "pts") or [], "xy")]
    elif k == "circle":
        c, r = sexpr.find(item, "center"), float(sexpr.value(item, "radius", 0))
        cx, cy = xy(c)
        pts = [(cx - r, cy - r), (cx + r, cy + r)]
    elif k == "arc":
        pts = [xy(sexpr.find(item, n)) for n in ("start", "mid", "end") if sexpr.find(item, n)]
    return pts


def shape_of(sym: dict, unit: int) -> Shape:
    """Pins and body box of `unit` of `sym` (a `Libs.symbol` result). Unit 0 graphics and pins belong to every unit."""
    name = str(sym["lib_id"]).split(":", 1)[1]
    xs: list[float] = []
    ys: list[float] = []
    for sub in sexpr.find_all(sym["tree"], "symbol"):
        tail = str(sub[1])[len(name) + 1:] if str(sub[1]).startswith(name + "_") else ""
        try:
            su, ss = (int(t) for t in tail.split("_"))
        except ValueError:
            continue
        if su not in (0, unit) or ss == 2:
            continue
        for item in sub[2:]:
            if isinstance(item, list) and item:
                for x, y in _points(item):
                    xs.append(x)
                    ys.append(y)
    body = (u(min(xs)), u(min(ys)), u(max(xs)), u(max(ys))) if xs else None
    pins = []
    for p in sym["pins"]:
        if p["unit"] not in (0, unit):
            continue
        ps = PinShape(p["number"], p["name"], p["type"], bool(p["hidden"]), u(p["x"]), u(p["y"]),
                      int(p["angle"]) % 360, u(p["length"]))
        pins.append(ps)
        dx, dy = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[ps.angle]
        for x, y in ((ps.x, ps.y), (ps.x + dx * ps.length, ps.y + dy * ps.length)):
            xs.append(x / U)
            ys.append(y / U)
    if not xs:
        xs, ys = [-1.27, 1.27], [-1.27, 1.27]
    box = (u(min(xs)), u(min(ys)), u(max(xs)), u(max(ys)))
    return Shape(tuple(pins), body, box)


def box_at(box: tuple[int, int, int, int], rot: int, mir: str | None) -> tuple[int, int, int, int]:
    """A library box as screen offsets from the symbol origin."""
    x0, y0, x1, y1 = box
    pts = [xf(x, y, rot, mir) for x in (x0, x1) for y in (y0, y1)]
    return (min(p[0] for p in pts), min(p[1] for p in pts), max(p[0] for p in pts), max(p[1] for p in pts))


def text_width(s: str, size: float = 1.27) -> int:
    """Width of `s` in KiCad's stroke font at `size` mm (measured on kicad-cli SVGs: 0.9 of the size per character)."""
    return u(len(s) * size * 0.92)
