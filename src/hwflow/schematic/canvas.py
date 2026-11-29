"""A canvas: parts, wires, power symbols, labels and texts on the 1.27 mm grid, with everything kept away from everything.

`occ` maps a grid node to what uses it: HARD (a body, a pin line, a text, a label box), HALO (the margin round a label:
only another label may share it) or the name of a net (a pin tip, its escape node, the wires and stubs of that net:
only that net may use it). So a wire never touches another net's pin or wire, never crosses a body, never runs over a
text, and two wires never cross. Parts are placed in transactions: the part with its texts, power symbols, label stubs
and the wire to the thing it hangs from are checked together and either all drawn or none.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass, field

from .geom import DOWN, G, LEFT, RIGHT, UP, text_width
from .model import Node, Part, Pin

HARD = "#"
HALO = "h"
LABEL_PAD = 25000  # 2.5 mm: the box of a global label is wider than its text
MAX_EXPAND = 60000

ANGLE = {RIGHT: 0, UP: 90, LEFT: 180, DOWN: 270}
CCW = [DOWN, RIGHT, UP, LEFT]  # screen directions in counter-clockwise order of a symbol rotation
NATURAL = {"ground": DOWN, "neg": DOWN, "pos": UP}  # where the arrow of a power symbol points
BASE = {"ground": DOWN, "neg": UP, "pos": UP}  # where it points at rotation 0 (VEE is drawn like +V)


@dataclass
class PowerSym:
    net: str
    kind: str
    node: Node
    rot: int
    text: tuple[int, int] | None  # centre of the name text, geometry units
    ref: str = ""


@dataclass
class Label:
    net: str
    x: int  # geometry units
    y: int
    angle: int


@dataclass
class Field:
    ref_at: tuple[int, int] | None = None  # centre of the text, geometry units
    val_at: tuple[int, int] | None = None


@dataclass
class Tree:
    net: str
    nodes: set = field(default_factory=set)
    edges: set = field(default_factory=set)  # (a, b) with a < b, adjacent nodes


def label_nodes(net: str) -> int:
    return -(-(text_width(net) + LABEL_PAD) // G)


def tag_of(pin: Pin) -> str:
    return pin.net if pin.net else "~nc"  # no-connect pins may be stacked on one tip


def _line(a: Node, b: Node) -> list[Node]:
    dx, dy = (b[0] > a[0]) - (b[0] < a[0]), (b[1] > a[1]) - (b[1] < a[1])
    out = [a]
    while out[-1] != b:
        out.append((out[-1][0] + dx, out[-1][1] + dy))
    return out


def l_path(a: Node, b: Node, horizontal_first: bool) -> list[Node]:
    corner = (b[0], a[1]) if horizontal_first else (a[0], b[1])
    return _line(a, corner) + _line(corner, b)[1:]


class _Overlay:
    """`Canvas.occ` as it would be after a transaction commits: `get(node)` only."""

    def __init__(self, occ: dict, t):
        self.occ, self.t = occ, t

    def get(self, n):
        t = self.t
        if n in t.hard:
            return HARD
        v = t.own.get(n)
        if v is not None:
            return v
        if n in t.halo:
            return HALO
        return self.occ.get(n)


class Txn:
    """The nodes a group of placements wants. Nothing is written to the canvas until `commit`."""

    def __init__(self, cv: Canvas):
        self.cv = cv
        self.hard: set[Node] = set()
        self.own: dict[Node, str] = {}
        self.halo: set[Node] = set()
        self.edges: list[tuple[str, list[Node]]] = []
        self.powers: list[PowerSym] = []
        self.labels: list[Label] = []
        self.ncs: list[tuple[int, int]] = []
        self.fields: dict = {}
        self.special: set[Node] = set()
        self.pins: list = []
        self.net_nodes: list[tuple[str, list[Node]]] = []
        self.crowded: list[str] = []

    def take_hard(self, n: Node, label: bool = False) -> bool:
        cur = self.cv.occ.get(n)
        if cur is not None and not (label and cur == HALO):
            return False
        if n in self.hard or n in self.own:
            return False
        self.hard.add(n)
        return True

    def take_own(self, n: Node, net: str) -> bool:
        cur = self.cv.occ.get(n)
        if cur is not None and cur != net:
            return False
        if n in self.hard or self.own.get(n, net) != net:
            return False
        self.own[n] = net
        return True

    def take_halo(self, n: Node) -> bool:
        cur = self.cv.occ.get(n)
        if cur is not None and cur != HALO:
            return False
        if n in self.hard or n in self.own:
            return False
        self.halo.add(n)
        return True

    def free(self, n: Node) -> bool:
        return self.cv.occ.get(n) is None and n not in self.hard and n not in self.own and n not in self.halo

    def mark(self) -> tuple:
        return (set(self.hard), dict(self.own), set(self.halo), len(self.edges), len(self.powers), len(self.labels),
                len(self.ncs), dict(self.fields), set(self.special), len(self.pins), len(self.net_nodes), len(self.crowded))

    def reset(self, m: tuple) -> None:
        self.hard, self.own, self.halo = set(m[0]), dict(m[1]), set(m[2])
        del self.edges[m[3]:]
        del self.powers[m[4]:]
        del self.labels[m[5]:]
        del self.ncs[m[6]:]
        self.fields = dict(m[7])
        self.special = set(m[8])
        del self.pins[m[9]:]
        del self.net_nodes[m[10]:]
        del self.crowded[m[11]:]

    def commit(self) -> None:
        cv = self.cv
        for n in self.hard:
            cv.occ[n] = HARD
        for n, net in self.own.items():
            cv.occ[n] = net
        for n in self.halo:
            cv.occ.setdefault(n, HALO)
        for net, nodes in self.edges:
            cv.add_edges(net, nodes)
        for net, nodes in self.net_nodes:
            cv.net_nodes.setdefault(net, set()).update(nodes)
        cv.powers += self.powers
        cv.labels += self.labels
        cv.ncs += self.ncs
        cv.fields.update(self.fields)
        cv.special |= self.special
        cv.pins_done += self.pins
        cv.crowded += self.crowded


class Canvas:
    def __init__(self, rails):
        self.rails = rails
        self.occ: dict[Node, str] = {}
        self.parts: list[Part] = []
        self.trees: list[Tree] = []
        self.node_tree: dict[Node, Tree] = {}
        self.net_nodes: dict[str, set] = {}  # nodes a wire of the net may start from
        self.powers: list[PowerSym] = []
        self.labels: list[Label] = []
        self.ncs: list[tuple[int, int]] = []
        self.fields: dict = {}
        self.special: set[Node] = set()  # pin tips, label anchors, power pins: wires end here and never pass
        self.pins_done: list = []
        self.wires: list[tuple[Node, Node, str]] = []
        self.junctions: list[Node] = []
        self.crowded: list[str] = []  # texts and labels that had to be drawn on something because nothing was free

    # ------------------------------------------------------------------ trees
    def add_edges(self, net: str, nodes: list[Node]) -> None:
        """Record a wire along `nodes` for `net`, merging the trees of the net that it touches."""
        touched: dict[int, Tree] = {}
        for n in nodes:
            t = self.node_tree.get(n)
            if t is not None and t.net == net:
                touched[id(t)] = t
        ts = list(touched.values())
        if ts:
            tree = ts[0]
            for other in ts[1:]:
                tree.nodes |= other.nodes
                tree.edges |= other.edges
                for n in other.nodes:
                    self.node_tree[n] = tree
                self.trees.remove(other)
        else:
            tree = Tree(net)
            self.trees.append(tree)
        for n in nodes:
            tree.nodes.add(n)
            self.node_tree[n] = tree
        for a, b in zip(nodes, nodes[1:]):
            tree.edges.add((a, b) if a < b else (b, a))

    # ------------------------------------------------------------------ texts
    @staticmethod
    def _row(cx: int, y: int, text: str) -> list[Node]:
        w = text_width(text)
        j = round(y / G)
        return [(i, j) for i in range(round((cx - w / 2) / G), round((cx + w / 2) / G) + 1)]

    def stage_fields(self, t: Txn, part: Part, strict: bool = True) -> bool:
        ref = part.ref
        val = "" if part.comp.kind == "TP" else str(part.comp.get("value") or "")  # a test point's value is its net
        x0, y0, x1, y1 = part.rect_abs()
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        wr, wv = text_width(ref), text_width(val)
        small = part.small and part.comp.kind not in ("J", "P", "CN", "BT", "X", "MH", "H")
        upright = small and len(part.pins) == 2 and part.out(part.pins[0])[0] == 0
        gy = round(cy / G)
        top, bot = ((y0 // G) - 1) * G, (-(-y1 // G) + 1) * G
        cands: list[tuple[tuple[int, int], tuple[int, int]]] = []
        if small and upright:
            for gap in (1, 2, 3):
                dx = x1 + G * gap
                cands.append(((dx + wr // 2, (gy - 1) * G), (dx + wv // 2, (gy + 1) * G)))
                dxl = x0 - G * gap
                cands.append(((dxl - wr // 2, (gy - 1) * G), (dxl - wv // 2, (gy + 1) * G)))
        elif small:
            for k in (0, 1):
                cands.append(((cx, top - k * G), (cx, bot + k * G)))
            for gap in (1, 2):
                cands.append(((x1 + G * gap + wr // 2, (gy - 1) * G), (x1 + G * gap + wv // 2, (gy + 1) * G)))
                cands.append(((x0 - G * gap - wr // 2, (gy - 1) * G), (x0 - G * gap - wv // 2, (gy + 1) * G)))
        else:
            for k in (0, 1, 2):
                cands.append(((x0 + wr // 2, top - k * G), (x0 + wv // 2, bot + k * G)))
                cands.append(((x1 - wr // 2, top - k * G), (x1 - wv // 2, bot + k * G)))
            cands.append(((x1 + G + wr // 2, ((y0 // G) - 1) * G), (x1 + G + wv // 2, (-(-y1 // G) + 1) * G)))
        for r, v in cands:
            m = t.mark()
            rn = self._row(r[0], r[1], ref)
            vn = self._row(v[0], v[1], val) if val else []
            if all(t.take_hard(n) for n in rn) and all(t.take_hard(n) for n in vn):
                t.fields[part.key] = Field(r, v if val else None)
                return True
            t.reset(m)
        if strict:
            return False
        for r, v in cands:  # the reference alone, then wherever it fits worst
            m = t.mark()
            if all(t.take_hard(n) for n in self._row(r[0], r[1], ref)):
                t.fields[part.key] = Field(r, None)
                return True
            t.reset(m)
        t.fields[part.key] = Field(cands[0][0], None)
        t.crowded.append(f"{part.ref}:text")
        return True

    # ------------------------------------------------------------------ power symbols
    @staticmethod
    def _power_options(part: Part, pin: Pin, kind: str):
        tip, d = part.tip(pin), part.out(pin)
        nat = NATURAL[kind]
        opts: list = []
        if d == nat:
            for ln in (2, 3):
                opts.append((ln * 0.1, [(tip[0] + d[0] * i, tip[1] + d[1] * i) for i in range(ln + 1)], ln))
        elif d[1] == 0:  # a side pin: out, then along the arrow
            for ln in (2, 3):
                for m in (2, 1):
                    path = [(tip[0] + d[0] * i, tip[1] + d[1] * i) for i in range(ln + 1)]
                    path += [(path[-1][0] + nat[0] * i, path[-1][1] + nat[1] * i) for i in range(1, m + 1)]
                    opts.append((1 + ln * 0.1 + (2 - m) * 0.1, path, 0))
        opts.sort(key=lambda o: o[0])
        return [(p, p[-1]) for _, p, _ in opts]

    def stage_power(self, t: Txn, part: Part, pin: Pin, idx: int) -> bool:
        net = pin.net
        kind = self.rails.get(net)
        nat = NATURAL[kind]
        tw = -(-text_width(net) // G) + 1
        for path, s in self._power_options(part, pin, kind):
            m = t.mark()
            ok = all(t.take_own(n, net) for n in path[1:])
            body = [(s[0] + nat[0], s[1] + nat[1]), (s[0] + 2 * nat[0], s[1] + 2 * nat[1]),
                    (s[0] + nat[0] + 1, s[1] + nat[1]), (s[0] + nat[0] - 1, s[1] + nat[1])]
            ok = ok and all(t.take_hard(n) for n in body)
            ty = s[1] + 3 * nat[1]
            row = [(s[0] + i, ty) for i in range(-(tw // 2), tw - tw // 2)]
            show = ok and all(t.free(n) for n in row)
            if not ok:
                t.reset(m)
                continue
            if show:
                for n in row:
                    t.take_hard(n)
            rot = (CCW.index(nat) - CCW.index(BASE[kind])) % 4 * 90
            t.edges.append((net, path))
            t.special.add(s)
            t.powers.append(PowerSym(net, kind, s, rot, (s[0] * G, ty * G) if show else None, f"#PWR{idx:03d}"))
            t.pins.append((part.ref, part.unit, pin.num))
            return True
        return False

    # ------------------------------------------------------------------ labels
    @staticmethod
    def _label_geom(anchor: Node, d, net: str):
        n = label_nodes(net)
        box = [(anchor[0] + d[0] * i, anchor[1] + d[1] * i) for i in range(1, n + 1)]
        halo = []
        for c in box:
            halo += [(c[0], c[1] - 1), (c[0], c[1] + 1)] if d[0] else [(c[0] - 1, c[1]), (c[0] + 1, c[1])]
        return box, halo

    def try_label(self, t: Txn, path: list[Node], d, net: str) -> bool:
        anchor = path[-1]
        box, halo = self._label_geom(anchor, d, net)
        m = t.mark()
        if all(t.take_own(n, net) for n in path) and all(t.take_hard(n, label=True) for n in box) \
                and all(t.take_halo(n) for n in halo):
            if len(path) > 1:
                t.edges.append((net, path))
            t.labels.append(Label(net, anchor[0] * G, anchor[1] * G, ANGLE[d]))
            t.special.add(anchor)
            return True
        t.reset(m)
        return False

    def stage_label(self, t: Txn, part: Part, pin: Pin, strict: bool = False) -> bool:
        net = pin.net
        tip, d = part.tip(pin), part.out(pin)
        if tip is None or pin.shape.hidden:
            x, y = part.tip_u(pin)
            t.labels.append(Label(net, x, y, ANGLE[d]))
            return True
        line = [(tip[0] + d[0] * i, tip[1] + d[1] * i) for i in range(8)]
        opts: list[tuple[list[Node], tuple[int, int]]] = []
        if d[0] == 0:  # a pin up or down: turn the label sideways so that the text reads horizontally
            for side in (RIGHT, LEFT):
                opts.append(([line[0], line[1], (line[1][0] + side[0], line[1][1])], side))
        for k in (2, 1, 3, 4, 5, 6, 7):
            opts.append((line[:k + 1], d))
        for path, dd in opts:
            if self.try_label(t, path, dd, net):
                t.pins.append((part.ref, part.unit, pin.num))
                return True
        if strict:
            return False
        x, y = part.tip_u(pin)  # no room: the label sits on the pin tip
        t.labels.append(Label(net, x, y, ANGLE[d]))
        t.crowded.append(f"{part.ref}.{pin.num}:{net}")
        return True

    # ------------------------------------------------------------------ parts
    @staticmethod
    def _crowded(part: Part, pin: Pin) -> bool:
        """A side pin next to another connected pin of the part: there is no room for a power symbol beside it."""
        d = part.out(pin)
        if d[1] != 0:
            return False
        tip = part.tip(pin)
        for q in part.pins:
            if q is pin or q.net is None or part.out(q) != d:
                continue
            o = part.tip(q)
            if o is not None and o[0] == tip[0] and abs(o[1] - tip[1]) <= 2:
                return True
        return False

    def stage_part(self, t: Txn, part: Part, pwr_idx: list[int], strict: bool = True) -> bool:
        for n in part.blocked_abs():
            if not t.take_hard(n):
                return False
        for pin in part.pins:
            tip = part.tip(pin)
            if tip is None:
                continue
            tag = tag_of(pin)
            if not t.take_own(tip, tag) or not t.take_own(part.escape(pin), tag):
                return False
            t.special.add(tip)
        stacked: set = set()
        # signal stubs first: a power symbol on a side pin needs room beside it and takes what is left
        for pin in sorted(part.pins, key=lambda p: p.role == "power" and p.net is not None and not self._crowded(part, p)):
            if pin.net is None:
                u = part.tip_u(pin)
                if pin.shape.type != "no_connect" and not pin.shape.hidden and u not in t.ncs and u not in self.ncs:
                    t.ncs.append(u)
                continue
            role = pin.role
            tip = part.tip(pin)
            key = (part.tip_u(pin), pin.net)
            if role in ("power", "label") and key in stacked:  # a pin stacked on another pin of the same net
                continue
            if role in ("power", "label"):
                stacked.add(key)
            if role == "power" and tip is not None and not pin.shape.hidden and not self._crowded(part, pin):
                pwr_idx[0] += 1
                if self.stage_power(t, part, pin, pwr_idx[0]):
                    continue
                pwr_idx[0] -= 1
                if strict:  # a rail pin without a power symbol: this position is no good
                    return False
                role = "label"
            if role == "wire" and tip is not None:
                esc = part.escape(pin)
                t.edges.append((pin.net, [tip, esc]))
                t.net_nodes.append((pin.net, [esc]))
                continue
            if not self.stage_label(t, part, pin, strict):
                return False
        return self.stage_fields(t, part, strict)

    def place(self, part: Part, pwr_idx: list[int], strict: bool = True) -> bool:
        t = Txn(self)
        if not self.stage_part(t, part, pwr_idx, strict):
            return False
        t.commit()
        self.parts.append(part)
        part.placed = True
        return True

    # ------------------------------------------------------------------ routing
    def astar(self, net: str, sources: set[Node], targets: set[Node], t: Txn | None = None, margin: int = 24,
              limit: int = MAX_EXPAND) -> list[Node] | None:
        """The cheapest orthogonal path from `sources` to `targets` over free nodes and nodes of `net`; `t` adds the
        nodes of a transaction that is not committed yet."""
        tl = sorted(targets)
        sl = sorted(sources)
        xs = [n[0] for n in sl] + [n[0] for n in tl]
        ys = [n[1] for n in sl] + [n[1] for n in tl]
        x0, x1, y0, y1 = min(xs) - margin, max(xs) + margin, min(ys) - margin, max(ys) + margin
        single = tl[0] if len(tl) == 1 else None
        heap: list = []
        best: dict = {}
        prev: dict = {}
        cnt = 0
        for s in sl:
            st = (s, -1)
            best[st] = 0.0
            prev[st] = None
            h = abs(s[0] - single[0]) + abs(s[1] - single[1]) if single else 0
            heapq.heappush(heap, (h, cnt, 0.0, st))
            cnt += 1
        dirs = (RIGHT, DOWN, LEFT, UP)
        occ = self.occ
        special = self.special
        if t is not None:
            special = special | t.special
            occ = _Overlay(self.occ, t)
        expanded = 0
        while heap:
            _, _, g, st = heapq.heappop(heap)
            if g > best.get(st, 1e18):
                continue
            n, di = st
            if n in targets and prev[st] is not None:
                path = []
                cur = st
                while cur is not None:
                    path.append(cur[0])
                    cur = prev[cur]
                path.reverse()
                return path
            expanded += 1
            if expanded > limit:
                return None
            for k, d in enumerate(dirs):
                m = (n[0] + d[0], n[1] + d[1])
                if not (x0 <= m[0] <= x1 and y0 <= m[1] <= y1):
                    continue
                o = occ.get(m)
                if o is not None and o != net:
                    continue
                if m in special and m not in targets:
                    continue
                c = 1.0 + (2.0 if di >= 0 and di != k else 0.0)
                for e in dirs:
                    o2 = occ.get((m[0] + e[0], m[1] + e[1]))
                    if o2 is not None and o2 != net and o2 != HALO:
                        c += 0.3
                        break
                ng = g + c
                nst = (m, k)
                if ng < best.get(nst, 1e18):
                    best[nst] = ng
                    prev[nst] = st
                    h = abs(m[0] - single[0]) + abs(m[1] - single[1]) if single else 0
                    heapq.heappush(heap, (ng + h, cnt, ng, nst))
                    cnt += 1
        return None

    def trees_of(self, pins: list[Pin]) -> list[Tree]:
        seen: dict[int, Tree] = {}
        for p in pins:
            tip = p.part.tip(p)
            tr = self.node_tree.get(tip) if tip is not None else None
            if tr is not None:
                seen[id(tr)] = tr
        return sorted(seen.values(), key=lambda t: min(t.nodes))

    def connect(self, net: str, pins: list[Pin], max_span: int) -> None:
        """Join the trees that hold `pins` of `net` with wires, as far as a clean route exists."""
        comps = self.trees_of(pins)
        if len(comps) < 2:
            return
        base = comps[0]
        rest = comps[1:]
        failed: list[Tree] = []
        while rest:
            def dist(c, base=base):
                return min(abs(a[0] - b[0]) + abs(a[1] - b[1]) for a in c.nodes for b in base.nodes)

            rest.sort(key=lambda c: (dist(c), min(c.nodes)))
            other = rest.pop(0)
            if dist(other) > max_span:
                failed.append(other)
                continue
            src = {n for n in base.nodes if n not in self.special}
            dst = {n for n in other.nodes if n not in self.special}
            path = self.astar(net, src, dst) if src and dst else None
            if path is not None and len(path) > 1.6 * dist(other) + 14:  # a long way round: a label is clearer
                path = None
            if path is None:
                failed.append(other)
                continue
            for n in path:
                self.occ[n] = net
            self.add_edges(net, path)
            base = self.node_tree[path[0]]
            rest = [c for c in rest if self.node_tree[min(c.nodes)] is not base]
            failed = [c for c in failed if self.node_tree[min(c.nodes)] is not base]

    # ------------------------------------------------------------------ name labels
    @staticmethod
    def _name_cands(nodes: set, edges: set, special: set) -> list:
        """Where a stub with the name label of a net can start: (node, direction), best first."""
        deg: dict[Node, int] = {}
        for a, b in edges:
            deg[a] = deg.get(a, 0) + 1
            deg[b] = deg.get(b, 0) + 1
        cands = []
        for n in sorted(nodes):
            if n in special:
                continue
            horiz = ((n[0] - 1, n[1]) in nodes) or ((n[0] + 1, n[1]) in nodes)
            vert = ((n[0], n[1] - 1) in nodes) or ((n[0], n[1] + 1) in nodes)
            for d in (RIGHT, LEFT, UP, DOWN):
                if (n[0] + d[0], n[1] + d[1]) in nodes:
                    continue
                straight = (d[1] == 0 and horiz and not vert) or (d[0] == 0 and vert and not horiz)
                perp = (d[1] != 0 and horiz) or (d[0] != 0 and vert)
                cands.append((deg.get(n, 0) > 2, not perp if len(nodes) > 3 else not straight, d[1] != 0, n, d))
        cands.sort()
        return [(n, d) for _, _, _, n, d in cands]

    def name_in(self, t: Txn, nodes: set, edges: set, net: str) -> bool:
        """A stub with a global label on a wire of `net` made of `nodes`, so that the wire carries the name of its net."""
        for n, d in self._name_cands(nodes, edges, self.special | t.special):
            for k in (1, 2, 4, 7, 11):
                if self.try_label(t, [(n[0] + d[0] * i, n[1] + d[1] * i) for i in range(k + 1)], d, net):
                    return True
        return False

    def name_tree(self, tree: Tree) -> bool:
        t = Txn(self)
        if self.name_in(t, tree.nodes, tree.edges, tree.net):
            t.commit()
            return True
        return False

    def name_path(self, t: Txn, net: str, path: list[Node]) -> bool:
        """Inside a transaction: the wire `path` joins a tree of `net` (or starts one); make sure it has a name label."""
        nodes, edges = set(path), {(a, b) if a < b else (b, a) for a, b in zip(path, path[1:])}
        for n in path:
            tr = self.node_tree.get(n)
            if tr is not None and tr.net == net:
                if self.named(tr):
                    return True
                nodes |= tr.nodes
                edges |= tr.edges
        if any(lb.net == net for lb in t.labels):
            return True
        return self.name_in(t, nodes, edges, net)

    def name_all(self, nets: set[str]) -> None:
        for tree in list(self.trees):
            if tree.net in nets and not self.named(tree):
                self.name_tree(tree)

    def unwire(self, net: str) -> None:
        """Take the wires of `net` away; each pin that was wired gets a stub with a label (the netlist stays the same)."""
        wired: dict[Node, tuple] = {}
        for part in self.parts:
            for pin in part.pins:
                tip = part.tip(pin)
                if pin.net == net and pin.role == "wire" and tip is not None:
                    wired[tip] = (part, pin)
        for tree in [t for t in self.trees if t.net == net and any(n in wired for n in t.nodes)]:
            self.trees.remove(tree)
            for n in tree.nodes:
                self.node_tree.pop(n, None)
            gone = [lb for lb in self.labels if lb.net == net and lb.x % G == 0 and lb.y % G == 0
                    and (lb.x // G, lb.y // G) in tree.nodes]
            for lb in gone:
                self.labels.remove(lb)
                anchor = (lb.x // G, lb.y // G)
                d = {0: RIGHT, 90: UP, 180: LEFT, 270: DOWN}[lb.angle]
                box, _ = self._label_geom(anchor, d, net)
                for n in box:
                    if self.occ.get(n) == HARD:
                        del self.occ[n]
                self.special.discard(anchor)
            for n in tree.nodes:
                if n not in self.special and self.occ.get(n) == net:
                    del self.occ[n]
        self.net_nodes.pop(net, None)
        for tip in sorted(wired):
            part, pin = wired[tip]
            t = Txn(self)
            self.stage_label(t, part, pin)
            t.commit()

    def settle(self, nets: set[str]) -> None:
        """Name every wired tree of `nets`; a net with a tree that cannot be named is drawn with labels on its pins."""
        self.name_all(nets)
        bad = sorted({tr.net for tr in self.trees if tr.net in nets and not self.named(tr)})
        for net in bad:
            self.unwire(net)

    def named(self, tree: Tree) -> bool:
        return any(lb.net == tree.net and lb.x % G == 0 and lb.y % G == 0 and (lb.x // G, lb.y // G) in tree.nodes
                   for lb in self.labels)

    # ------------------------------------------------------------------ finish, move, merge
    def finish(self) -> None:
        self.wires, self.junctions = [], []
        att: dict[Node, int] = {}
        for p in self.parts:
            for pin in p.pins:
                tip = p.tip(pin)
                if tip is not None and pin.net is not None:
                    att[tip] = att.get(tip, 0) + 1
        for ps in self.powers:
            att[ps.node] = att.get(ps.node, 0) + 1
        for lb in self.labels:
            if lb.x % G == 0 and lb.y % G == 0:
                n = (lb.x // G, lb.y // G)
                if n in self.special:
                    att[n] = att.get(n, 0) + 1
        for tree in sorted(self.trees, key=lambda t: min(t.nodes)):
            adj: dict[Node, list[Node]] = {}
            for a, b in tree.edges:
                adj.setdefault(a, []).append(b)
                adj.setdefault(b, []).append(a)
            for n in sorted(adj):
                if len(adj[n]) + att.get(n, 0) >= 3:
                    self.junctions.append(n)
            seen: set = set()
            for a, b in sorted(tree.edges):
                if (a, b) in seen:
                    continue
                d = (b[0] - a[0], b[1] - a[1])
                s, e = a, b
                seen.add((a, b))
                for end, sign in ((1, 1), (0, -1)):
                    while True:
                        cur = e if end else s
                        if len(adj[cur]) != 2 or att.get(cur, 0):
                            break
                        nxt = (cur[0] + sign * d[0], cur[1] + sign * d[1])
                        key = (cur, nxt) if cur < nxt else (nxt, cur)
                        if nxt not in adj[cur] or key in seen:
                            break
                        seen.add(key)
                        if end:
                            e = nxt
                        else:
                            s = nxt
                self.wires.append((s, e, tree.net))
        self.junctions = sorted(set(self.junctions))

    def absorb(self, other: Canvas, dx: int, dy: int, occ: bool = True) -> None:
        """Move everything of `other` by (dx, dy) nodes into this canvas (parts are moved in place)."""
        def sn(n):
            return (n[0] + dx, n[1] + dy)

        if occ:
            for n, v in other.occ.items():
                self.occ[sn(n)] = v
        for p in other.parts:
            p.gx += dx
            p.gy += dy
            self.parts.append(p)
        for tr in other.trees:
            nt = Tree(tr.net, {sn(n) for n in tr.nodes}, {(sn(a), sn(b)) for a, b in tr.edges})
            self.trees.append(nt)
            for n in nt.nodes:
                self.node_tree[n] = nt
        for net, ns in other.net_nodes.items():
            self.net_nodes.setdefault(net, set()).update(sn(n) for n in ns)
        for ps in other.powers:
            ps.node = sn(ps.node)
            if ps.text:
                ps.text = (ps.text[0] + dx * G, ps.text[1] + dy * G)
            self.powers.append(ps)
        for lb in other.labels:
            lb.x += dx * G
            lb.y += dy * G
            self.labels.append(lb)
        self.ncs += [(x + dx * G, y + dy * G) for x, y in other.ncs]
        for k, f in other.fields.items():
            if f.ref_at:
                f.ref_at = (f.ref_at[0] + dx * G, f.ref_at[1] + dy * G)
            if f.val_at:
                f.val_at = (f.val_at[0] + dx * G, f.val_at[1] + dy * G)
            self.fields[k] = f
        self.special |= {sn(n) for n in other.special}
        self.pins_done += other.pins_done
        self.crowded += other.crowded

    def bbox(self) -> tuple[int, int, int, int]:
        xs = [n[0] for n in self.occ]
        ys = [n[1] for n in self.occ]
        for p in self.parts:
            x0, y0, x1, y1 = p.rect_abs()
            xs += [x0 // G - 1, -(-x1 // G) + 1]
            ys += [y0 // G - 1, -(-y1 // G) + 1]
        for lb in self.labels:  # the text of a label on an off-grid pin is not in `occ`
            n = label_nodes(lb.net)
            d = {0: RIGHT, 90: UP, 180: LEFT, 270: DOWN}[lb.angle]
            ax, ay = lb.x / G, lb.y / G
            xs += [math.floor(ax + d[0] * n) - 1, math.ceil(ax + d[0] * n) + 1, math.floor(ax) - 1]
            ys += [math.floor(ay + d[1] * n) - 1, math.ceil(ay + d[1] * n) + 1, math.floor(ay) - 1]
        return min(xs), min(ys), max(xs), max(ys)
