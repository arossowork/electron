"""A connectivity check on the geometry of a schematic, without KiCad.

It joins pins, wires, junctions, labels and power symbols by position the way KiCad does (a wire joins whatever touches
it, also in the middle; names join globally) and compares the nets that come out with the nets of the design. The
writer runs it on every schematic and falls back to labels on every pin when it finds a difference, so a routing bug
cannot change the netlist. The authoritative check is `kicad-cli sch export netlist` (tests/test_sch_netlist.py).
"""

from __future__ import annotations

from .geom import G
from .plan import Plan
from .canvas import Canvas


class _UF:
    def __init__(self):
        self.p: dict = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def _nodes_of(a, b):
    (ax, ay), (bx, by) = a, b
    if ax != bx and ay != by:
        raise ValueError(f"wire {a}-{b} is not orthogonal")
    dx, dy = (bx > ax) - (bx < ax), (by > ay) - (by < ay)
    n = a
    while True:
        yield n
        if n == b:
            return
        n = (n[0] + dx, n[1] + dy)


def check(plan: Plan, w: Canvas) -> list[str]:
    """Differences between the nets the geometry gives and the nets of the design (empty when they agree)."""
    uf = _UF()
    at_node: dict = {}  # node -> list of items there (pins, labels, power pins)
    names: dict = {}  # item -> net name given by a label or power symbol
    pins = {}
    for part in plan.parts:
        for pin in part.pins:
            item = ("pin", part.ref, part.unit, pin.num)
            pins[item] = pin
            uf.find(item)
            tip = part.tip(pin)
            if tip is not None:
                at_node.setdefault(tip, []).append(item)
    for i, lab in enumerate(w.labels):
        item = ("label", i)
        names[item] = lab.net
        uf.find(item)
        if lab.x % G == 0 and lab.y % G == 0:
            at_node.setdefault((lab.x // G, lab.y // G), []).append(item)
        else:  # off the grid: it can join only the pin at exactly its position
            for part in plan.parts:
                for pin in part.pins:
                    if part.tip(pin) is None and part.tip_u(pin) == (lab.x, lab.y):
                        uf.union(item, ("pin", part.ref, part.unit, pin.num))
    for i, ps in enumerate(w.powers):
        item = ("power", i)
        names[item] = ps.net
        uf.find(item)
        at_node.setdefault(ps.node, []).append(item)
    # wires cover nodes; everything on a covered node joins the wire; wires that share a node join
    on_wire: dict = {}
    for i, (a, b, _net) in enumerate(w.wires):
        wi = ("wire", i)
        uf.find(wi)
        for n in _nodes_of(a, b):
            on_wire.setdefault(n, []).append(wi)
    for n, ws in on_wire.items():
        for x in ws[1:]:
            uf.union(ws[0], x)
        for it in at_node.get(n, []):
            uf.union(ws[0], it)
    for n, its in at_node.items():  # pin to pin and label on pin at the same node
        for it in its[1:]:
            uf.union(its[0], it)
    for j in w.junctions:
        ws = on_wire.get(j, [])
        for x in ws[1:]:
            uf.union(ws[0], x)
    # global names
    by_name: dict = {}
    for item, name in names.items():
        by_name.setdefault(name, []).append(item)
    for name, its in by_name.items():
        for it in its[1:]:
            uf.union(its[0], it)
    comp_names: dict = {}
    comp_pins: dict = {}
    for item, name in names.items():
        comp_names.setdefault(uf.find(item), set()).add(name)
    for item in pins:
        comp_pins.setdefault(uf.find(item), []).append(item)
    problems = []
    want: dict = {}
    for item, pin in pins.items():
        if pin.net:
            want.setdefault(pin.net, set()).add(item)
    for root, its in sorted(comp_pins.items(), key=lambda kv: str(kv[0])):
        nm = comp_names.get(root, set())
        nets = {pins[i].net for i in its}
        if len(nm) > 1:
            problems.append(f"labels {sorted(nm)} are joined")
        elif len(nm) == 1:
            name = next(iter(nm))
            if nets != {name}:
                problems.append(f"net {name} is joined with pins of {sorted(str(n) for n in nets)}")
        else:
            if nets == {None}:
                continue  # unconnected pins (stacked or not): nothing to join
            if len(its) > 1:
                problems.append(f"unnamed wire joins {sorted(str(i[1]) + '.' + str(i[3]) for i in its)}")
            elif nets != {None}:
                problems.append(f"pin {its[0][1]}.{its[0][3]} of net {nets} has no label")
    for net, items in want.items():
        roots = {uf.find(i) for i in items}
        if len(roots) > 1:
            problems.append(f"net {net} is split in {len(roots)} parts")
    return problems


def _label_box(lb, size: float = 1.27) -> tuple[int, int, int, int]:
    from .canvas import LABEL_PAD
    from .geom import text_width
    w = text_width(lb.net, size) + LABEL_PAD
    h = int(1.6 * G)
    if lb.angle == 0:
        return lb.x, lb.y - h // 2, lb.x + w, lb.y + h // 2
    if lb.angle == 180:
        return lb.x - w, lb.y - h // 2, lb.x, lb.y + h // 2
    if lb.angle == 90:
        return lb.x - h // 2, lb.y - w, lb.x + h // 2, lb.y
    return lb.x - h // 2, lb.y, lb.x + h // 2, lb.y + w


def _row_box(c, text: str) -> tuple[int, int, int, int]:
    from .geom import text_width
    w = text_width(text)
    return int(c[0] - w / 2), int(c[1] - G * 0.5), int(c[0] + w / 2), int(c[1] + G * 0.5)


def overlaps(plan: Plan, w: Canvas) -> list[str]:
    """Pairs of things drawn on top of each other: label boxes, texts and symbol bodies (empty when the page is clean)."""
    items: list[tuple[str, tuple[int, int, int, int]]] = []
    for lb in w.labels:
        items.append((f"label {lb.net}", _label_box(lb)))
    for part in plan.parts:
        if part.shape.body:
            from .geom import box_at
            x0, y0, x1, y1 = box_at(part.shape.body, part.rot, part.mir)
            ox, oy = part.gx * G, part.gy * G
            items.append((f"body {part.ref}", (x0 + ox + G // 2, y0 + oy + G // 2, x1 + ox - G // 2, y1 + oy - G // 2)))
        f = w.fields.get(part.key)
        if f and f.ref_at:
            items.append((f"ref {part.ref}", _row_box(f.ref_at, part.ref)))
        if f and f.val_at and part.comp.kind != "TP":
            items.append((f"value {part.ref}", _row_box(f.val_at, str(part.comp.get("value") or ""))))
    for ps in w.powers:
        if ps.text:
            items.append((f"power {ps.net}", _row_box(ps.text, ps.net)))
    out = []
    for i, (na, a) in enumerate(items):
        for nb, b in items[i + 1:]:
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]:
                out.append(f"{na} / {nb}")
    return out
