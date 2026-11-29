"""The plan of a schematic: parts with a pose on the page, group frames, the page size and the net classes."""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..core.design import Design, natkey
from .canvas import Canvas
from .geom import G, shape_of, text_width
from .model import Part, Pin, orient_of
from .place import ANCHOR_KINDS, place_group

PAPERS = (("A4", 297, 210), ("A3", 420, 297), ("A2", 594, 420), ("A1", 841, 594), ("A0", 1189, 841))
MARGIN_MM = 22.0  # sheet frame and breathing room
TITLE_BLOCK_MM = 50.0  # the title block sits in the lower right corner of the sheet
TITLE_ROWS = 5  # nodes above the content of a group frame: the title text
PAD = 3  # nodes of padding inside a group frame
GROUP_GAP = 6
MAX_WIRED_PINS = 6  # a net with more pins in a group is drawn with labels

_RAIL_NAME = re.compile(r"^[+-]?\d+(\.\d+)?V\d*$|^V(CC|DD|EE|SS|BUS|BAT)\w*$", re.I)


class Rails:
    """Which nets are drawn with power symbols, and which way each one points: ground, pos or neg."""

    def __init__(self, kinds: dict[str, str]):
        self.kinds = kinds

    def get(self, net: str | None) -> str | None:
        return self.kinds.get(net) if net else None

    def __contains__(self, net) -> bool:
        return net in self.kinds


@dataclass
class Group:
    name: str
    parts: list[Part]
    cv: Canvas | None = None
    w: int = 0  # nodes, content only
    h: int = 0
    x: int = 0  # frame top-left on the page, nodes
    y: int = 0
    fw: int = 0
    fh: int = 0


@dataclass
class Plan:
    design: Design
    parts: list[Part]
    groups: list[Group]
    rails: Rails
    flags: list[str]  # nets that carry a PWR_FLAG
    flag_box: tuple[int, int, int, int] | None  # frame x, y, w, h in nodes
    paper: tuple[str, float, float]
    nets: dict
    cv: Canvas


def rail_kinds(design: Design, libs) -> dict[str, str]:
    """Nets drawn with a power symbol: ground nets, and supply rails that a power output drives or that a power input
    loads (a net of passive pins only keeps labels: a power symbol there would add an ERC error)."""
    ground = design.ground_nets()
    kinds: dict[str, str] = {}
    for net, conns in design.nets().items():
        types: list[str] = []
        for ref, pin in conns:
            s = libs.symbol(design.components[ref].get("symbol"))
            types += [p["type"] for p in s["pins"] if p["number"] == pin]
        if net in ground:
            kinds[net] = "ground"
            continue
        info = design.net_info(net)
        looks_power = info.get("class") == "power" or (not info.get("class") and _RAIL_NAME.match(net))
        if looks_power and ("power_in" in types or "power_out" in types):
            kinds[net] = "neg" if net.startswith("-") or net.upper().startswith("VEE") else "pos"
    return kinds


def make_parts(design: Design, libs) -> list[Part]:
    parts: list[Part] = []
    shapes: dict = {}
    for c in sorted(design.components.values(), key=lambda c: natkey(c.ref)):
        if c.get("virtual"):
            continue
        sym = libs.symbol(c.get("symbol"))
        nc = {str(x) for x in (c.get("nc") or [])}
        for unit in sym["units"]:
            key = (c.get("symbol"), unit)
            if key not in shapes:
                shapes[key] = shape_of(sym, unit)
            part = Part(c.ref, unit, c, sym, shapes[key], c.get("group") or "main")
            for ps in part.shape.pins:
                net = c.pins.get(ps.number)
                if net is None or ps.number in nc or net.upper() == "NC":
                    net = None
                part.pins.append(Pin(part, ps, net))
            parts.append(part)
    for p in parts:
        visible = [x for x in p.pins if not x.shape.hidden]
        if p.comp.kind in ANCHOR_KINDS or not 1 <= len(visible) <= 2 or len(p.pins) != len(visible):
            continue
        o = orient_of(p.shape, 0, None)
        if not all(o.pins[x.num][2] for x in visible):
            continue
        if len(visible) == 2:
            d0, d1 = (o.pins[x.num][1] for x in visible)
            if d0 != (-d1[0], -d1[1]):
                continue
        p.sat = True
    return parts


def assign_roles(parts: list[Part], rails: Rails) -> None:
    """Every pin gets a role: power (a symbol), wire (drawn to the other pins of its net in the group) or label."""
    by: dict = {}
    for p in parts:
        for pin in p.pins:
            if pin.net and pin.net not in rails:
                by.setdefault((p.group, pin.net), []).append(pin)
    for p in parts:
        for pin in p.pins:
            if pin.net is None:
                continue
            if pin.net in rails:
                pin.role = "power"
                continue
            if pin.shape.hidden or not p.orient.pins[pin.num][2] or p.comp.kind == "TP":
                pin.role = "label"  # a test point only carries the name of its net
                continue
            mates = [q for q in by[(p.group, pin.net)] if q is not pin]
            pin.role = "wire" if 1 <= len(mates) < MAX_WIRED_PINS else "label"


def flag_nets(design: Design, libs, rails: Rails) -> list[str]:
    """Nets that carry a PWR_FLAG: ground, a net with a power symbol or power input pin and no power output."""
    out = []
    ground = design.ground_nets()
    for net, conns in design.nets().items():
        types = []
        for ref, pin in conns:
            s = libs.symbol(design.components[ref].get("symbol"))
            types += [p["type"] for p in s["pins"] if p["number"] == pin]
        if "power_out" in types:
            continue
        if net in ground or "power_in" in types:
            out.append(net)
    return out


def _paper_fit(groups: list[Group], width_mm: float) -> tuple[bool, int, int]:
    """Shelf-pack the group frames into `width_mm`; returns (fits, used width, used height) in nodes."""
    limit = int((width_mm - 2 * MARGIN_MM) / (G / 10000))
    x = y = row_h = used_w = 0
    for g in groups:
        if x and x + g.fw > limit:
            x, y, row_h = 0, y + row_h + GROUP_GAP, 0
        g.x, g.y = x, y
        x += g.fw + GROUP_GAP
        used_w = max(used_w, x - GROUP_GAP)
        row_h = max(row_h, g.fh)
    return used_w <= limit, used_w, y + row_h


def build_plan(design: Design, libs, wires: bool = True) -> Plan:
    parts = make_parts(design, libs)
    rails = Rails(rail_kinds(design, libs))
    assign_roles(parts, rails)
    if not wires:
        for p in parts:
            for pin in p.pins:
                if pin.role == "wire":
                    pin.role = "label"
    order: list[str] = []
    by_group: dict[str, list[Part]] = {}
    for p in parts:
        if p.group not in by_group:
            order.append(p.group)
        by_group.setdefault(p.group, []).append(p)
    pwr = [0]
    groups = []
    for name in order:
        g = Group(name, by_group[name])
        g.cv, g.w, g.h = place_group(rails, g.parts, name, pwr)
        g.fw, g.fh = g.w + 2 * PAD, g.h + TITLE_ROWS + 2 * PAD
        groups.append(g)
    flags = flag_nets(design, libs, rails)
    flag_group = None
    if flags:
        per_row = 6
        cell = max(8, max(text_width(n) for n in flags) // G + 4)
        rows = -(-len(flags) // per_row)
        flag_group = Group("ERC flags", [], None, min(per_row, len(flags)) * cell, rows * 9)
        flag_group.fw, flag_group.fh = flag_group.w + 2 * PAD, flag_group.h + TITLE_ROWS + 2 * PAD
        groups.append(flag_group)
    # the smallest standard sheet that holds the frames; else a user sheet as wide as A0
    paper = None
    for name, w, h in PAPERS:
        ok, _, uh = _paper_fit(groups, w)
        usable_h = int((h - 2 * MARGIN_MM - TITLE_BLOCK_MM) / (G / 10000))
        if ok and uh <= usable_h:
            paper = (name, float(w), float(h))
            break
    if paper is None:
        w = PAPERS[-1][1]
        _, uw, uh = _paper_fit(groups, w)
        width = max(float(w), float(int(uw * G / 10000 + 2 * MARGIN_MM) + 2))
        paper = ("User", width, float(int(uh * G / 10000 + 2 * MARGIN_MM + TITLE_BLOCK_MM) + 1))
    off = int(MARGIN_MM / (G / 10000)) + 1
    page = Canvas(rails)
    for g in groups:
        g.x += off
        g.y += off
        if g.cv is not None:
            page.absorb(g.cv, g.x + PAD, g.y + PAD + TITLE_ROWS, occ=False)
    page.finish()
    box = (flag_group.x, flag_group.y, flag_group.fw, flag_group.fh) if flag_group else None
    nets: dict[str, list[Pin]] = {}
    for p in parts:
        for pin in p.pins:
            if pin.net:
                nets.setdefault(pin.net, []).append(pin)
    return Plan(design, parts, [g for g in groups if g is not flag_group], rails, flags, box, paper, nets, page)
