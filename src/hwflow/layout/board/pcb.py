"""KiCad PCB generation, Specctra DSN export, Freerouting run and SES import."""

from __future__ import annotations

import copy
import math
import re
import uuid
from pathlib import Path

from shapely.geometry import Polygon, box

from ...core import sexpr
from ...core.design import Design
from ...core.current import current_width_mm, ipc2221_width_mm  # noqa: F401 - re-exported
from ...core.geometry import Part, cu_layers, rot
from .routing import pad_layers
from ...core.sexpr import Q

PCB_VERSION = "20241229"


def uid() -> Q:
    return Q(str(uuid.uuid4()))


# ------------------------------------------------------------------ track sizing

def net_classes(design: Design) -> dict[str, dict]:
    """net -> {width, clearance, class}, and min_width for a net with `min_width_mm` (net_min_widths). The width is
    at least min_width_mm."""
    b = design.board
    out = {}
    for net in design.nets():
        info = design.net_info(net)
        w = float(info.get("width_mm", b["track_mm"]))
        if info.get("current_a"):
            w = max(w, round(ipc2221_width_mm(float(info["current_a"]), b["copper_oz"]) + 0.049, 1))
        if info.get("class") == "power":
            w = max(w, float(b.get("power_track_mm", 0.4)))
        w = max(w, (getattr(design, "budget_widths", None) or {}).get(net, 0.0))  # budgets.widths, set by the layout stage
        # min_width_mm: the narrowest copper the net may have, so never a class width under it (a net with only
        # min_width_mm routed at the board track width: L 0.4 mm against 1.0 mm)
        w = max(w, float(info.get("min_width_mm") or 0.0), float(info.get("min_width_inner_mm") or 0.0))
        out[net] = {"width": w, "clearance": float(info.get("clearance_mm", b["clearance_mm"])),
                    "class": info.get("class", "signal")}
        if info.get("min_width_mm") is not None:
            out[net]["min_width"] = float(info["min_width_mm"])
        if info.get("min_width_inner_mm") is not None:  # the net's tracks on In*.Cu (its routing width is at least this)
            out[net]["min_width_inner"] = float(info["min_width_inner_mm"])
    return out


def net_inner_min_widths(design: Design) -> dict[str, float]:
    """`nets.<name>.min_width_inner_mm`: the narrowest copper the net may have on an inner layer (In*.Cu), where the
    inner copper weight needs more width than `min_width_mm` (outer layers); the nets that set it."""
    return {n: c["min_width_inner"] for n, c in net_classes(design).items() if "min_width_inner" in c}


def net_min_widths(design: Design) -> dict[str, float]:
    """`nets.<name>.min_width_mm`: the narrowest copper the net may have (no neck under it; a narrower track fails the
    layout), for the nets that set it."""
    return {n: c["min_width"] for n, c in net_classes(design).items() if "min_width" in c}


# ------------------------------------------------------------------ board writer

def _layers(n: int) -> list:
    cu = [[0, Q("F.Cu"), "signal"]]
    if n == 4:
        cu += [[4, Q("In1.Cu"), "signal"], [6, Q("In2.Cu"), "signal"]]
    cu += [[2, Q("B.Cu"), "signal"]]
    tech = [[9, Q("F.Adhes"), "user", Q("F.Adhesive")], [11, Q("B.Adhes"), "user", Q("B.Adhesive")],
            [13, Q("F.Paste"), "user"], [15, Q("B.Paste"), "user"],
            [5, Q("F.SilkS"), "user", Q("F.Silkscreen")], [7, Q("B.SilkS"), "user", Q("B.Silkscreen")],
            [1, Q("F.Mask"), "user"], [3, Q("B.Mask"), "user"],
            [17, Q("Dwgs.User"), "user", Q("User.Drawings")], [19, Q("Cmts.User"), "user", Q("User.Comments")],
            [25, Q("Edge.Cuts"), "user"], [27, Q("Margin"), "user"],
            [31, Q("F.CrtYd"), "user", Q("F.Courtyard")], [29, Q("B.CrtYd"), "user", Q("B.Courtyard")],
            [35, Q("F.Fab"), "user"], [33, Q("B.Fab"), "user"]]
    return ["layers"] + cu + tech


def net_layers(design: Design) -> dict[str, list[str]]:
    """`nets.<name>.layers`: the copper layers the router may use for that net (KiCad names, globs like In*.Cu), for
    the nets that set it, in board order. A name no copper layer of the board matches is dropped (design check
    reports it)."""
    import fnmatch
    copper = cu_layers(int(design.board["layers"]))
    out = {}
    for n, i in (design.raw.get("nets") or {}).items():
        pats = (i or {}).get("layers")
        if pats is None:
            continue
        pats = [pats] if isinstance(pats, str) else list(pats) if isinstance(pats, (list, tuple)) else []
        out[n] = [L for L in copper if any(fnmatch.fnmatchcase(L, str(p)) for p in pats)]
    return out


def _quote_tokens(node: list) -> None:
    """Quote pad numbers and layer names in place. Older KiCad libraries write `(pad 1 smd ..)` and
    `(layers F.Cu F.Mask)` unquoted; KiCad reads both, but the router's board parser only finds quoted pad numbers
    and silently drops those pads (IC pads vanish from the router's view and nets come out unconnected)."""
    head = node[0] if node else None
    if head == "pad" and len(node) > 1 and not isinstance(node[1], list):
        node[1] = Q(str(node[1]))
    if head in ("layer", "layers"):
        for i in range(1, len(node)):
            if not isinstance(node[i], list) and not (head == "layer" and str(node[i]) == "knockout"):
                node[i] = Q(str(node[i]))  # `(layer "F.SilkS" knockout)`: the flag stays a bare word
    for x in node:
        if isinstance(x, list):
            _quote_tokens(x)


def isolation_keepoff(design: Design) -> dict[str, float]:
    """net -> the largest distance a `board.isolation` group asks of it (max of clearance_mm and creepage_mm)."""
    out: dict[str, float] = {}
    for g in isolation_groups(design):
        keep = pour_keepoff_mm(g)
        for n in g["members"] if keep is not None else []:
            out[n] = max(out.get(n, 0.0), keep)
    return out


def _drop_local_clearance(node: list, need: float) -> list:
    """`node` (a footprint or a pad) without a local `(clearance x)` override below `need`. KiCad ranks a pad's or
    footprint's local clearance above every custom rule, for DRC and the zone filler alike, so a library footprint
    with `(clearance 0.2)` (KiCad's SO-4 optocouplers, for one) lets a pour reach an isolation member pad at 0.2 mm
    while the group's clearance rule reports nothing; only the creepage rule, which no local override touches, fails."""
    return [x for x in node if not (isinstance(x, list) and len(x) == 2 and x[0] == "clearance"
                                    and float(x[1]) < need - 1e-9)]


def _closed_courtyards(t: list) -> list:
    """A courtyard whose lines and arcs do not close into outlines (KiCad malformed_courtyard: a rectangle with a
    stray line across it, an antenna marking drawn on F.CrtYd) becomes its bounding rectangle, the box the placer
    holds the part by: DRC then tests the courtyard the placement kept clear. Closed shapes (rect, circle, poly)
    and closed outlines are left as they are."""
    from ...core.libs import _arc_extremes
    for layer in ("F.CrtYd", "B.CrtYd"):
        items = [g for g in t[2:] if isinstance(g, list) and g and g[0] in ("fp_line", "fp_arc", "fp_rect", "fp_circle",
                                                                            "fp_poly") and str(sexpr.value(g, "layer", "")) == layer]
        segs = [g for g in items if g[0] in ("fp_line", "fp_arc")]
        if not segs:
            continue
        ends: dict = {}
        for g in segs:
            for k in ("start", "end"):
                e = sexpr.find(g, k)
                key = (round(float(e[1]), 3), round(float(e[2]), 3))
                ends[key] = ends.get(key, 0) + 1
        if all(n == 2 for n in ends.values()):
            continue
        xs, ys = [], []
        for g in items:
            pts = [(float(e[1]), float(e[2])) for k in ("start", "end", "mid", "center") if (e := sexpr.find(g, k))]
            pts += [(float(xy[1]), float(xy[2])) for xy in sexpr.find_all(sexpr.find(g, "pts") or [], "xy")]
            if g[0] == "fp_arc" and sexpr.find(g, "mid"):
                pts += _arc_extremes(*pts[:3])
            if g[0] == "fp_circle":
                (cx, cy), (ex, ey) = pts[1], pts[0]  # center comes after start/end in the key order above
                r = math.hypot(ex - cx, ey - cy)
                pts += [(cx - r, cy - r), (cx + r, cy + r)]
            xs += [x for x, _ in pts]
            ys += [y for _, y in pts]
        keep = [g for g in t if not (isinstance(g, list) and any(g is i for i in items))]
        keep.append(["fp_rect", ["start", min(xs), min(ys)], ["end", max(xs), max(ys)],
                     ["stroke", ["width", 0.05], ["type", "solid"]], ["fill", "no"], ["layer", Q(layer)], ["uuid", uid()]])
        t = keep
    return t


def _place_footprint(fp_tree: list, ref: str, value: str, part: Part, netidx: dict, pin_nets: dict,
                     fields: dict | None = None, keepoff: dict | None = None, grown: dict | None = None) -> list:
    """`keepoff` (net -> isolation distance, `isolation_keepoff`): a local clearance override below the distance of
    an isolation member net on the footprint is dropped from it and its pads, so the isolation rules bind. `grown`
    (pad index in file order -> (w, h), padring.plan): pads whose annular ring is grown to the board minimum."""
    need = max([float((keepoff or {}).get(n, 0.0)) for n in pin_nets.values() if n] or [0.0])
    t = _closed_courtyards(copy.deepcopy(fp_tree))
    if need > 0:
        t = _drop_local_clearance(t, need)
    t[0] = "footprint"
    fp_name = str(t[1])
    out = [t[0], Q(fp_name if ":" in fp_name else fp_name)]
    out.append(["layer", Q("F.Cu")])
    out.append(["uuid", uid()])
    out.append(["at", round(part.x, 4), round(part.y, 4)] + ([part.r] if part.r else []))
    for k, v in (fields or {}).items():
        out.append(["property", Q(k), Q(str(v)), ["at", 0, 0, 0], ["layer", Q("F.Fab")], ["hide", "yes"],
                    ["uuid", uid()], ["effects", ["font", ["size", 1, 1], ["thickness", 0.15]]]])
    npad = -1
    for item in t[2:]:
        if not isinstance(item, list):
            continue
        head = item[0]
        if head == "pad":
            npad += 1
        if head in ("layer", "uuid", "at", "version", "generator", "generator_version", "tedit"):
            continue
        if head == "property":
            item = copy.deepcopy(item)
            if str(item[1]) == "Reference":
                item[2] = Q(ref)
            elif str(item[1]) == "Value":
                item[2] = Q(value)
            _rotate_text(item, part.r)
        elif head == "fp_text":
            item = copy.deepcopy(item)
            if str(item[1]) == "reference":
                item[2] = Q(ref)
            elif str(item[1]) == "value":
                item[2] = Q(value)
            _rotate_text(item, part.r)
        elif head == "pad":
            item = copy.deepcopy(item)
            _quote_tokens(item)
            at = sexpr.find(item, "at")
            sexpr.set_at_angle(at, (sexpr.at_angle(at) + part.r) % 360)
            if grown and npad in grown and (size := sexpr.find(item, "size")):
                size[1], size[2] = grown[npad]
            net = pin_nets.get(str(item[1]))
            item = [x for x in item if not (isinstance(x, list) and x and x[0] in ("net", "uuid"))]
            if need > 0:
                item = _drop_local_clearance(item, need)
            if net is not None and str(item[1]) and net.upper() not in ("NC", "~"):  # design.nets() skips them too
                item.append(["net", netidx[net], Q(net)])
            item.append(["uuid", uid()])
        elif head == "model":
            item = copy.deepcopy(item)
            item[1] = Q(_model_path(str(item[1])))
        elif head == "zone":
            # .kicad_mod zones are in footprint coordinates, .kicad_pcb zones in board coordinates
            item = copy.deepcopy(item)
            for poly in (x for x in item if isinstance(x, list) and x and x[0] == "polygon"):
                for xy in (p for p in sexpr.find(poly, "pts")[1:] if isinstance(p, list) and p[0] == "xy"):
                    dx, dy = rot(float(xy[1]), float(xy[2]), part.r)
                    xy[1], xy[2] = round(part.x + dx, 4), round(part.y + dy, 4)
        elif head not in ("pad", "property", "fp_text"):
            item = copy.deepcopy(item)
        _quote_tokens(item)
        out.append(item)
    return out


def _model_path(path: str) -> str:
    """A footprint's `(model ...)` path for KiCad 10: its folder variable is KICAD10_3DMODEL_DIR and its models are STEP
    (no VRML ships), so a path written for KiCad 6 to 9 (`${KICAD6_3DMODEL_DIR}/X.3dshapes/Y.wrl`) moves to it. A
    model that has no STEP twin stays unresolved, and kicad-cli leaves that part bare."""
    p = re.sub(r"\$\{KICAD[6-9]_3DMODEL_DIR\}", "${KICAD10_3DMODEL_DIR}", path)
    if p.startswith("${KICAD10_3DMODEL_DIR}") and p.lower().endswith((".wrl", ".wrz")):
        p = p[:-4] + ".step"
    return p


def _rotate_text(item: list, r: float):
    at = sexpr.find(item, "at")
    if at is None:
        return
    sexpr.set_at_angle(at, (sexpr.at_angle(at) + r) % 360)


def thermal_vias(design: Design, libs, parts: dict[str, Part]) -> list[dict]:
    """Via grids inside thermal pads, from `thermal_vias: {pad, count, pitch_mm}` (or a list of them, one per pad) on a
    component."""
    from ...core.design import thermal_via_specs
    b = design.board
    out = []
    for ref, part in parts.items():
        c = design.components[ref]
        for tv in thermal_via_specs(c):
            out += _pad_via_grid(b, libs, c, ref, part, tv)
    return out


def _pad_via_grid(b, libs, c, ref: str, part: Part, tv: dict) -> list[dict]:
    pad_no = str(tv.get("pad", ""))
    net = c.pins.get(pad_no)
    pad = next((p for p in libs.footprint(c.get("footprint"))["pads"] if p["number"] == pad_no), None)
    if not net or pad is None:
        return []
    w, h = pad["w"], pad["h"]
    if pad.get("hull"):
        xs, ys = [q[0] for q in pad["hull"]], [q[1] for q in pad["hull"]]
        cx0, cy0 = (max(xs) + min(xs)) / 2, (max(ys) + min(ys)) / 2
        w, h = max(xs) - min(xs), max(ys) - min(ys)
    else:
        cx0, cy0 = 0.0, 0.0
    if pad["rot"] % 180:
        w, h = h, w
    pitch = float(tv.get("pitch_mm", max(b["via_dia_mm"] + 0.4, 1.0)))
    r = b["via_dia_mm"] / 2
    nx = max(1, int((w - 2 * r) // pitch) + 1)
    ny = max(1, int((h - 2 * r) // pitch) + 1)
    pts = [((i - (nx - 1) / 2) * pitch + cx0, (j - (ny - 1) / 2) * pitch + cy0) for i in range(nx) for j in range(ny)]
    pts = pts[: int(tv.get("count", len(pts)))]
    out = []
    for lx, ly in pts:
        dx, dy = rot(pad["x"] + lx, pad["y"] + ly, part.r)
        out.append({"net": net, "x": part.x + dx, "y": part.y + dy, "thermal": f"{ref}.{pad_no}"})
    return out


def region_keepout_zones(design: Design) -> list:
    """Rule areas of the floorplan regions with `copper_keepout` (core.floorplan.copper_keepouts), as KiCad zones:
    the routers and the pour fill keep the forbidden copper out of them."""
    from ...core import floorplan
    out = []
    for k in floorplan.copper_keepouts(design):
        for g in getattr(k["poly"], "geoms", [k["poly"]]):
            rules = [[n, "not_allowed" if n in k["forbids"] else "allowed"]
                     for n in ("tracks", "vias", "pads", "copperpour", "footprints")]
            out.append(["zone", ["net", 0], ["net_name", Q("")], ["layers"] + [Q(L) for L in k["layers"]], ["uuid", uid()],
                        ["name", Q(f"region {k['name']} copper keepout")], ["hatch", "edge", 0.5],
                        ["connect_pads", ["clearance", 0]], ["min_thickness", 0.25], ["filled_areas_thickness", "no"],
                        ["keepout"] + rules, ["fill", ["thermal_gap", 0.5], ["thermal_bridge_width", 0.5]],
                        ["polygon", ["pts"] + [["xy", round(x, 4), round(y, 4)] for x, y in list(g.exterior.coords)[:-1]]]])
    return out


KEEPOUT_RULES = ("tracks", "vias", "pads", "copperpour", "footprints")


def board_keepout_zones(design: Design) -> list:
    """Rule areas of `board.keepouts` (board coordinates) as KiCad zone nodes: `{name, rect: [x0, y0, x1, y1] | poly:
    [[x, y], ...], layers (default every copper layer), forbids (default tracks, vias, copperpour)}`. Inner layers on
    a 2-layer board are dropped. The router, the pour fill and DRC all read these areas from the board."""
    b = design.board
    copper = cu_layers(int(b["layers"]))
    out = []
    for i, k in enumerate(b.get("keepouts") or []):
        lay = [str(L) for L in (k.get("layers") or copper) if str(L) in copper]
        if not lay:
            continue
        if k.get("rect") is not None:
            x0, y0, x1, y1 = (float(v) for v in k["rect"])
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1)]
        else:
            pts = [(float(x), float(y)) for x, y in k["poly"]]
        forbid = {str(x) for x in (k.get("forbids") or ["tracks", "vias", "copperpour"])}
        rules = [[n, "not_allowed" if n in forbid else "allowed"] for n in KEEPOUT_RULES]
        out.append(["zone", ["net", 0], ["net_name", Q("")], ["layers"] + [Q(L) for L in lay], ["uuid", uid()],
                    ["name", Q(str(k.get("name") or f"board keepout {i + 1}"))],
                    ["hatch", "edge", 0.5], ["connect_pads", ["clearance", 0]], ["min_thickness", 0.25],
                    ["filled_areas_thickness", "no"], ["keepout"] + rules,
                    ["fill", ["thermal_gap", 0.5], ["thermal_bridge_width", 0.5]],
                    ["polygon", ["pts"] + [["xy", round(x, 4), round(y, 4)] for x, y in pts]]])
    return out


def board_keepout_findings(design: Design) -> list[str]:
    """Malformed `board.keepouts` entries (for `hwflow check`)."""
    bad = []
    copper = set(cu_layers(4))
    for i, k in enumerate(design.board.get("keepouts") or []):
        tag = f"board.keepouts[{i}] ({(k or {}).get('name', '?')})"
        if not isinstance(k, dict):
            bad.append(f"{tag}: not a mapping")
            continue
        r, p = k.get("rect"), k.get("poly")
        if (r is None) == (p is None):
            bad.append(f"{tag}: needs exactly one of rect: [x0, y0, x1, y1] or poly: [[x, y], ...]")
        elif r is not None and (len(r) != 4 or float(r[2]) <= float(r[0]) or float(r[3]) <= float(r[1])):
            bad.append(f"{tag}: rect must be [x0, y0, x1, y1] with x1 > x0 and y1 > y0")
        elif p is not None and len(p) < 3:
            bad.append(f"{tag}: poly needs at least 3 points")
        for L in k.get("layers") or []:
            if str(L) not in copper:
                bad.append(f"{tag}: layer {L} is not a copper layer ({', '.join(cu_layers(4))})")
        for f in k.get("forbids") or []:
            if str(f) not in KEEPOUT_RULES:
                bad.append(f"{tag}: forbids {f} is not one of {', '.join(KEEPOUT_RULES)}")
    return bad


def unique_vias(vias: list | None) -> list:
    """`vias` without repeats: one via per net and position (rounded to 1 um, the precision the board is written at).
    Two passes can each leave a via at the same point (router, repair, pour stitch, block copper); KiCad keeps both as
    stacked items. The first one is kept, so the order of the others is unchanged."""
    seen, out = set(), []
    for v in vias or []:
        key = (round(float(v["x"]), 3), round(float(v["y"]), 3), v.get("net"))
        if key in seen:
            continue
        seen.add(key)
        out.append(v)
    return out


def build_board(design: Design, libs, parts: dict[str, Part], tracks: list | None = None,
                vias: list | None = None, island_removal: int = 0) -> list:
    b = design.board
    nets = list(design.nets())
    netidx = {n: i + 1 for i, n in enumerate(nets)}
    classes = net_classes(design)
    keepoff = isolation_keepoff(design)
    nl = b["layers"]
    tree = ["kicad_pcb", ["version", PCB_VERSION], ["generator", Q("hwflow")], ["generator_version", Q("10.0")],
            ["general", ["thickness", b["thickness_mm"]], ["legacy_teardrops", "no"]],
            ["paper", Q("A4")], _layers(nl),
            ["setup", ["pad_to_mask_clearance", 0], ["allow_soldermask_bridges_in_footprints", "no"],
             ["pcbplotparams", ["layerselection", Q("0x00010fc_ffffffff")], ["outputformat", 1],
              ["outputdirectory", Q("gerbers/")]]],
            ["net", 0, Q("")]]
    for n in nets:
        tree.append(["net", netidx[n], Q(n)])
    W, H = b["width_mm"], b["height_mm"]
    tree += edge_cuts(design)
    tree.append(["gr_text", Q(f"{design.name} rev {design.raw.get('revision', 'A')}"), ["at", 1.5, H - 1.2, 0],
                 ["layer", Q("F.SilkS")], ["uuid", uid()],
                 ["effects", ["font", ["size", 0.8, 0.8], ["thickness", 0.12]], ["justify", "left"]]])
    from . import padring
    grown = padring.plan(design, libs)["grown"]
    for ref, part in parts.items():
        c = design.components[ref]
        fp = libs.footprint_tree(c.get("footprint"))
        fp = copy.deepcopy(fp)
        fp[1] = Q(c.get("footprint"))
        fields = {k.upper() if k != "manufacturer" else "Manufacturer": c.get(k)
                  for k in ("mpn", "lcsc", "manufacturer") if c.get(k)}
        tree.append(_place_footprint(fp, ref, str(c.get("value")), part, netidx, c.pins, fields, keepoff,
                                     grown.get(ref)))
    routed = tracks is not None
    if design.raw.get("blocks"):  # layout blocks: their copper, once, on the unrouted and on the routed board
        from ...core import blocks
        tracks, vias = blocks.merge(design, parts, tracks, vias, pair_clearance(design))
        tree += blocks.keepout_zones(design, parts)
    tree += region_keepout_zones(design)
    tree += board_keepout_zones(design)
    for t in tracks or []:
        tree.append(["segment", ["start", round(t["x1"], 4), round(t["y1"], 4)], ["end", round(t["x2"], 4), round(t["y2"], 4)],
                     ["width", t["w"]], ["layer", Q(t["layer"])], ["net", netidx[t["net"]]], ["uuid", uid()]])
    if routed:  # routed board: add declared thermal via grids inside their pads
        vias = list(vias or []) + thermal_vias(design, libs, parts)
    for v in unique_vias(vias):
        tree.append(["via", ["at", round(v["x"], 4), round(v["y"], 4)], ["size", b["via_dia_mm"]],
                     ["drill", b["via_drill_mm"]], ["layers", Q("F.Cu"), Q("B.Cu")], ["net", netidx[v["net"]]],
                     ["uuid", uid()]])
    if b["gnd_pour"]:
        for g in sorted(design.ground_nets()):
            if g not in netidx:
                continue
            for layer in cu_layers(nl):
                if layer in b.get("pour_skip_layers", []):
                    continue
                tree.append(["zone", ["net", netidx[g]], ["net_name", Q(g)], ["layer", Q(layer)], ["uuid", uid()],
                             ["hatch", "edge", 0.5],
                             ["connect_pads", "yes", ["clearance", b["clearance_mm"]]],
                             ["min_thickness", ZONE_MIN_THICKNESS_MM], ["filled_areas_thickness", "no"],
                             ["fill", "yes", ["thermal_gap", 0.3], ["thermal_bridge_width", 0.4], ["island_removal_mode", island_removal]],
                             ["polygon", ["pts", ["xy", 0.3, 0.3], ["xy", W - 0.3, 0.3], ["xy", W - 0.3, H - 0.3],
                                          ["xy", 0.3, H - 0.3]]]])
    return tree


EDGE_CLEARANCE_MM = 0.3  # min_copper_edge_clearance written by write_project


def edge_mm(design) -> float:
    """The copper-to-edge clearance of the board: `board.copper_edge_mm`, else EDGE_CLEARANCE_MM. The placer's extreme
    placement lowers it for one layout (placer.EXTREME_EDGE_MM); DRC, the router and the pours follow it."""
    return float((design.board or {}).get("copper_edge_mm", EDGE_CLEARANCE_MM))
ARC_QUAD_SEGS = 256  # circle cuts on Edge.Cuts: a chord sags r x 5e-6 under the arc, so the edge points are on it


def edge_cuts(design: Design) -> list:
    """Edge.Cuts: the board rectangle, or with floorplan cut regions the rectangle minus their union as gr_line, gr_arc
    where the edge follows a circle cut, and gr_circle for a hole that is a whole circle."""
    from shapely.ops import unary_union

    from ...core import floorplan
    b = design.board
    W, H = b["width_mm"], b["height_mm"]
    stroke = ["stroke", ["width", 0.1], ["type", "default"]]
    cs = floorplan.cuts(design, ARC_QUAD_SEGS)
    if not cs:
        return [["gr_rect", ["start", 0, 0], ["end", W, H], stroke, ["fill", "no"], ["layer", Q("Edge.Cuts")], ["uuid", uid()]]]
    shape = box(0, 0, W, H).difference(unary_union([c["poly"] for c in cs]))
    circles = [c["circle"] for c in cs if c["circle"]]
    out = []
    for poly in getattr(shape, "geoms", [shape]):
        for ring in (poly.exterior, *poly.interiors):
            out += _ring_items(list(ring.coords)[:-1], circles, stroke)
    return out


def _ring_items(pts: list, circles: list, stroke: list) -> list:
    """One closed outline ring as gr_line, gr_arc (runs of chords of a circle cut) or one gr_circle."""
    def on(k, q):
        cx, cy, r = circles[k]
        return abs(math.hypot(q[0] - cx, q[1] - cy) - r) < 1e-4 + r * 1e-5

    def circle_of(a, q):  # the circle cut an edge is a chord of, or None
        return next((k for k in range(len(circles)) if on(k, a) and on(k, q)
                     and math.dist(a, q) < circles[k][2] * 0.02 + 1e-6), None)

    def xy(q):
        return [round(q[0], 4), round(q[1], 4)]

    n = len(pts)
    lab = [circle_of(pts[i], pts[(i + 1) % n]) for i in range(n)]
    layer = ["layer", Q("Edge.Cuts")]
    if lab[0] is not None and all(x == lab[0] for x in lab):
        cx, cy, r = circles[lab[0]]
        return [["gr_circle", ["center", *xy((cx, cy))], ["end", *xy((cx + r, cy))], stroke, ["fill", "no"], layer,
                 ["uuid", uid()]]]
    i0 = next((i for i in range(n) if lab[i] != lab[i - 1]), 0)  # start where a run starts
    out, i = [], 0
    while i < n:
        k, run = lab[(i0 + i) % n], [pts[(i0 + i) % n]]
        while i < n and lab[(i0 + i) % n] == k:
            i += 1
            run.append(pts[(i0 + i) % n])
            if k is None:
                break  # a straight edge is one line
        if k is None or math.dist(run[0], run[-1]) < 0.01:
            out.append(["gr_line", ["start", *xy(run[0])], ["end", *xy(run[-1])], stroke, layer, ["uuid", uid()]])
            continue
        if len(run) > 2:
            mid = run[len(run) // 2]
        else:  # one chord: its midpoint pushed out onto the circle
            cx, cy, r = circles[k]
            mx, my = (run[0][0] + run[1][0]) / 2, (run[0][1] + run[1][1]) / 2
            d = math.hypot(mx - cx, my - cy) or 1.0
            mid = (cx + (mx - cx) * r / d, cy + (my - cy) * r / d)
        out.append(["gr_arc", ["start", *xy(run[0])], ["mid", *xy(mid)], ["end", *xy(run[-1])], stroke, layer,
                    ["uuid", uid()]])
    return out


def board_text(tree: list) -> str:
    """The board as text, its UUIDs renamed in order of appearance: the same input gives the same bytes."""
    ids: dict[str, str] = {}
    text = re.sub(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}",
                  lambda m: ids.setdefault(m.group(0), str(uuid.uuid5(uuid.NAMESPACE_URL, f"hwflow/{len(ids)}"))),
                  sexpr.dumps(tree))
    return text + "\n"


def write_board(path: Path, tree: list):
    path.write_text(board_text(tree))


def pour_keepoff_mm(g: dict) -> float | None:
    """Distance a copper pour (zone) of another net keeps from the members of a `board.isolation` entry:
    max(clearance_mm, creepage_mm), or None when the entry sets neither."""
    vals = [float(g[k]) for k in ("clearance_mm", "creepage_mm") if g.get(k) is not None]
    return max(vals) if vals else None


ZONE_MIN_THICKNESS_MM = 0.25  # the pours' min_thickness


def _pads_within(design: Design, members: set[str], mm: float) -> list[tuple[str, str]]:
    """(ref, net) for each footprint pad of a non-member net that a fill kept `mm` off the member pads of the same
    footprint cannot touch (from the footprint's own geometry: no placement changes it), sorted."""
    comps = []
    for c in design.components.values():
        nets = {str(k): v for k, v in c.pins.items() if v and v.upper() not in ("NC", "~")}
        if not c.get("virtual") and c.get("footprint") and set(nets.values()) & members and set(nets.values()) - members:
            comps.append((c.ref, str(c.get("footprint")), tuple(sorted(nets.items()))))
    if not comps:
        return []
    key = (str(getattr(design, "dir", "")), tuple(comps), frozenset(members), float(mm))
    if key not in _PADS_WITHIN:
        _PADS_WITHIN[key] = _unreachable(design, comps, members, float(mm))
    return list(_PADS_WITHIN[key])


_PADS_WITHIN: dict[tuple, tuple] = {}  # _pads_within by (project dir, the footprints and pin nets, members, mm)


def _unreachable(design: Design, comps: list, members: set[str], mm: float) -> tuple:
    from shapely.ops import unary_union
    from ...core.libs import Libs
    libs = Libs(design=design)
    out = set()
    for ref, fp_id, nets in comps:
        try:
            pads = libs.footprint(fp_id)["pads"]
        except Exception:  # noqa: BLE001 - a missing footprint is reported by the design check
            continue
        of = dict(nets)
        shapes = []
        for q in pads:
            n = of.get(q["number"])
            if n is None or not q["layers"]:
                continue
            quarter = abs(q["rot"] / 90 - round(q["rot"] / 90)) < 1e-9
            w, h = (q["h"], q["w"]) if quarter and round(q["rot"] / 90) % 2 else (q["w"], q["h"])
            shapes.append((n, pad_polygon(dict(q, w=w, h=h, angle=0.0 if quarter else q["rot"]))))
        kept = unary_union([t.buffer(mm) for m, t in shapes if m in members])
        for n, g in shapes:  # no strip of the pad as wide as the fill's minimum thickness outside the keep-off
            if n not in members and g.difference(kept).buffer(-ZONE_MIN_THICKNESS_MM / 2).is_empty:
                out.add((ref, n))
    return tuple(sorted(out))


def isolation_groups(design: Design) -> list[dict]:
    """board.isolation (backlog 38): each entry names a net group (`nets:` glob or list of globs, and/or `class:`)
    that keeps `clearance_mm` and `creepage_mm` to every other net. Returns the member nets and the KiCad custom
    rules (clearance, creepage) written to the .kicad_dru, so DRC enforces them in the layout stage."""
    import fnmatch
    out = []
    nets = sorted(set(design.nets()) | set((design.raw.get("nets") or {})))
    for i, g in enumerate(design.board.get("isolation") or []):
        pats = g.get("nets") or []
        pats = [pats] if isinstance(pats, str) else list(pats)
        cls = g.get("class")
        members = [n for n in nets if any(fnmatch.fnmatchcase(n, p) for p in pats)
                   or (cls and design.net_info(n).get("class") == cls)]
        name = str(g.get("name") or g.get("req") or f"isolation{i + 1}")
        between = g.get("between_mm")
        row = {"name": name, "members": members, "req": g.get("req"), "kicad": [],
               "clearance_mm": g.get("clearance_mm"), "creepage_mm": g.get("creepage_mm"),
               "between_mm": float(between) if between is not None else None}
        out.append(row)
        if not members:
            continue
        a = " || ".join(f"A.NetName == '{n}'" for n in members)
        cond = (f"({a})" if len(members) > 1 else a) + " && " + " && ".join(f"B.NetName != '{n}'" for n in members)
        for kind in ("clearance", "creepage"):
            v = g.get(f"{kind}_mm")
            if v is not None:
                row["kicad"].append(f'(rule "{name} {kind}" (constraint {kind} (min {float(v):g}mm)) '
                                    f'(condition "{cond}"))')
        # a copper pour (zone) of another net keeps max(clearance, creepage): the zone filler honours clearance
        # constraints only, so a fill at the clearance fails the creepage rule on a flat board (no slot), where
        # creepage is the in-plane surface distance. Written after the group clearance rule: the later rule wins.
        # A footprint whose pad of another net lies wholly within that distance of its member pads (an IC pin next
        # to the member pin) is exempt for that net's zone: a fill kept off the member pads could never touch the
        # other pad, which would lose its pour connection; the pad pair breaks the distance anyway (DRC reports it).
        keep = pour_keepoff_mm(g)
        if keep is not None and keep > float(g.get("clearance_mm") or 0.0):
            near = "".join(f" && !(A.memberOfFootprint('{ref}') && B.NetName == '{n}')"
                           for ref, n in _pads_within(design, set(members), keep))
            row["kicad"].append(f'(rule "{name} pour keep-off" (constraint clearance (min {keep:g}mm)) '
                                f'(condition "{cond} && B.Type == \'Zone\'{near}"))')
        # between_mm: functional insulation between two different member nets (one rule per member, against the
        # other members: KiCad applies a rule to both orders of a pair, so each pair is covered twice, harmlessly)
        if between is not None and len(members) > 1:
            for n in members:
                others = [m for m in members if m != n]
                bc = " || ".join(f"B.NetName == '{m}'" for m in others)
                bcond = f"A.NetName == '{n}' && " + (f"({bc})" if len(others) > 1 else bc)
                for kind in ("clearance", "creepage"):
                    row["kicad"].append(f'(rule "{name} between {n} {kind}" (constraint {kind} '
                                        f'(min {float(between):g}mm)) (condition "{bcond}"))')
    return out


def isolation_needs(design: Design) -> list[dict]:
    """Distance a net group keeps to every other net, as [{members, mm}] for the placer: `board.isolation` entries
    (creepage, else clearance) and `board.drc_rules` clearance or creepage rules shaped
    `A.NetName == 'P' && B.NetName != 'P'` (P a glob; the largest value per P). `between` is the group's
    between_mm (the distance two different member nets keep), or None."""
    import fnmatch
    out = [{"members": g["members"], "mm": float(g["creepage_mm"] if g["creepage_mm"] is not None else g["clearance_mm"]),
            "name": g["name"], "between": g["between_mm"]} for g in isolation_groups(design)
           if g["members"] and (g["creepage_mm"] is not None or g["clearance_mm"] is not None)]
    nets = sorted(set(design.nets()) | set((design.raw.get("nets") or {})))
    pat = re.compile(r"A\.NetName\s*==\s*'([^']+)'\s*&&\s*B\.NetName\s*!=\s*'([^']+)'")
    raw: dict = {}
    for r in design.board.get("drc_rules") or []:
        mm = re.search(r"\(constraint\s+(?:clearance|creepage)\s*\(min\s+([0-9.]+)\s*mm\)", r)
        cond = re.search(r'\(condition\s+"([^"]*)"', r)
        m = pat.fullmatch(cond.group(1).strip()) if cond else None
        if mm and m and m.group(1) == m.group(2):
            raw[m.group(1)] = max(raw.get(m.group(1), 0.0), float(mm.group(1)))
    out += [{"members": [n for n in nets if fnmatch.fnmatchcase(n, p)], "mm": mm, "name": f"drc_rules {p}", "between": None}
            for p, mm in raw.items()]
    return [g for g in out if g["members"]]


def pair_clearance(design: Design):
    """(net a, net b) -> the copper distance two different nets keep: the board clearance, the larger net-class
    clearance, the isolation distance when one net is in an isolation group and the other is not, and the group's
    between_mm for two member nets (isolation_needs). A None net (an unconnected pad) keeps the board clearance."""
    base = float(design.board["clearance_mm"])
    cls = {n: v["clearance"] for n, v in net_classes(design).items()}
    groups = isolation_needs(design)
    sets = [set(g["members"]) for g in groups]

    def need(a, b) -> float:
        v = max(base, cls.get(a, base) if a else base, cls.get(b, base) if b else base)
        for g, mem in zip(groups, sets):
            if (a in mem) != (b in mem):
                v = max(v, float(g["mm"]))
            elif a in mem and a != b and g.get("between") is not None:
                v = max(v, float(g["between"]))
        return v
    return need


def isolation_router_rules(design: Design) -> list[dict]:
    """Creepage as a clearance the router honours (L11). KiCadRoutingTools reads no net-name condition on a
    clearance rule; it reads a track-to-track rule scoped to a net class, `A.Type=='track' && B.Type=='track' &&
    A.NetClass=='C' && B.NetClass!='C'` (member against non-member only, so a group keeps its own spacing). Every
    creepage requirement between a net group and all other nets becomes such a rule at the creepage value, with a
    class `iso_<name>` that holds the group nets. Sources: `board.isolation` entries with `creepage_mm`, and
    `board.drc_rules` creepage rules shaped `A.NetName == 'P' && B.NetName != 'P'` (P a glob). A group with
    `between_mm` adds one class `isb_<name>_between_<net>` per member, holding only that net, with a rule at
    between_mm (`between: True`): the members keep that distance to each other's tracks. Returns
    [{class, members, mm, between, rule}]. Other condition shapes stay with KiCad DRC and the repair loop."""
    import fnmatch
    nets = sorted(set(design.nets()) | set((design.raw.get("nets") or {})))
    out, seen = [], set()

    def add(name, members, mm, prefix="iso_", between=False):
        cname = prefix + re.sub(r"\W+", "_", name).strip("_")
        if not members or cname in seen:
            return
        seen.add(cname)
        cond = f"A.Type == 'track' && B.Type == 'track' && A.NetClass == '{cname}' && B.NetClass != '{cname}'"
        out.append({"class": cname, "members": members, "mm": mm, "between": between,
                    "rule": f'(rule "{name} (router clearance)" (constraint clearance (min {mm:g}mm)) '
                            f'(condition "{cond}"))'})

    for g in isolation_groups(design):
        if g["creepage_mm"] is not None:
            add(g["name"], g["members"], float(g["creepage_mm"]))
        # between_mm: a class of its own per member (KiCadRoutingTools reads one class per rule, and a net may be in
        # several classes), so the member keeps between_mm to every other net; against the other side of the group
        # the larger group rule wins (the router takes the largest rule that binds a pair)
        if g["between_mm"] is not None and len(g["members"]) > 1:
            for n in g["members"]:
                add(f"{g['name']} between {n}", [n], float(g["between_mm"]), "isb_", True)
    pat = re.compile(r"A\.NetName\s*==\s*'([^']+)'\s*&&\s*B\.NetName\s*!=\s*'([^']+)'")
    for r in design.board.get("drc_rules") or []:
        nm = re.search(r'\(rule\s+"([^"]+)"', r)
        mm = re.search(r"\(constraint\s+creepage\s*\(min\s+([0-9.]+)\s*mm\)", r)
        cond = re.search(r'\(condition\s+"([^"]*)"', r)
        m = pat.fullmatch(cond.group(1).strip()) if cond else None
        if nm and mm and m and m.group(1) == m.group(2):
            add(nm.group(1), [n for n in nets if fnmatch.fnmatchcase(n, m.group(1))], float(mm.group(1)))
    return out


def area_layers(design: Design, libs=None) -> dict[str, list[str]]:
    """Named rule areas (zones) of the design's footprints -> the copper layers they cover, in board order."""
    if libs is None:
        from ...core.libs import Libs
        libs = Libs(design=design)
    copper = cu_layers(int(design.board["layers"]))
    out: dict[str, list[str]] = {}
    for c in design.components.values():
        if c.get("virtual") or not c.get("footprint"):
            continue
        try:
            t = libs.footprint_tree(c.get("footprint"))
        except Exception:  # noqa: BLE001 - a missing footprint is reported by the design check
            continue
        for parent in [t] + sexpr.find_all(t, "footprint"):
            for z in sexpr.find_all(parent, "zone"):
                nm = sexpr.value(z, "name")
                lay = sexpr.find(z, "layers") or sexpr.find(z, "layer") or []
                if nm is not None:
                    got = set(out.get(str(nm), [])) | set(pad_layers([str(x) for x in lay[1:]], copper))
                    out[str(nm)] = [L for L in copper if L in got]
    return out


def net_layer_exemptions(design: Design, libs=None) -> tuple[list[str], list[dict]]:
    """`board.drc_rules` with `nets.<name>.layers` taking precedence: a `disallow` rule on a named rule area
    (`A.intersectsArea('Z')`) no longer applies to a net whose own layers list shares a copper layer with Z (the net
    may use those layers there; its other layers are closed to it by the list anyway). The net is excluded with
    `&& A.NetName != '<net>'`, read the same way by KiCad DRC and the router. Only nets the rule names (NetName, or
    NetClass: the net's class or an `iso_` isolation class holding it), or every net when the rule names none.
    Returns (rules, [{rule, area, net, layers}] the exemptions made)."""
    import fnmatch
    rules = [str(r) for r in design.board.get("drc_rules") or []]
    lays = net_layers(design)
    if not lays or not any("disallow" in r and "intersectsArea" in r for r in rules):
        return rules, []
    areas = area_layers(design, libs)
    cls_of: dict[str, set] = {}
    for n in lays:
        cls_of[n] = {str(design.net_info(n).get("class", "signal"))}
    for x in isolation_router_rules(design):
        for n in x["members"]:
            if n in cls_of:
                cls_of[n].add(x["class"])
    out, notes = [], []
    for r in rules:
        cond = re.search(r'\(condition\s+"([^"]*)"', r)
        if "disallow" not in r or not cond or "intersectsArea" not in cond.group(1):
            out.append(r)
            continue
        c = cond.group(1)
        names = re.findall(r"A\.NetName\s*==\s*'([^']+)'", c)
        classes = re.findall(r"A\.NetClass\s*==\s*'([^']+)'", c)
        rname = (re.search(r'\(rule\s+"?([^"\s)]+)', r) or [None, "?"])[1]
        zl = sorted({L for a in re.findall(r"intersectsArea\('([^']+)'\)", c) for L in areas.get(a, [])})
        za = re.findall(r"intersectsArea\('([^']+)'\)", c)
        ex = []
        for n, allowed in lays.items():
            named = any(fnmatch.fnmatchcase(n, p) for p in names) or bool(cls_of[n] & set(classes))
            both = [L for L in allowed if L in zl]
            if both and (named or not (names or classes)):
                ex.append(n)
                notes.append({"rule": rname, "area": ", ".join(za), "net": n, "layers": both})
        if ex:
            new = f"({c}) && " + " && ".join(f"A.NetName != '{n}'" for n in ex)
            r = r[:cond.start(1)] + new + r[cond.end(1):]
        out.append(r)
    return out, notes


def write_project(dirpath: Path, name: str, design: Design):
    """Minimal .kicad_pro with net classes so DRC uses our widths and clearances."""
    import json
    classes = net_classes(design)
    b = design.board
    nc = [{"name": "Default", "clearance": b["clearance_mm"], "track_width": b["track_mm"],
           "via_diameter": b["via_dia_mm"], "via_drill": b["via_drill_mm"], "microvia_diameter": 0.3,
           "microvia_drill": 0.1, "diff_pair_width": 0.2, "diff_pair_gap": 0.25, "pcb_color": "rgba(0,0,0,0.000)",
           "schematic_color": "rgba(0,0,0,0.000)", "wire_width": 6, "bus_width": 12, "line_style": 0}]
    assignments = []
    widths = sorted({(v["width"], v["clearance"]) for v in classes.values()})
    for w, cl in widths:
        if w == b["track_mm"] and cl == b["clearance_mm"]:
            continue
        cname = f"W{w:g}_C{cl:g}"
        nc.append(dict(nc[0], name=cname, track_width=w, clearance=cl))
        for n, v in classes.items():
            if (v["width"], v["clearance"]) == (w, cl):
                assignments.append({"netclass": cname, "pattern": n})
    iso = isolation_router_rules(design)
    for x in iso:  # membership only (no size fields): the aggregate class keeps the width and clearance of the net's own class
        nc.append({"name": x["class"], "priority": 100})
        assignments += [{"netclass": x["class"], "pattern": n} for n in x["members"]]
    pro = {
        # the design's own rules are never below the DRC minimums (a 0.127 mm track board, a 0.4 / 0.2 mm via)
        "board": {"design_settings": {"rules": {"min_clearance": min([b["clearance_mm"], 0.15]
                                                                     + [v["clearance"] for v in classes.values()]),
                                                "min_track_width": min([0.15, float(b["track_mm"])]
                                                                       + [v["width"] for v in classes.values()]),
                                                "min_via_diameter": min(0.45, float(b["via_dia_mm"])),
                                                "min_through_hole_diameter": min(0.2, float(b["via_drill_mm"])),
                                                "min_copper_edge_clearance": edge_mm(design),
                                                "min_hole_clearance": min(0.25, float(b["clearance_mm"])),
                                                "min_hole_to_hole": 0.25,
                                                "min_via_annular_width": _min_ring(design)}}},
        "meta": {"filename": f"{name}.kicad_pro", "version": 3},
        "net_settings": {"classes": nc, "meta": {"version": 4}, "net_colors": None,
                         "netclass_assignments": None, "netclass_patterns": assignments},
        "sheets": [], "text_variables": {},
    }
    (dirpath / f"{name}.kicad_pro").write_text(json.dumps(pro, indent=2))
    # board.drc_rules: KiCad custom rules (class-pair clearance, creepage), applied by DRC from <name>.kicad_dru;
    # board.isolation: the same rules generated from data (backlog 38)
    dru = dirpath / f"{name}.kicad_dru"
    # board.drc_rules, with nets.<name>.layers winning over a disallow rule area (net_layer_exemptions)
    rules = net_layer_exemptions(design)[0] + [r for g in isolation_groups(design) for r in g["kicad"]]
    rules += [x["rule"] for x in iso]
    if design.raw.get("blocks"):  # the land-pattern rules of the layout blocks
        from ...core import blocks
        rules += blocks.drc_rules(design)
    rules += ringless_hole_rules(design)
    if rules:
        dru.write_text("(version 1)\n" + "\n".join(rules) + "\n")
    elif dru.exists():
        dru.unlink()


def _min_ring(design: Design) -> float:
    from .padring import min_ring
    return min_ring(design)


def ringless_hole_rules(design: Design) -> list[str]:
    """KiCad rules that exempt from the annular-ring minimum the through-hole pads without a ring by construction
    (copper no larger than the drill) and without a net: a "No Annular" mounting hole of the older KiCad libraries, the
    unnumbered peg of a battery holder. The minimum ring is there for a connection that the hole carries; such a hole carries none, and
    DRC would fail it wherever it is placed."""
    from ...core.libs import Libs
    libs, nets, out = None, set(design.nets()), []
    for c in design.components.values():
        if c.get("virtual") or not c.get("footprint"):
            continue
        libs = libs or Libs(design=design)
        try:
            pads = libs.footprint(c.get("footprint"))["pads"]
        except Exception:  # noqa: BLE001 - a missing footprint is reported by check, not here
            continue
        bare = sorted({p["number"] for p in pads if p["kind"] == "thru_hole" and p.get("drill")
                       and min(p["w"], p["h"]) <= float(p["drill"]) + 1e-6 and (c.pins or {}).get(p["number"]) not in nets})
        if bare:  # only those pads: the footprint's other pads keep the minimum
            nums = " || ".join(f"A.Pad_Number == \'{n}\'" for n in bare)
            out.append(f'(rule "ringless_hole_{c.ref}" (constraint annular_width (min 0mm)) '
                       f'(condition "A.memberOfFootprint(\'{c.ref}\') && ({nums})"))')
    return out


# ------------------------------------------------------------------ Specctra DSN

def _um(v: float) -> float:
    return round(v * 1000, 1)


def _padstack(p: dict, layers_all: list[str]) -> tuple[str, list] | None:
    """The Specctra padstack of a pad, or None for an SMD pad with no copper layer (a mask- or paste-only pad):
    Freerouting rejects a padstack without a shape and then drops the whole board."""
    if p["kind"] in ("thru_hole", "np_thru_hole"):
        lays = layers_all
    else:
        lays = [l for l in p["layers"] if l.endswith(".Cu")]
        lays = ["F.Cu"] if "F.Cu" in lays else lays
        if not lays:
            return None
    w, h = _um(p["w"]), _um(p["h"])
    shape = p["shape"]
    shapes = []
    hull = p.get("hull")
    for L in lays:
        if hull:  # custom pad: full outline (anchor + primitives), y flipped for Specctra
            coords = []
            for x, y in hull:
                coords += [_um(x), -_um(y)]
            shapes.append(["shape", ["polygon", L, 0] + coords])
        elif shape == "circle":
            shapes.append(["shape", ["circle", L, w]])
        elif shape == "oval":
            if w > h:
                shapes.append(["shape", ["path", L, h, -(w - h) / 2, 0, (w - h) / 2, 0]])
            else:
                shapes.append(["shape", ["path", L, w, 0, -(h - w) / 2, 0, (h - w) / 2]])
        else:
            shapes.append(["shape", ["rect", L, -w / 2, -h / 2, w / 2, h / 2]])
    name = f"{shape}_{p['kind']}_{w:g}x{h:g}_{'-'.join(lays)}".replace(".", "")
    if hull:
        name += "_h" + str(abs(hash(tuple(hull))) % 100000)
    return name, ["padstack", Q(name)] + shapes + [["attach", "off"]]


def _dsn_ref(ref: str):
    """A component reference in the DSN: quoted unless plain, because Freerouting reads a pin `L-KEMET1-2` as pin
    `KEMET1-2` of component `L` (the net then misses the pin and counts as routed); `"L-KEMET1"-2` is unambiguous."""
    return ref if re.fullmatch(r"[A-Za-z0-9_]+", ref) else Q(ref)


def _dsn_pin(ref: str, pad: str) -> str:
    r = _dsn_ref(ref)
    return f"{sexpr._atom(r)}-{pad}"


def export_dsn(design: Design, libs, parts: dict[str, Part], path: Path):
    b = design.board
    layers = cu_layers(b["layers"])
    classes = net_classes(design)
    W, H = b["width_mm"], b["height_mm"]
    structure = ["structure"]
    for i, L in enumerate(layers):
        structure.append(["layer", L, ["type", "power" if False else "signal"], ["property", ["index", i]]])
    from ...core import floorplan
    shape = floorplan.outline(design, 16)
    if shape.geom_type == "Polygon" and floorplan.cuts(design):  # cut regions: the outline ring, holes as keep-outs
        ring = [c for x, y in shape.exterior.coords for c in (_um(x), -_um(y))]
        structure.append(["boundary", ["path", "pcb", 0] + ring])
        # Freerouting keeps only the net clearance from a keep-out, and copper_to_edge_clearance_um only from the
        # boundary: grow each hole so that copper stays EDGE_CLEARANCE_MM from the cut edge, as the DRC checks
        clr = min([float(b["clearance_mm"])] + [float(v["clearance"]) for v in classes.values()])
        grow = max(0.0, EDGE_CLEARANCE_MM - clr)
        for h in shape.interiors:
            g = Polygon(h).buffer(grow, join_style="mitre") if grow else Polygon(h)
            structure.append(["keepout", Q(""), ["polygon", "signal", 0]
                              + [c for x, y in g.exterior.coords for c in (_um(x), -_um(y))]])
    else:
        structure.append(["boundary", ["path", "pcb", 0, 0, 0, _um(W), 0, _um(W), -_um(H), 0, -_um(H), 0, 0]])
    via_name = f"Via[0-{len(layers) - 1}]_{_um(b['via_dia_mm']):g}:{_um(b['via_drill_mm']):g}_um"
    structure.append(["via", Q(via_name)])
    structure.append(["rule", ["width", _um(b["track_mm"])], ["clearance", _um(b["clearance_mm"])]])
    placement = ["placement"]
    library = ["library"]
    padstacks = {}
    no_copper: set[str] = set()  # "<ref>-<pad>" pins without copper: kept out of the image and the network
    copper: set[str] = set()
    for ref, part in parts.items():
        c = design.components[ref]
        fp = libs.footprint(c.get("footprint"))
        from . import padring
        fp = dict(fp, pads=padring.apply_pads(design, libs, ref, fp["pads"]))
        img = f"{c.get('footprint')}__{ref}"
        placement.append(["component", Q(img), ["place", _dsn_ref(ref), _um(part.x), -_um(part.y), "front", part.r]])
        image = ["image", Q(img)]
        unnumbered = 0
        for p in fp["pads"]:
            if p["kind"] == "np_thru_hole":
                continue
            got = _padstack(p, layers)
            if got is None:
                if p["number"]:
                    no_copper.add(f"{ref}-{p['number']}")
                continue
            name, ps = got
            padstacks[name] = ps
            if p["number"]:
                copper.add(f"{ref}-{p['number']}")
                pin_id = p["number"]
            else:  # an unnumbered copper pad (a shield or mounting tab): a pin of no net, so an obstacle to route around
                unnumbered += 1
                pin_id = f"~{unnumbered}"
            pin = ["pin", Q(name)]
            if p["rot"]:
                pin.append(["rotate", p["rot"]])
            pin += [Q(pin_id), _um(p["x"]), -_um(p["y"])]
            image.append(pin)
        # keepout for non-plated holes
        for p in fp["pads"]:
            if p["kind"] == "np_thru_hole":
                image.append(["keepout", Q(""), ["circle", "signal", _um(p["w"]), _um(p["x"]), -_um(p["y"])]])
        library.append(image)
    library += list(padstacks.values())
    vd = _um(b["via_dia_mm"])
    library.append(["padstack", Q(via_name)] + [["shape", ["circle", L, vd]] for L in layers] + [["attach", "off"]])
    wiring = ["wiring"]
    if design.raw.get("blocks"):  # layout blocks: their copper as protected wiring
        from ...core import blocks
        bt, bv = blocks.copper(design, parts, pair_clearance(design))
        wiring += [["wire", ["path", t["layer"], _um(t["w"]), _um(t["x1"]), -_um(t["y1"]), _um(t["x2"]), -_um(t["y2"])],
                    ["net", Q(t["net"])], ["type", "protect"]] for t in bt]
        wiring += [["via", Q(via_name), _um(v["x"]), -_um(v["y"]), ["net", Q(v["net"])], ["type", "protect"]] for v in bv]
    no_copper -= copper  # a pad number with copper elsewhere in the footprint stays a pin
    network = ["network"]
    nets = design.nets()
    for net, conns in nets.items():
        pins = [_dsn_pin(r, p) for r, p in conns if r in parts and f"{r}-{p}" not in no_copper]
        network.append(["net", Q(net), ["pins"] + pins])
    only = {n: tuple(L) for n, L in net_layers(design).items() if L and set(L) != set(layers)}
    groups: dict[tuple, list] = {}
    for net, cl in classes.items():
        groups.setdefault((cl["width"], cl["clearance"], only.get(net, ())), []).append(net)
    for i, ((w, cl, lays), ns) in enumerate(sorted(groups.items())):
        circuit = ["circuit", ["use_via", Q(via_name)]] + ([["use_layer", *lays]] if lays else [])  # nets.<name>.layers
        network.append(["class", Q(f"c{i}")] + [Q(n) for n in ns] +
                       [circuit, ["rule", ["width", _um(w)], ["clearance", _um(cl)]]])
    tree = ["pcb", Q(str(path)), ["parser", ["string_quote", Q('"')], ["space_in_quoted_tokens", "on"],
                                  ["host_cad", Q("hwflow")], ["host_version", Q("0.1")]],
            ["resolution", "um", 10], ["unit", "um"], structure, placement, library, network, wiring]
    text = sexpr.dumps(tree).replace('(string_quote "\\"")', "(string_quote \")")
    path.write_text(text + "\n")


PAD_QUAD_SEGS = 32  # quarter-circle segments of a round pad edge: the chord sits at most 0.0003 x radius inside


def pad_polygon(p: dict, grow: float = 0.0):
    """The copper of a `read_board` pad as a polygon: a circle as a disc, an oval as a stadium, a roundrect with its
    corner radius (rratio x the short side), a rect as its rectangle, each turned by the pad's board angle (any
    angle, not only 0/90/180/270). A custom or trapezoid pad stays its bounding box, as read_board gives it. `grow`
    buffers the outline (a clearance): round where the grown copper is round."""
    from shapely import affinity
    from shapely.geometry import LineString, Point
    w, h, x, y = p["w"], p["h"], p["x"], p["y"]
    shape = p.get("shape", "rect")
    if shape not in ("circle", "oval", "roundrect", "rect"):
        g = box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)
        return g.buffer(grow, quad_segs=PAD_QUAD_SEGS) if grow > 0 else g
    # read_board swaps w and h at 90 and 270 degrees, so on a multiple of 90 they are the board extent already;
    # at any other angle they are the pad's own size and the outline turns by the angle
    ang = float(p.get("angle", 0.0)) % 360
    ang = 0.0 if abs(ang / 90 - round(ang / 90)) < 1e-9 else ang
    if shape == "circle":
        return Point(x, y).buffer(min(w, h) / 2 + grow, quad_segs=PAD_QUAD_SEGS)
    rr = {"oval": min(w, h) / 2,
          "roundrect": min(max(float(p.get("rratio", 0.25)), 0.0), 0.5) * min(w, h)}.get(shape, 0.0)
    ax, ay = max(w / 2 - rr, 0.0), max(h / 2 - rr, 0.0)  # the rectangle whose buffer by rr is the pad
    if rr + grow <= 1e-12:
        g = box(-ax, -ay, ax, ay)
    else:
        core = (box(-ax, -ay, ax, ay) if ax > 1e-12 and ay > 1e-12 else
                LineString([(-ax, -ay), (ax, ay)]) if ax > 1e-12 or ay > 1e-12 else Point(0, 0))
        g = core.buffer(rr + grow, quad_segs=PAD_QUAD_SEGS)  # round joins: the exact grown outline
    if ang:  # KiCad turns counter-clockwise on screen (y down): shapely's rotation by -angle
        g = affinity.rotate(g, -ang, origin=(0, 0))
    return affinity.translate(g, x, y)


def read_board(path: Path) -> dict:
    """Parse our own .kicad_pcb: footprints with absolute pads, segments, vias."""
    t = sexpr.loads(path.read_text())
    nets = {int(n[1]): str(n[2]) for n in sexpr.find_all(t, "net") if len(n) > 2}

    def netname(node):
        """KiCad <=9 writes (net 3 "X") or (net 3); KiCad 10 writes (net "X")."""
        if node is None or len(node) < 2:
            return None
        if len(node) > 2:
            return str(node[2])
        v = node[1]
        return nets.get(int(v)) if str(v).isdigit() and not isinstance(v, Q) else str(v)

    fps = {}
    for fp in sexpr.find_all(t, "footprint"):
        at = sexpr.find(fp, "at")
        fx, fy, fr = float(at[1]), float(at[2]), sexpr.at_angle(at)
        ref = next((str(p[2]) for p in sexpr.find_all(fp, "property") if str(p[1]) == "Reference"), None)
        ref = ref or next((str(p[2]) for p in sexpr.find_all(fp, "fp_text") if str(p[1]) == "reference"), None)
        ref = ref if ref and ref not in fps else f"?{len(fps)}"  # older footprints keep the reference in fp_text
        pads = []
        for p in sexpr.find_all(fp, "pad"):
            pat = sexpr.find(p, "at")
            dx, dy = rot(float(pat[1]), float(pat[2]), fr)
            size = sexpr.find(p, "size")
            n = sexpr.find(p, "net")
            ang = sexpr.at_angle(pat)
            w, h = float(size[1]), float(size[2])
            hull = sexpr.custom_pad_hull(p)
            off = (0.0, 0.0)
            if hull:  # custom pad: bounding box of the full outline, centred where the copper really is
                hx, hy = [q[0] for q in hull], [q[1] for q in hull]
                w, h = max(hx) - min(hx), max(hy) - min(hy)
                ox, oy = (max(hx) + min(hx)) / 2, (max(hy) + min(hy)) / 2
                off = rot(ox, oy, ang)
            if ang % 180 == 90:
                w, h = h, w
            pads.append({"number": str(p[1]), "x": fx + dx + off[0], "y": fy + dy + off[1], "w": w, "h": h,
                         "net": netname(n),
                         "kind": str(p[2]), "shape": "custom" if hull else str(p[3]) if len(p) > 3 else "rect",
                         "rratio": float(sexpr.value(p, "roundrect_rratio") or 0.25),  # KiCad's default 0.25
                         "angle": ang,  # the pad's board angle (w, h above are already swapped at 90 and 270)
                         "clearance": float(sexpr.value(p, "clearance") or 0.0),  # the pad's own override (0: none)
                         "layers": [str(x) for x in (sexpr.find(p, "layers") or [])[1:]]})
        fps[ref] = {"x": fx, "y": fy, "r": fr, "pads": pads, "footprint": str(fp[1])}
    segs = []
    for s in sexpr.find_all(t, "segment"):
        st, en = sexpr.find(s, "start"), sexpr.find(s, "end")
        segs.append({"x1": float(st[1]), "y1": float(st[2]), "x2": float(en[1]), "y2": float(en[2]),
                     "w": float(sexpr.value(s, "width")), "layer": str(sexpr.value(s, "layer")),
                     "net": netname(sexpr.find(s, "net"))})
    vias = []
    for v in sexpr.find_all(t, "via"):
        at = sexpr.find(v, "at")
        vias.append({"x": float(at[1]), "y": float(at[2]), "net": netname(sexpr.find(v, "net"))})
    return {"footprints": fps, "segments": segs, "vias": vias, "nets": nets}
