"""KiCad schematic generation from design.yaml.

Parts are grouped into framed blocks by `group`; inside a block each IC or connector has its resistors, capacitors and
diodes next to the pin they hang from, rotated to face it (place.py). Nets that stay inside one block and are short are
drawn with orthogonal wires and junctions (canvas.py keeps the occupancy that guarantees nothing crosses); supply and
ground nets get power symbols; every other pin gets a short stub and a global label. Every net carries its design name (a
global label or a power symbol, never a local label), so the schematic and the PCB nets match exactly. verify.py checks
the geometry against the design and the writer falls back to labels on every pin if it finds a difference.
docs/schematic.md describes the drawing rules and the net map file.
"""

from __future__ import annotations

import uuid
from pathlib import Path

from ..core import sexpr
from ..core.design import Design
from ..core.sexpr import Q
from .geom import G, U, mm
from .plan import PAD, Plan, build_plan
from .canvas import Canvas
from .verify import check

SCH_VERSION = "20250114"
POWER_SYMBOL = {"ground": "power:GND", "pos": "power:+3V3", "neg": "power:VEE"}

_SEQ: list = [None]  # (namespace, next index) while build_schematic runs: UUIDs are a function of the design


def uid() -> Q:
    """A KiCad UUID. Inside build_schematic it is uuid5(design namespace, running index), so the same design gives
    the same schematic bytes (a content-addressed output, ADR 0001 2.4); elsewhere a random one."""
    if _SEQ[0] is None:
        return Q(str(uuid.uuid4()))
    ns, n = _SEQ[0]
    _SEQ[0] = (ns, n + 1)
    return Q(str(uuid.uuid5(ns, str(n))))


def snap(v: float) -> float:
    return round(round(v / 1.27) * 1.27, 4)


def _font(hide=False, justify=None, size=1.27):
    e = ["effects", ["font", ["size", size, size]]]
    if justify and justify != "center":
        e.append(["justify", justify])
    if hide:
        e.append(["hide", "yes"])
    return e


def _prop(name, val, x, y, hide=False, justify=None, angle=0):
    return ["property", Q(name), Q(str(val)), ["at", round(x, 4), round(y, 4), angle], _font(hide, justify)]


def _glabel(net, x, y, ang):
    """Global label: net names stay unprefixed, so schematic and PCB nets match exactly."""
    just = "left" if ang in (0, 90) else "right"
    return ["global_label", Q(net), ["shape", "passive"], ["at", x, y, ang], ["fields_autoplaced", "yes"],
            ["effects", ["font", ["size", 1.27, 1.27]], ["justify", just]], ["uuid", uid()]]


class Built:
    """The generated schematic and what the viewer needs to know about it."""

    def __init__(self, tree: list, plan: Plan, fallback: list[str]):
        self.tree, self.plan, self.fallback = tree, plan, fallback


def build(design: Design, libs) -> Built:
    _SEQ[0] = (uuid.uuid5(uuid.NAMESPACE_URL, f"hwflow:{design.name}"), 0)
    try:
        plan = build_plan(design, libs)
        problems = check(plan, plan.cv)
        fallback: list[str] = []
        if problems:  # a routing bug must not change the netlist: labels on every pin
            fallback = problems
            plan = build_plan(design, libs, wires=False)
            problems = check(plan, plan.cv)
            if problems:
                raise RuntimeError("schematic netlist differs from the design: " + "; ".join(problems[:5]))
        return Built(_emit(design, libs, plan, plan.cv), plan, fallback)
    finally:
        _SEQ[0] = None


def build_schematic(design: Design, libs) -> list:
    return build(design, libs).tree


def write_schematic(design: Design, libs, path: Path, net_map: bool = True) -> Built:
    b = build(design, libs)
    path = Path(path)
    path.write_text(sexpr.dumps(b.tree) + "\n")
    if net_map:
        from .netmap import write_net_map
        write_net_map(b, path.with_name(f"{path.stem}.sch_nets.json"))
    return b


def _pt(n) -> tuple[float, float]:
    return mm(n[0] * G), mm(n[1] * G)


def _sym_node(lib_id, ref, value, x, y, rot, mir, unit, props, pins, project, root, dnp=False):
    node = ["symbol", ["lib_id", Q(lib_id)], ["at", x, y, rot]]
    if mir:
        node.append(["mirror", mir])
    node += [["unit", unit], ["exclude_from_sim", "no"], ["in_bom", "no" if dnp else "yes"], ["on_board", "yes"],
             ["dnp", "yes" if dnp else "no"], ["uuid", uid()]]
    node += props
    for p in pins:
        node.append(["pin", Q(p), ["uuid", uid()]])
    node.append(["instances", ["project", Q(project), ["path", Q(f"/{root}"), ["reference", Q(ref)], ["unit", unit]]]])
    return node


def _emit(design: Design, libs, plan: Plan, w: Canvas) -> list:
    root = uid()
    lib_symbols = ["lib_symbols"]
    embedded = set()

    def embed(lib_id: str) -> dict:
        sym = libs.symbol(lib_id)
        if lib_id not in embedded:
            lib_symbols.append(sym["tree"])
            embedded.add(lib_id)
        return sym

    for part in plan.parts:
        embed(part.comp.get("symbol"))
    used_kinds = sorted({p.kind for p in w.powers} | ({plan.rails.kinds[n] for n in plan.flags if n in plan.rails}
                                                      if plan.flags else set()))
    for k in used_kinds:
        embed(POWER_SYMBOL[k])
    if plan.flags:
        embed("power:PWR_FLAG")
    items: list = []
    # group frames and titles
    for g in plan.groups:
        x0, y0 = g.x * G, g.y * G
        x1, y1 = (g.x + g.fw) * G, (g.y + g.fh) * G
        items.append(["rectangle", ["start", mm(x0), mm(y0)], ["end", mm(x1), mm(y1)],
                      ["stroke", ["width", 0.15], ["type", "dash"], ["color", 150, 150, 150, 1]],
                      ["fill", ["type", "none"]], ["uuid", uid()]])
        items.append(["text", Q(g.name.upper()), ["exclude_from_sim", "no"],
                      ["at", mm(x0 + PAD * G), mm(y0 + (PAD + 2) * G), 0],
                      ["effects", ["font", ["size", 2.0, 2.0], ["bold", "yes"]], ["justify", "left"]], ["uuid", uid()]])
    # parts
    for part in plan.parts:
        c, sym = part.comp, part.sym
        ox, oy = mm(part.gx * G), mm(part.gy * G)
        f = w.fields.get(part.key)
        props = []
        ang = 90 if part.rot in (90, 270) else 0  # KiCad turns the texts of a rotated symbol with it
        if f and f.ref_at:
            props.append(_prop("Reference", part.ref, mm(f.ref_at[0]), mm(f.ref_at[1]), angle=ang))
        else:
            props.append(_prop("Reference", part.ref, ox, oy, hide=True))
        if f and f.val_at:
            props.append(_prop("Value", c.get("value"), mm(f.val_at[0]), mm(f.val_at[1]), angle=ang))
        else:
            props.append(_prop("Value", c.get("value"), ox, oy, hide=True))
        props += [_prop("Footprint", c.get("footprint", ""), ox, oy, hide=True),
                  _prop("Datasheet", c.get("datasheet", sym["props"].get("Datasheet", "~")), ox, oy, hide=True)]
        for k in ("mpn", "lcsc", "manufacturer"):
            if c.get(k):
                props.append(_prop(k.upper() if k != "manufacturer" else "Manufacturer", c.get(k), ox, oy, hide=True))
        items.append(_sym_node(c.get("symbol"), part.ref, c.get("value"), ox, oy, part.rot, part.mir, part.unit, props,
                               [p.num for p in part.pins], design.name, root, dnp=bool(c.get("dnp"))))
    # power symbols
    for ps in w.powers:
        x, y = _pt(ps.node)
        props = [_prop("Reference", ps.ref, x, y, hide=True)]
        if ps.text:
            props.append(_prop("Value", ps.net, mm(ps.text[0]), mm(ps.text[1])))
        else:
            props.append(_prop("Value", ps.net, x, y, hide=True))
        props += [_prop("Footprint", "", x, y, hide=True), _prop("Datasheet", "~", x, y, hide=True)]
        items.append(_sym_node(POWER_SYMBOL[ps.kind], ps.ref, ps.net, x, y, ps.rot, None, 1, props, ["1"], design.name,
                               root))
    # PWR_FLAG blocks: a flag on the pin of a power symbol of the net
    if plan.flags and plan.flag_box:
        fx, fy, fw, fh = plan.flag_box
        cell = max(8, max(len(n) for n in plan.flags) * 1 + 4)
        per_row = 6
        cell = (fw - 2 * PAD) // min(per_row, len(plan.flags))
        items.append(["text", Q("ERC FLAGS"), ["exclude_from_sim", "no"],
                      ["at", mm((fx + PAD) * G), mm((fy + PAD + 2) * G), 0],
                      ["effects", ["font", ["size", 2.0, 2.0], ["bold", "yes"]], ["justify", "left"]], ["uuid", uid()]])
        items.append(["rectangle", ["start", mm(fx * G), mm(fy * G)], ["end", mm((fx + fw) * G), mm((fy + fh) * G)],
                      ["stroke", ["width", 0.15], ["type", "dash"], ["color", 150, 150, 150, 1]],
                      ["fill", ["type", "none"]], ["uuid", uid()]])
        for i, net in enumerate(plan.flags):
            r, col = divmod(i, per_row)
            nx = fx + PAD + col * cell + cell // 2
            ny = fy + PAD + 5 + r * 9 + 4
            kind = plan.rails.kinds.get(net, "pos")
            down = kind in ("ground", "neg")
            x, y = mm(nx * G), mm(ny * G)
            base_down = kind == "ground"
            prot = 0 if base_down == down else 180
            ref = f"#PWR{900 + i + 1:03d}"
            tx = mm(nx * G)
            ty = mm((ny + (3 if down else -3)) * G)
            props = [_prop("Reference", ref, x, y, hide=True), _prop("Value", net, tx, ty, justify="center"),
                     _prop("Footprint", "", x, y, hide=True), _prop("Datasheet", "~", x, y, hide=True)]
            items.append(_sym_node(POWER_SYMBOL[kind], ref, net, x, y, prot, None, 1, props, ["1"], design.name, root))
            fref = f"#FLG{i + 1:02d}"
            props = [_prop("Reference", fref, x, y, hide=True), _prop("Value", "PWR_FLAG", x, y, hide=True),
                     _prop("Footprint", "", x, y, hide=True), _prop("Datasheet", "~", x, y, hide=True)]
            items.append(_sym_node("power:PWR_FLAG", fref, "PWR_FLAG", x, y, 0 if down else 180, None, 1, props, ["1"],
                                   design.name, root))
    for a, b, _net in w.wires:
        (x0, y0), (x1, y1) = _pt(a), _pt(b)
        items.append(["wire", ["pts", ["xy", x0, y0], ["xy", x1, y1]], ["stroke", ["width", 0], ["type", "default"]],
                      ["uuid", uid()]])
    for j in w.junctions:
        x, y = _pt(j)
        items.append(["junction", ["at", x, y], ["diameter", 0], ["color", 0, 0, 0, 0], ["uuid", uid()]])
    for x, y in w.ncs:
        items.append(["no_connect", ["at", mm(x), mm(y)], ["uuid", uid()]])
    for lab in w.labels:
        items.append(_glabel(lab.net, mm(lab.x), mm(lab.y), lab.angle))
    width_mm, height_mm = plan.paper[1], plan.paper[2]
    paper = ["paper", Q(plan.paper[0])] if plan.paper[0] != "User" else ["paper", Q("User"), width_mm, height_mm]
    return ["kicad_sch", ["version", SCH_VERSION], ["generator", Q("eeschema")], ["generator_version", Q("9.0")],
            ["uuid", root], paper,
            ["title_block", ["title", Q(design.name)], ["rev", Q(str(design.raw.get("revision", "A")))],
             ["comment", 1, Q("Generated by hwflow from design.yaml. Edit design.yaml, not this file.")]],
            lib_symbols] + items + [["sheet_instances", ["path", Q("/"), ["page", Q("1")]]],
                                    ["embedded_fonts", "no"]]


_ = U
