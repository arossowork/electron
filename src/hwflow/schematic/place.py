"""Placement of the schematic: clusters around anchors, clusters into group blocks.

An anchor is a part with three or more pins, a connector or a battery. A satellite is a one- or two-pin part (resistor,
capacitor, diode, test point, ...). Satellites grow outward from an anchor pin along the signal nets, rotated so that the
pin on the shared net faces the part it hangs from: series parts continue the run, shunt parts to a supply rail stand
upright (rail end up for a positive rail, down for ground). Each cluster is drawn completely on its own canvas (parts,
texts, power symbols, label stubs, wires) before it is moved; clusters are ranked left to right by the pin sides of the
nets between them, shelf-packed into the group, and the nets between clusters are wired last.
Everything is deterministic: no randomness, no iteration over sets of strings.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass

from ..core.design import natkey
from .canvas import Canvas, Txn, l_path
from .geom import DOWN, G, LEFT, RIGHT, UP, text_width
from .model import Node, Part, Pin, orient_of

ANCHOR_KINDS = {"J", "P", "CN", "BT", "X", "MH", "H"}
MAX_SPAN = 45  # nodes: the longest wire between two parts of a net


@dataclass
class Port:
    part: Part
    pin: Pin
    node: Node  # the escape node: first grid node beyond the pin tip
    run: tuple[int, int]  # direction in which series satellites continue


def _rot_for(part: Part, pin: Pin, want: tuple[int, int]) -> tuple[int, str | None] | None:
    for rot in (0, 90, 180, 270):
        if orient_of(part.shape, rot, None).pins[pin.num][1] == want:
            return rot, None
    return None


_WINDOW = 14
_OFFS = [(i, j) for i in range(-_WINDOW, _WINDOW + 1) for j in range(-_WINDOW, _WINDOW + 1)]


def _cost(di: int, dj: int, run: tuple[int, int], min_along: int) -> float | None:
    along = di * run[0] + dj * run[1]
    cross = abs(dj) if run[0] else abs(di)
    if along < min_along:
        return None
    return along + 2.5 * cross + (2.0 if cross else 0.0)


def _bends(path: list) -> int:
    return sum(1 for p, q, r in zip(path, path[1:], path[2:]) if (q[0] - p[0], q[1] - p[1]) != (r[0] - q[0], r[1] - q[1]))


def _ordered_pins(part: Part) -> list[Pin]:
    side_ix = {"L": 0, "R": 1, "T": 2, "B": 3}

    def key(p: Pin):
        t = part.orient.pins[p.num][0]
        s = part.side(p)
        return (side_ix[s], t[1] if s in ("L", "R") else t[0], natkey(p.num))

    return sorted((p for p in part.pins if part.orient.pins[p.num][2]), key=key)


class Cluster:
    def __init__(self, rails):
        self.cv = Canvas(rails)
        self.anchor: Part | None = None
        self.rank = 0
        self.order: tuple = ()
        self.ox = 0
        self.oy = 0
        self.box = (0, 0, 0, 0)

    @property
    def parts(self) -> list[Part]:
        return self.cv.parts


class Grower:
    def __init__(self, rails, parts: list[Part], pwr: list[int]):
        self.rails = rails
        self.sats = {p.key: p for p in parts if p.sat}
        self.unplaced: dict = dict(self.sats)
        self.by_net: dict[str, list[Part]] = {}
        self.pwr = pwr
        self.bridged: dict = {}  # satellite key -> both pins were wired when it was placed
        for p in sorted(self.sats.values(), key=lambda p: natkey(p.ref)):
            for pin in p.pins:
                if pin.net and pin.role == "wire":
                    lst = self.by_net.setdefault(pin.net, [])
                    if p not in lst:
                        lst.append(p)

    def _is_shunt(self, sat: Part, net: str) -> bool:
        other = [p for p in sat.pins if p.net != net]
        return bool(other) and self.rails.get(other[0].net) is not None

    # -- one satellite at a port
    def attach(self, cv: Canvas, port: Port, sat: Part) -> bool:
        """Place `sat` next to `port` with a wire from the port to its pin on the port's net. A part whose other pin
        is on a net that already has a wire in this cluster (a feedback resistor, a bridging capacitor) is placed so
        that this pin is wired too, when a clean position exists; otherwise only the first pin is wired here."""
        net = port.pin.net
        a = next(p for p in sat.pins if p.net == net and p.role == "wire")
        b = next((p for p in sat.pins if p is not a), None)
        fk = self.rails.get(b.net) if b is not None else None
        side = port.part.side(port.pin)
        if fk in ("ground", "neg"):
            want, shunt = UP, True
        elif fk == "pos":
            want, shunt = DOWN, True
        else:
            want, shunt = (-port.run[0], -port.run[1]), False
        run = port.part.out(port.pin) if shunt and side in ("T", "B") else port.run
        exact = _rot_for(sat, a, want)
        rots = ([exact[0]] if exact else []) + [r for r in (0, 90, 180, 270) if not exact or r != exact[0]]
        offs = sorted((c, di, dj) for di, dj in _OFFS for c in [_cost(di, dj, run, 2 if shunt else 1)] if c is not None)
        sources = set(cv.net_nodes.get(net, ())) | {port.node}
        bsrc = sorted(cv.net_nodes.get(b.net, ())) if b is not None and b.role == "wire" and b.net else []
        bridge_ok = bool(bsrc) and not shunt
        for strict in (True,):  # no room without overlapping a text: the part starts a cluster of its own instead
            for bridge in ((True, False) if bridge_ok else (False,)):
                cands = []
                for ri, rot in enumerate(rots):
                    sat.rot, sat.mir = rot, None
                    ao = sat.orient.pins[a.num]
                    if not ao[2]:
                        continue
                    pen = 0 if ri == 0 and exact else (3 if bridge else 8)
                    aoff = (ao[0][0] // G + ao[1][0], ao[0][1] // G + ao[1][1])
                    boff = None
                    if bridge:
                        bo = sat.orient.pins[b.num]
                        if not bo[2]:
                            continue
                        boff = (bo[0][0] // G + bo[1][0], bo[0][1] // G + bo[1][1])
                    for c, di, dj in offs:
                        ea = (port.node[0] + di, port.node[1] + dj)
                        tot = c + pen
                        near = 0.0
                        if bridge:
                            eb = (ea[0] + boff[0] - aoff[0], ea[1] + boff[1] - aoff[1])
                            near = min(abs(eb[0] - n[0]) + abs(eb[1] - n[1]) for n in bsrc)
                            if near > MAX_SPAN:
                                continue
                            tot += 0.8 * near
                        if tot > 70:
                            continue
                        cands.append((tot, near if bridge else 0.0, di, dj, rot))
                cands.sort()
                best = None
                tried = 0
                for tot, near, di, dj, rot in cands:
                    if best is not None and (tot >= best[0] or tried >= 24):
                        break
                    t = self._stage(cv, sat, a, b if bridge else None, port, sources, bsrc, di, dj, rot, strict)
                    if t is None:
                        continue
                    txn, pb = t
                    if not bridge:
                        best = (tot, di, dj, rot)
                        break
                    tried += 1
                    real = tot - 0.8 * near + 0.8 * (len(pb) - 1) + 1.5 * _bends(pb)
                    if best is None or real < best[0]:
                        best = (real, di, dj, rot)
                if best is not None:
                    _, di, dj, rot = best
                    txn, _pb = self._stage(cv, sat, a, b if bridge else None, port, sources, bsrc, di, dj, rot, strict)
                    txn.commit()
                    cv.parts.append(sat)
                    sat.placed = True
                    self.bridged[sat.key] = bridge
                    return True
            if not strict:
                break
        sat.placed = False
        return False

    def _stage(self, cv: Canvas, sat: Part, a: Pin, b: Pin | None, port: Port, sources: set, bsrc: list, di: int,
               dj: int, rot: int, strict: bool):
        """The transaction that places `sat` at an offset from the port with its wires, and the wire to pin `b` (or
        None) when it fits; else None. Nothing is drawn."""
        sat.rot, sat.mir = rot, None
        ao = sat.orient.pins[a.num]
        ea = (port.node[0] + di, port.node[1] + dj)
        sat.gx, sat.gy = ea[0] - (ao[0][0] // G + ao[1][0]), ea[1] - (ao[0][1] // G + ao[1][1])
        t = Txn(cv)
        if not cv.stage_part(t, sat, self.pwr, strict):
            return None
        if not self._wire(t, a.net, sources, ea, cv):
            return None
        pb: list = []
        if b is not None:
            eb = sat.escape(b)
            if eb is None:
                return None
            n0 = len(t.edges)
            if not self._wire(t, b.net, set(bsrc), eb, cv):
                return None
            pb = next(nodes for net, nodes in t.edges[n0:] if net == b.net)
        return t, pb

    @staticmethod
    def _wire(t: Txn, net: str, sources: set, end: Node, cv: Canvas) -> bool:
        """An L-shaped wire from the nearest of `sources` to `end`, inside the transaction `t`, and room for the label
        that names the wire."""
        srcs = sorted(sources, key=lambda n: (abs(n[0] - end[0]) + abs(n[1] - end[1]), n))[:3]
        for s in srcs:
            for hf in ((True, False) if s[0] != end[0] and s[1] != end[1] else (True,)):
                m = t.mark()
                cand = l_path(s, end, hf)
                if all(t.take_own(n, net) for n in cand):
                    t.edges.append((net, cand))
                    t.net_nodes.append((net, cand))
                    if cv.name_path(t, net, cand):
                        return True
                t.reset(m)
        return False

    def grow(self, cl: Cluster, anchor: Part) -> None:
        cv = cl.cv
        queue: deque[Port] = deque()
        for pin in _ordered_pins(anchor):
            if pin.role != "wire":
                continue
            run = {"L": LEFT, "R": RIGHT}.get(anchor.side(pin), RIGHT)
            queue.append(Port(anchor, pin, anchor.escape(pin), run))
        while queue:
            port = queue.popleft()
            # shunts to a rail first: they hang off the near end of the run, series parts continue beyond them
            sats = sorted(self.by_net.get(port.pin.net, []), key=lambda s: (not self._is_shunt(s, port.pin.net), 0))
            for sat in sats:
                if sat.key not in self.unplaced:
                    continue
                if self.attach(cv, port, sat):
                    del self.unplaced[sat.key]
                    for b in sat.pins:
                        if self.bridged.get(sat.key):
                            break
                        if b.net != port.pin.net and b.role == "wire" and sat.escape(b) is not None:
                            queue.append(Port(sat, b, sat.escape(b), port.run))

    def place_free(self, cl: Cluster, sat: Part, near: Node) -> bool:
        """A satellite between two rails near `near`: upright, the positive rail up."""
        order = sorted(sat.pins, key=lambda p: (self.rails.get(p.net) in ("ground", "neg"), p.num))
        rot = _rot_for(sat, order[0], UP)
        if rot is None or not sat.orient.pins[order[0].num][2]:
            return False
        sat.rot, sat.mir = rot
        for strict in (True,):
            for di, dj in sorted(_OFFS, key=lambda o: (abs(o[0]) + abs(o[1]), o)):
                sat.gx, sat.gy = near[0] + di, near[1] + dj
                if cl.cv.place(sat, self.pwr, strict):
                    return True
        return False


def _orient_anchor(part: Part) -> None:
    """Connectors face the circuit: pins to the right."""
    part.rot, part.mir = 0, None
    if part.comp.kind in ("J", "P", "CN") and part.pins:
        left = sum(1 for p in part.pins if part.out(p) == LEFT)
        right = sum(1 for p in part.pins if part.out(p) == RIGHT)
        if left > right:
            part.mir = "y"


def layout_group(rails, parts: list[Part], pwr: list[int]) -> list[Cluster]:
    """The clusters of one group, each drawn on its own canvas, ranked and ordered."""
    g = Grower(rails, parts, pwr)
    anchors = sorted((p for p in parts if not p.sat), key=lambda p: (natkey(p.ref), p.unit))
    clusters: list[Cluster] = []

    def new_cluster(anchor: Part) -> Cluster:
        cl = Cluster(rails)
        cl.anchor = anchor
        _orient_anchor(anchor)
        anchor.gx = anchor.gy = 0
        if not cl.cv.place(anchor, g.pwr, strict=False):
            raise RuntimeError(f"schematic: {anchor.ref} does not fit on an empty page")
        g.grow(cl, anchor)
        return cl

    for a in anchors:
        clusters.append(new_cluster(a))
    # satellites between two rails: next to an anchor pin on one of the rails
    counts: dict[int, int] = {}
    for s in sorted(g.unplaced.values(), key=lambda p: natkey(p.ref)):
        nets = [p.net for p in s.pins if p.net]
        if not nets or not all(n in rails for n in nets):
            continue
        best = None
        for ci, cl in enumerate(clusters):
            if cl.anchor is None:
                continue
            for pin in cl.anchor.pins:
                if pin.net in nets and cl.anchor.tip(pin) is not None:
                    key = (rails.get(pin.net) in ("ground", "neg"), counts.get(ci, 0), ci)
                    if best is None or key < best[0]:
                        best = (key, ci, pin)
        if best is None:
            continue
        _, ci, pin = best
        if g.place_free(clusters[ci], s, clusters[ci].anchor.escape(pin)):
            del g.unplaced[s.key]
            counts[ci] = counts.get(ci, 0) + 1
    # what is left starts clusters of its own
    while g.unplaced:
        s = sorted(g.unplaced.values(), key=lambda p: natkey(p.ref))[0]
        del g.unplaced[s.key]
        s.sat = False
        clusters.append(new_cluster(s))
        s.sat = True
    return clusters


def rank_clusters(rails, clusters: list[Cluster]) -> None:
    """Rank: a pin facing right meets a pin facing left on a net, so the first cluster is left of the second."""
    where: dict = {}
    for ci, cl in enumerate(clusters):
        for p in cl.parts:
            for pin in p.pins:
                if pin.net and pin.net not in rails and p.tip(pin) is not None:
                    where.setdefault(pin.net, []).append((ci, p.out(pin)))
    succ: dict[int, set[int]] = {}
    for net in sorted(where):
        for ci, di in where[net]:
            for cj, dj in where[net]:
                if ci != cj and di == RIGHT and dj == LEFT:
                    succ.setdefault(ci, set()).add(cj)
    n = len(clusters)
    rank = [0] * n
    state = [0] * n

    def visit(i: int) -> None:
        state[i] = 1
        for j in sorted(succ.get(i, ())):
            if state[j] == 1:
                continue  # a feedback edge
            rank[j] = max(rank[j], rank[i] + 1)
            if state[j] == 0:
                visit(j)
        state[i] = 2

    has_pred = {j for s in succ.values() for j in s}
    for i in range(n):
        if state[i] == 0 and i not in has_pred:
            visit(i)
    for i in range(n):
        if state[i] == 0:
            visit(i)
    for i, cl in enumerate(clusters):
        cl.rank = rank[i]
        a = cl.anchor
        cl.order = (rank[i], natkey(a.ref), a.unit)
    clusters.sort(key=lambda c: c.order)


def pack_group(clusters: list[Cluster], title_w: int) -> tuple[int, int]:
    """Shelf-pack the clusters (frames moved into one group frame, y down). Returns the size in nodes."""
    gap_x, gap_y = 4, 3
    for cl in clusters:
        cl.box = cl.cv.bbox()
    sizes = [(c.box[2] - c.box[0] + 1, c.box[3] - c.box[1] + 1) for c in clusters]
    area = sum((w + gap_x) * (h + gap_y) for w, h in sizes)
    widest = max((w for w, _ in sizes), default=10)
    target = max(widest, int(math.sqrt(area * 1.7)), title_w)
    target = min(target, max(widest, 180))
    x = y = row_h = 0
    width = 0
    for cl, (w, h) in zip(clusters, sizes):
        if x and x + w > target:
            x, y, row_h = 0, y + row_h + gap_y, 0
        cl.ox, cl.oy = x - cl.box[0], y - cl.box[1]
        x += w + gap_x
        row_h = max(row_h, h)
        width = max(width, x - gap_x)
    return max(width, title_w), y + row_h


def place_group(rails, parts: list[Part], title: str, pwr: list[int]) -> tuple[Canvas, int, int]:
    """Lay out and wire a group. Returns its canvas (group frame, content from (0, 0)) and the content size."""
    clusters = layout_group(rails, parts, pwr)
    # nets of 'wire' pins: join what each cluster holds, name the nets that stay in one cluster
    by_net: dict[str, list[Pin]] = {}
    for p in parts:
        for pin in p.pins:
            if pin.role == "wire" and pin.net and p.tip(pin) is not None and p.placed:
                by_net.setdefault(pin.net, []).append(pin)
    for cl in clusters:
        mine = {id(p) for p in cl.parts}
        local = set()
        for net in sorted(by_net):
            pins = [x for x in by_net[net] if id(x.part) in mine]
            if not pins:
                continue
            cl.cv.connect(net, pins, MAX_SPAN)
            if len(pins) == len(by_net[net]):
                local.add(net)
        cl.cv.settle(local)
    rank_clusters(rails, clusters)
    tw = text_width(title.upper(), 2.0) // G + 2
    w, h = pack_group(clusters, tw)
    cv = Canvas(rails)
    for cl in clusters:
        cv.absorb(cl.cv, cl.ox, cl.oy)
    home = {id(p): i for i, cl in enumerate(clusters) for p in cl.parts}
    spanning = {net for net, pins in by_net.items() if len({home[id(x.part)] for x in pins}) > 1}
    for net in sorted(spanning, key=lambda n: (len(by_net[n]), n)):
        cv.connect(net, by_net[net], MAX_SPAN)
    cv.settle(spanning)
    x0, y0, x1, y1 = cv.bbox()  # the stubs of the names between clusters may stick out of the packed area
    dx, dy = -min(0, x0), -min(0, y0)
    if dx or dy:
        moved = Canvas(rails)
        moved.absorb(cv, dx, dy)
        cv = moved
    return cv, max(w + dx, x1 + dx + 1), max(h + dy, y1 + dy + 1)


_ = (math, Node)
