"""The Tiny Tapeout precheck items icflow can verify deterministically, re-implemented in plain Python from
`tt-support-tools/precheck/` (precheck.py, pin_check.py, tech_data.py). Each is a named check with pass or fail and
a one line message. Inputs are the final views of the LibreLane run: GDS, LEF, powered netlist.

Not covered (docs/chip-flow.md lists them): the DRC decks of the precheck, the zero-area, pin-label, urpm/nwell,
hvtp/nwell and lvtn/nwell checks, the prBoundary and boundary checks, the layer whitelist, the analog pin check and
the Verilog syntax check of the netlist.
"""

from __future__ import annotations

import re
from pathlib import Path

from ...core.model import Project, Target
from ...core.profiles import CheckResult
from ...tools import librelane
from ...tools.gds import Gds, point_in_polygon, read_gds
from . import tech as tt
from .lefdef import LefMacro, ParseError, parse_def, parse_lef

MAX_LISTED = 4
POWER_PINS = ("VGND", "VDPWR")
# precheck/pin_check.py:240 compat_pins: the LibreLane supply pin name VPWR is read as the Tiny Tapeout name VDPWR.
# precheck/precheck.py:244-250 does the same by replacing the text VPWR with VDPWR in the netlist and the LEF.
COMPAT = {"VPWR": "VDPWR"}


def _summary(problems: list[str]) -> str:
    shown = "; ".join(problems[:MAX_LISTED])
    more = f" (+{len(problems) - MAX_LISTED} more)" if len(problems) > MAX_LISTED else ""
    return f"{len(problems)} problem(s): {shown}{more}"


def _overlap(a, b) -> bool:
    """pin_check.py:421-440: rectangles on one layer that overlap or abut."""
    _, lx1, by1, rx1, ty1 = a
    _, lx2, by2, rx2, ty2 = b
    return not (rx1 < lx2 or rx2 < lx1 or ty1 < by2 or ty2 < by1)


def _merge(rects: list[tuple[int, int, int, int]]) -> list[tuple[int, int, int, int]]:
    """Fold rectangles that overlap or abut into one when their union is a rectangle (same span on one axis).
    pin_check.py canonicalizes to maximal rectangles; this covers the cases Magic writes (a port cut in pieces)."""
    rects = sorted(set(rects))
    changed = True
    while changed:
        changed = False
        for i, a in enumerate(rects):
            for j in range(i + 1, len(rects)):
                b = rects[j]
                same_x = a[0] == b[0] and a[2] == b[2] and a[1] <= b[3] and b[1] <= a[3]
                same_y = a[1] == b[1] and a[3] == b[3] and a[0] <= b[2] and b[0] <= a[2]
                inside = (a[0] <= b[0] and a[1] <= b[1] and a[2] >= b[2] and a[3] >= b[3])
                if same_x or same_y:
                    m = (min(a[0], b[0]), min(a[1], b[1]), max(a[2], b[2]), max(a[3], b[3]))
                elif inside:
                    m = a
                else:
                    continue
                rects = sorted((set(rects) - {a, b}) | {m})
                changed = True
                break
            if changed:
                break
    return rects


def pin_problems(lef: LefMacro, template, gds: Gds | None, top: str, tech: tt.Tech) -> list[str]:
    """Pin check, `precheck/pin_check.py pin_check`: the LEF against the DEF template, the power pins, overlapping
    pins, and the pin shapes in the GDS."""
    out: list[str] = []
    if lef.origin != (0, 0):
        out.append(f"LEF origin is {lef.origin}, expecting (0, 0)")
    die_w, die_h = template.die[2], template.die[3]
    if lef.size != (die_w, die_h):
        got = "none" if lef.size is None else f"{lef.size[0] / 1000:g} x {lef.size[1] / 1000:g} um"
        out.append(f"LEF size {got} differs from the template die {die_w / 1000:g} x {die_h / 1000:g} um")
    allowed = set(template.pins) | set(POWER_PINS) | set(COMPAT)
    for name in sorted(set(lef.pins) - allowed):
        out.append(f"unexpected pin {name} in the LEF")
    for name, pin in lef.pins.items():
        if pin.unsupported:
            out.append(f"pin {name} has {'/'.join(sorted(set(pin.unsupported)))} in its port (only RECT is read)")
        if not pin.ports and name in allowed:
            out.append(f"pin {name} has no port rectangle")

    ports: dict[str, list[tuple]] = {}
    for name, pin in lef.pins.items():
        by_layer: dict[str, list] = {}
        for layer, lx, by, rx, ty in pin.ports:
            by_layer.setdefault(layer, []).append((lx, by, rx, ty))
        ports[name] = [(layer, *r) for layer, rects in sorted(by_layer.items()) for r in _merge(rects)]
    for old, new in COMPAT.items():
        if old in ports:
            if new in ports:
                out.append(f"both {old} and {new} appear in the LEF")
            ports[new] = ports.get(new, []) + ports.pop(old)

    for name, (layer, *rect) in sorted(template.pins.items()):
        got = ports.get(name)
        if not got:
            out.append(f"pin {name} not found in the LEF")
            continue
        if len(got) > 1:
            out.append(f"too many rectangles for pin {name}")
        glayer, *grect = got[0]
        if glayer != layer:
            out.append(f"pin {name} is on {glayer}, the template has {layer}")
        elif grect != rect:
            out.append(f"pin {name} has other dimensions than the template "
                       f"({[v / 1000 for v in grect]} against {[v / 1000 for v in rect]} um)")

    for name in POWER_PINS:
        if name not in ports:
            out.append(f"power pin {name} not found in the LEF (LibreLane's VPWR is read as VDPWR)")
            continue
        for layer, lx, by, rx, ty in ports[name]:
            if layer != tech.top_metal:
                out.append(f"power pin {name} is on {layer}, must be {tech.top_metal}")
            if rx - lx < tech.power_pin_min_width_nm:
                out.append(f"power pin {name} is {(rx - lx) / 1000:g} um wide, needs {tech.power_pin_min_width_nm / 1000:g} um")
            if by > tt.POWER_PIN_MAX_EDGE_DISTANCE_NM:
                out.append(f"power pin {name} starts {by / 1000:g} um above the bottom edge (limit 10 um)")
            if die_h - ty > tt.POWER_PIN_MAX_EDGE_DISTANCE_NM:
                out.append(f"power pin {name} ends {(die_h - ty) / 1000:g} um below the top edge (limit 10 um)")
            if lx < 0 or rx > die_w or by < 0 or ty > die_h:
                out.append(f"power pin {name} is not entirely inside the project area")

    names = sorted(ports)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if any(ra[0] == rb[0] and _overlap(ra, rb) for ra in ports[a] for rb in ports[b]):
                out.append(f"pins {a} and {b} overlap or abut")

    if gds is not None:
        out += _gds_pin_problems(lef, gds, top, tech)
    return out


def _gds_pin_problems(lef: LefMacro, gds: Gds, top: str, tech: tt.Tech) -> list[str]:
    """pin_check.py:458-474: every LEF port rectangle lies in a shape of the pin layer of the top cell (its four
    corners, taken 1 nm inside). The precheck merges the shapes first; here each corner has to be inside some shape."""
    cell = gds.cells.get(top)
    if cell is None:
        return [f"cell {top} is not in the GDS"]
    out = []
    for name, pin in sorted(lef.pins.items()):
        for layer, lx, by, rx, ty in pin.ports:
            gl = tech.pin_gds_layer.get(layer)
            if gl is None:
                out.append(f"pin {name} is on {layer}, which is no routing layer the precheck knows")
                continue
            polys = [[(x * gds.dbu_nm, y * gds.dbu_nm) for x, y in p] for p in cell.polygons.get(gl, [])]
            corners = [(lx + 1, by + 1), (rx - 1, by + 1), (lx + 1, ty - 1), (rx - 1, ty - 1)]
            if not all(any(point_in_polygon(x, y, p) for p in polys) for x, y in corners):
                out.append(f"pin {name} is missing from GDS layer {gl[0]}/{gl[1]}")
    return out


def power_pin_problems(netlist: str, lef: str) -> list[str]:
    """Power pin check, precheck.py:244-285: the powered netlist and the LEF contain VGND and VDPWR (VPWR counts as
    VDPWR), and every supply PIN of the LEF says USE POWER or USE GROUND."""
    out: list[str] = []
    netlist = re.sub(r"/\*.*?\*/", "", re.sub("//.*", "", netlist.replace("VPWR", "VDPWR")), flags=re.S)
    lef = lef.replace("VPWR", "VDPWR")
    for kind, text in (("netlist", netlist), ("LEF", lef)):
        for pwr in POWER_PINS:
            if pwr not in text:
                out.append(f"the {kind} does not contain {pwr}")
        if "VAPWR" in text:
            out.append(f"the {kind} contains VAPWR (a digital project has no analog supply)")
    pin = re.compile(r"^\s*PIN (VPWR|VDPWR|VAPWR|VGND)\s*([\s\S]+?(?=^\s*END \1))", re.M)
    for m in pin.finditer(lef):
        name, body = m.groups()
        want = "USE GROUND" if name == "VGND" else "USE POWER"
        if want not in body:
            out.append(f"LEF pin {name} lacks '{want} ;'")
    return out


def forbidden_layer_problems(gds: Gds, tech: tt.Tech) -> list[str]:
    """precheck.py:185-193: no shape on a layer the shuttle reserves (the fifth metal)."""
    used = set().union(*(c.layers for c in gds.cells.values())) if gds.cells else set()
    return [f"layer {name} ({gl[0]}/{gl[1]}) is used" for name, gl in tech.forbidden.items() if gl in used]


def check_signoff(project: Project, target: Target, build_dir: Path) -> list[CheckResult]:
    tech = tt.TECHS[project.pdk.name]
    top = project.top
    final = librelane.run_dir(build_dir) / "final"
    lef_text = (final / "lef" / f"{top}.lef").read_text()
    netlist = (final / "pnl" / f"{top}.pnl.v").read_text()
    tiles = str(target.options["tiles"])
    template = parse_def(tt.def_template(tech.pdk, tiles).read_text())
    lef = parse_lef(lef_text, top)
    gds = read_gds(final / "gds" / f"{top}.gds", set(tech.pin_gds_layer.values()))

    rows: list[CheckResult] = []

    def add(name: str, problems: list[str], ok_msg: str) -> None:
        rows.append(CheckResult(name, not problems, ok_msg if not problems else _summary(problems)))

    try:
        add("pin-check", pin_problems(lef, template, gds, top, tech),
            f"{len(template.pins)} signal pins and 2 power pins match tile {tiles} "
            f"({template.die[2] / 1000:g} x {template.die[3] / 1000:g} um)")
    except ParseError as e:
        rows.append(CheckResult("pin-check", False, str(e)))
    add("power-pin-check", power_pin_problems(netlist, lef_text), "VGND and VDPWR (VPWR) are in the powered netlist and the LEF")
    add("forbidden-layers", forbidden_layer_problems(gds, tech), "no shape on " + ", ".join(tech.forbidden))
    tops = gds.top_cells()
    add("top-cell-name", [] if tops == [top] else [f"the GDS top cells are {tops}, expected [{top!r}]"],
        f"the only top cell is {top}")
    bad = sorted(n for n in gds.cells if re.search(tt.CELL_NAME_BAD_CHAR, n))
    add("cell-name-chars", [f"invalid characters in cell name {n!r}" for n in bad],
        f"{len(gds.cells)} cell names use only A-Z a-z 0-9 _ $ -")
    return rows
