"""Load a package study (`icflow thermal <study.yaml>`) into a `Study`. Every problem is collected as an `Issue`, none raised
(same habit as `core.load`). The format is described key by key in docs/chip-yaml.md, "Thermal study file"."""

from __future__ import annotations

import fnmatch
import math
from dataclasses import replace
from pathlib import Path

import yaml

from ..core.load import NAME_RE, _Ctx
from ..core.model import Issue
from .materials import MATERIALS, Material
from .model import (DEFAULT_AMBIENT_C, DEFAULT_LIMIT_C, FACES, HEAT_AT, Block, Case, Face, Group, Layer, Report, Search,
                    StackElement, Study, Target, Transient)

TOP_KEYS = ("name", "description", "ambient_c", "limit_c", "extent_mm", "grid", "materials", "layers", "blocks", "boundary",
            "transient", "cases", "find_resistance", "report")
GRID_KEYS = ("dx_mm", "z_cell_um", "max_cells", "transient_max_cells", "crosscheck_max_cells",
             "crosscheck_transient_max_cells")
MAT_KEYS = ("k_w_mk", "k_xy_w_mk", "k_z_w_mk", "cv_j_m3k", "source")
OVERRIDE_KEYS = ("k_w_mk", "k_xy_w_mk", "k_z_w_mk", "cv_j_m3k")
LAYER_KEYS = ("name", "material", "thickness_um", "rect_mm", "fill", "cells", *OVERRIDE_KEYS)
BLOCK_KEYS = ("name", "layer", "rect_mm", "power_w", "power_w_mm2", "heat_at", "material", "limit_c", "profile", "stack", "dx_mm",
              "source", *OVERRIDE_KEYS)
STACK_KEYS = ("name", "thickness_um", "material", "power_w", "limit_c", "repeat", "each", *OVERRIDE_KEYS)
FACE_KEYS = ("h_w_m2k", "r_k_w", "t_c", "rect_mm")
TRANSIENT_KEYS = ("duration_s", "first_step_s", "steps_per_octave", "initial_c")
CASE_KEYS = ("name", "description", "transient", "blocks", "layers", "boundary", "ambient_c")
CASE_BLOCK_KEYS = ("power_w", "power_scale", "limit_c", *OVERRIDE_KEYS)
REPORT_KEYS = ("groups", "times_s")
GROUP_KEYS = ("title", "match", "limits_c")
SEARCH_KEYS = ("face", "entry", "lo", "hi", "tol", "cases", "limits", "max_cells")
TARGET_KEYS = ("title", "match", "limit_c")

MM = 1e-3
UM = 1e-6


def _num(ctx: _Ctx, v, where: str, positive: bool = False, nonneg: bool = False):
    if isinstance(v, str):
        try:
            v = float(v)         # PyYAML reads 1.8e6 (no sign in the exponent) as a string: it is a number for us
        except ValueError:
            pass
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        ctx.error("bad-type", f"must be a number, got {v!r}", where)
        return None
    if positive and not v > 0:
        ctx.error("bad-value", f"must be greater than 0, got {v:g}", where)
        return None
    if nonneg and v < 0:
        ctx.error("bad-value", f"must not be negative, got {v:g}", where)
        return None
    return float(v)


def _rect(ctx: _Ctx, v, where: str, scale: float = MM):
    if not (isinstance(v, list) and len(v) == 4):
        ctx.error("bad-type", "must be a list of four numbers [x0, y0, x1, y1]", where)
        return None
    nums = [_num(ctx, x, where) for x in v]
    if any(n is None for n in nums):
        return None
    x0, y0, x1, y1 = (n * scale for n in nums)
    if not (x1 > x0 and y1 > y0):
        ctx.error("bad-value", "needs x1 > x0 and y1 > y0", where)
        return None
    return (x0, y0, x1, y1)


def _material(ctx: _Ctx, obj: dict, where: str, custom: dict[str, Material], key: str = "material", default: Material | None = None):
    """The material of a layer, block or stack element with its overrides (k_w_mk, k_xy_w_mk, k_z_w_mk, cv_j_m3k)."""
    name = obj.get(key)
    base = default
    if name is not None:
        if not isinstance(name, str):
            ctx.error("bad-type", "must be a material name", f"{where}.{key}")
        else:
            base = custom.get(name) or MATERIALS.get(name)
            if base is None:
                near = ", ".join(sorted({*custom, *MATERIALS}))
                ctx.error("unknown-material", f"unknown material '{name}' (known: {near}; define your own under `materials:`)",
                          f"{where}.{key}")
    vals = {k: _num(ctx, obj[k], f"{where}.{k}", positive=True) for k in OVERRIDE_KEYS if k in obj}
    if base is None:
        return None
    if "k_w_mk" in vals and ("k_xy_w_mk" in obj or "k_z_w_mk" in obj):
        ctx.error("conflict", "give k_w_mk or k_xy_w_mk and k_z_w_mk, not both", where)
    if any(v is not None for v in vals.values()):
        return base.with_(vals.get("k_w_mk"), vals.get("k_xy_w_mk"), vals.get("k_z_w_mk"), vals.get("cv_j_m3k"))
    return base


def _profile(ctx: _Ctx, v, where: str):
    if v is None:
        return None
    if not (isinstance(v, list) and v and all(isinstance(p, list) and len(p) == 2 for p in v)):
        ctx.error("bad-type", "must be a list of [time_s, factor] pairs", where)
        return None
    pts = []
    for i, (t, f) in enumerate(v):
        t, f = _num(ctx, t, f"{where}[{i}]", nonneg=True), _num(ctx, f, f"{where}[{i}]", nonneg=True)
        if t is None or f is None:
            return None
        pts.append((t, f))
    if any(b[0] <= a[0] for a, b in zip(pts, pts[1:], strict=False)):
        ctx.error("bad-value", "times must be strictly increasing", where)
        return None
    return tuple(pts)


def _expand_stack(ctx: _Ctx, raw, where: str, custom) -> list[StackElement]:
    out: list[StackElement] = []
    for i, el in enumerate(ctx.seq(raw, where)):
        w = f"{where}[{i}]"
        if not isinstance(el, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(el, STACK_KEYS, w)
        if "repeat" in el:
            n = el.get("repeat")
            if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= 200:
                ctx.error("bad-value", "repeat must be an integer from 1 to 200", f"{w}.repeat")
                continue
            for k in range(1, n + 1):
                for j, sub in enumerate(ctx.seq(el.get("each"), f"{w}.each")):
                    if not isinstance(sub, dict):
                        ctx.error("bad-type", "must be a mapping", f"{w}.each[{j}]")
                        continue
                    ctx.keys(sub, tuple(k_ for k_ in STACK_KEYS if k_ not in ("repeat", "each")), f"{w}.each[{j}]")
                    s2 = dict(sub)
                    if isinstance(s2.get("name"), str):
                        s2["name"] = s2["name"].replace("{n}", str(k))
                    e = _element(ctx, s2, f"{w}.each[{j}]", custom)
                    if e:
                        out.append(e)
            continue
        e = _element(ctx, el, w, custom)
        if e:
            out.append(e)
    names = [e.name for e in out]
    for dup in sorted({n for n in names if names.count(n) > 1}):
        ctx.error("duplicate-id", f"stack element '{dup}' appears twice", where)
    return out


def _element(ctx: _Ctx, el: dict, w: str, custom) -> StackElement | None:
    name = ctx.string(el, "name", w, pattern=NAME_RE)
    th = _num(ctx, el.get("thickness_um"), f"{w}.thickness_um", positive=True) if "thickness_um" in el else None
    if "thickness_um" not in el:
        ctx.error("missing-key", "is required", f"{w}.thickness_um")
    mat = _material(ctx, el, w, custom)
    if "material" not in el:
        ctx.error("missing-key", "is required", f"{w}.material")
    p = _num(ctx, el["power_w"], f"{w}.power_w", nonneg=True) if "power_w" in el else 0.0
    lim = _num(ctx, el["limit_c"], f"{w}.limit_c") if "limit_c" in el else None
    if name is None or th is None or mat is None or p is None:
        return None
    return StackElement(name, th * UM, mat, p, lim)


def load_study(path: str | Path) -> tuple[Study | None, list[Issue]]:
    path = Path(path)
    ctx = _Ctx()
    try:
        raw = yaml.safe_load(path.read_text())
    except (OSError, yaml.YAMLError) as e:
        ctx.error("yaml-syntax", str(e).replace("\n", " "), path.name)
        return None, ctx.issues
    if not isinstance(raw, dict):
        ctx.error("bad-type", "the study file must be a mapping", path.name)
        return None, ctx.issues
    study = from_dict(raw, ctx, source=path.name)
    ctx.issues = list(dict.fromkeys(ctx.issues))          # a repeated stack reports a problem once
    return (None if any(i.severity == "error" for i in ctx.issues) else study), ctx.issues


def from_dict(raw: dict, ctx: _Ctx, source: str = "") -> Study | None:
    ctx.keys(raw, TOP_KEYS, "")
    name = ctx.string(raw, "name", "", pattern=NAME_RE)
    amb = _num(ctx, raw["ambient_c"], "ambient_c") if "ambient_c" in raw else DEFAULT_AMBIENT_C
    lim = _num(ctx, raw["limit_c"], "limit_c") if "limit_c" in raw else DEFAULT_LIMIT_C
    if amb is not None and lim is not None and lim <= amb:
        ctx.error("bad-value", f"limit_c {lim:g} must be above ambient_c {amb:g}", "limit_c")
    ext = raw.get("extent_mm")
    extent = None
    if not (isinstance(ext, list) and len(ext) == 2):
        ctx.error("missing-key" if ext is None else "bad-type", "extent_mm: [width, height] in mm is required", "extent_mm")
    else:
        e2 = [_num(ctx, v, "extent_mm", positive=True) for v in ext]
        extent = None if None in e2 else (e2[0] * MM, e2[1] * MM)

    gd = ctx.mapping(raw.get("grid"), "grid") or {}
    ctx.keys(gd, GRID_KEYS, "grid")
    dx = _num(ctx, gd["dx_mm"], "grid.dx_mm", positive=True) if "dx_mm" in gd else None
    zc = _num(ctx, gd["z_cell_um"], "grid.z_cell_um", positive=True) if "z_cell_um" in gd else 200.0
    caps = {}
    for key, default in (("max_cells", 60_000), ("transient_max_cells", 10_000), ("crosscheck_max_cells", 12_000),
                         ("crosscheck_transient_max_cells", 2_000)):
        v = gd.get(key, default)
        if isinstance(v, bool) or not isinstance(v, int) or not 100 <= v <= 2_000_000:
            ctx.error("bad-value", f"{key} must be an integer from 100 to 2000000, got {v!r}", f"grid.{key}")
            v = default
        caps[key] = v

    custom: dict[str, Material] = {}
    md = ctx.mapping(raw.get("materials"), "materials") or {}
    for mname, m in md.items():
        w = f"materials.{mname}"
        if not isinstance(mname, str) or not NAME_RE.match(mname):
            ctx.error("bad-value", f"'{mname}' is not a valid material name", w)
            continue
        if not isinstance(m, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(m, MAT_KEYS, w)
        k = _num(ctx, m.get("k_w_mk"), f"{w}.k_w_mk", positive=True) if "k_w_mk" in m else None
        kxy = _num(ctx, m.get("k_xy_w_mk"), f"{w}.k_xy_w_mk", positive=True) if "k_xy_w_mk" in m else k
        kz = _num(ctx, m.get("k_z_w_mk"), f"{w}.k_z_w_mk", positive=True) if "k_z_w_mk" in m else k
        cv = _num(ctx, m.get("cv_j_m3k"), f"{w}.cv_j_m3k", positive=True) if "cv_j_m3k" in m else None
        if kxy is None or kz is None or cv is None:
            ctx.error("missing-key", "needs k_w_mk (or k_xy_w_mk and k_z_w_mk) and cv_j_m3k", w)
            continue
        custom[mname] = Material(mname, kxy, kz, cv, str(m.get("source", "")))

    layers: list[Layer] = []
    lnames: set[str] = set()
    for i, ld in enumerate(ctx.seq(raw.get("layers"), "layers")):
        w = f"layers[{i}]"
        if not isinstance(ld, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(ld, LAYER_KEYS, w)
        n = ctx.string(ld, "name", w, pattern=NAME_RE)
        th = _num(ctx, ld.get("thickness_um"), f"{w}.thickness_um", positive=True) if "thickness_um" in ld else None
        if "thickness_um" not in ld:
            ctx.error("missing-key", "is required", f"{w}.thickness_um")
        mat = _material(ctx, ld, w, custom)
        if "material" not in ld:
            ctx.error("missing-key", "is required", f"{w}.material")
        rect = _rect(ctx, ld["rect_mm"], f"{w}.rect_mm") if "rect_mm" in ld else None
        fill = _material(ctx, {"material": ld["fill"]}, w, custom, "material") if "fill" in ld else None
        cells = ld.get("cells")
        if cells is not None and (isinstance(cells, bool) or not isinstance(cells, int) or not 1 <= cells <= 100):
            ctx.error("bad-value", "cells must be an integer from 1 to 100", f"{w}.cells")
            cells = None
        if n in lnames:
            ctx.error("duplicate-id", f"layer '{n}' appears twice", w)
        if n:
            lnames.add(n)
        if n and th and mat:
            layers.append(Layer(n, th * UM, mat, rect, fill, cells))
    if not layers and "layers" not in raw:
        ctx.error("missing-key", "is required: the stack of layers, bottom to top", "layers")
    layer_by = {la.name: la for la in layers}

    blocks: list[Block] = []
    bnames: set[str] = set()
    for i, bd in enumerate(ctx.seq(raw.get("blocks"), "blocks")):
        w = f"blocks[{i}]"
        if not isinstance(bd, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(bd, BLOCK_KEYS, w)
        n = ctx.string(bd, "name", w, pattern=NAME_RE)
        lay = ctx.string(bd, "layer", w)
        if lay and lay not in layer_by:
            ctx.error("unknown-layer", f"layer '{lay}' is not defined (layers: {', '.join(layer_by) or 'none'})", f"{w}.layer")
            lay = None
        rect = _rect(ctx, bd.get("rect_mm"), f"{w}.rect_mm") if "rect_mm" in bd else None
        if "rect_mm" not in bd:
            ctx.error("missing-key", "is required", f"{w}.rect_mm")
        if rect and extent and (rect[0] < -1e-9 or rect[1] < -1e-9 or rect[2] > extent[0] + 1e-9 or rect[3] > extent[1] + 1e-9):
            ctx.error("bad-value", "the rectangle is outside the extent of the study", f"{w}.rect_mm")
            rect = None
        has_stack = "stack" in bd
        if "power_w" in bd and "power_w_mm2" in bd:
            ctx.error("conflict", "give power_w or power_w_mm2, not both", w)
        power = 0.0
        if "power_w" in bd:
            power = _num(ctx, bd["power_w"], f"{w}.power_w", nonneg=True) or 0.0
        elif "power_w_mm2" in bd and rect:
            d = _num(ctx, bd["power_w_mm2"], f"{w}.power_w_mm2", nonneg=True) or 0.0
            power = d * (rect[2] - rect[0]) / MM * (rect[3] - rect[1]) / MM
        if has_stack and power:
            ctx.error("conflict", "a stack takes the power of each element: remove power_w", w)
        heat = bd.get("heat_at", "volume")
        if heat not in HEAT_AT:
            ctx.error("bad-value", f"heat_at must be one of {', '.join(HEAT_AT)}", f"{w}.heat_at")
            heat = "volume"
        mat = None
        if "material" in bd or any(k in bd for k in OVERRIDE_KEYS):
            mat = _material(ctx, bd, w, custom, default=layer_by[lay].material if lay else None)
        limit = _num(ctx, bd["limit_c"], f"{w}.limit_c") if "limit_c" in bd else None
        prof = _profile(ctx, bd.get("profile"), f"{w}.profile")
        bdx = _num(ctx, bd["dx_mm"], f"{w}.dx_mm", positive=True) if "dx_mm" in bd else None
        bdx = bdx * MM if bdx else None
        stack = tuple(_expand_stack(ctx, bd.get("stack"), f"{w}.stack", custom)) if has_stack else ()
        if has_stack and lay in layer_by:
            tot = sum(e.thickness for e in stack)
            if tot > layer_by[lay].thickness * (1 + 1e-9):
                ctx.error("bad-value", f"the stack is {tot / UM:g} um thick, layer '{lay}' is {layer_by[lay].thickness / UM:g} um", f"{w}.stack")
            elif tot < layer_by[lay].thickness * (1 - 1e-9):
                ctx.warn("stack-short", f"the stack is {tot / UM:g} um thick, layer '{lay}' {layer_by[lay].thickness / UM:g} um: the rest of "
                         "the layer above the stack keeps the material of the layer", w)
        if n in bnames:
            ctx.error("duplicate-id", f"block '{n}' appears twice", w)
        if n:
            bnames.add(n)
        if n and lay and rect:
            blocks.append(Block(n, lay, rect, power, heat, mat, limit, prof, stack, bdx, str(bd.get("source", ""))))

    faces: dict[str, tuple[Face, ...]] = {}
    bd = ctx.mapping(raw.get("boundary"), "boundary") or {}
    for fname, spec in bd.items():
        w = f"boundary.{fname}"
        if fname not in FACES:
            ctx.error("unknown-key", f"unknown face '{fname}' (faces: {', '.join(FACES)})", w)
            continue
        out = []
        for j, f in enumerate(spec if isinstance(spec, list) else [spec]):
            wj = f"{w}[{j}]" if isinstance(spec, list) else w
            fo = _face(ctx, f, wj)
            if fo:
                out.append(fo)
        if out:
            faces[fname] = tuple(out)
    if "boundary" not in raw:
        ctx.error("missing-key", "is required: at least one face must lose heat (for example top: {h_w_m2k: 10})", "boundary")

    tr = None
    if "transient" in raw:
        td = ctx.mapping(raw["transient"], "transient") or {}
        ctx.keys(td, TRANSIENT_KEYS, "transient")
        dur = _num(ctx, td.get("duration_s"), "transient.duration_s", positive=True) if "duration_s" in td else None
        if "duration_s" not in td:
            ctx.error("missing-key", "is required", "transient.duration_s")
        first = _num(ctx, td["first_step_s"], "transient.first_step_s", positive=True) if "first_step_s" in td else None
        po = td.get("steps_per_octave", 4)
        if isinstance(po, bool) or not isinstance(po, int) or not 1 <= po <= 16:
            ctx.error("bad-value", "steps_per_octave must be an integer from 1 to 16", "transient.steps_per_octave")
            po = 4
        init = _num(ctx, td["initial_c"], "transient.initial_c") if "initial_c" in td else None
        if dur:
            tr = Transient(dur, first, po, init)

    cases = _cases(ctx, raw.get("cases"), blocks, layers, faces)
    search = None
    if "find_resistance" in raw:
        sd = ctx.mapping(raw["find_resistance"], "find_resistance") or {}
        ctx.keys(sd, SEARCH_KEYS, "find_resistance")
        face = sd.get("face", "top")
        entry = sd.get("entry", 0)
        if face not in faces or isinstance(entry, bool) or not isinstance(entry, int) or not 0 <= entry < len(faces.get(face, ())):
            ctx.error("bad-value", "face and entry must name an entry of `boundary`", "find_resistance")
        elif faces[face][entry].kind != "r":
            ctx.error("bad-value", "the searched boundary entry must be a resistance (r_k_w)", "find_resistance")
        else:
            lo = _num(ctx, sd.get("lo", 1e-3), "find_resistance.lo", positive=True)
            hi = _num(ctx, sd.get("hi", 100.0), "find_resistance.hi", positive=True)
            tol = _num(ctx, sd.get("tol", 0.005), "find_resistance.tol", positive=True)
            cn = tuple(sd.get("cases") or ())
            bad = [c for c in cn if c not in {c.name for c in cases}]
            if bad:
                ctx.error("unknown-case", f"unknown case(s): {', '.join(map(str, bad))}", "find_resistance.cases")
            targets = []
            names = [b.name for b in blocks] + [f"{b.name}.{e.name}" for b in blocks for e in b.stack]
            for j, t in enumerate(ctx.seq(sd.get("limits"), "find_resistance.limits")):
                wt = f"find_resistance.limits[{j}]"
                if not isinstance(t, dict):
                    ctx.error("bad-type", "must be a mapping", wt)
                    continue
                ctx.keys(t, TARGET_KEYS, wt)
                match = t.get("match")
                match = [match] if isinstance(match, str) else (match or [])
                if not all(isinstance(m, str) for m in match) or not any(fnmatch.fnmatchcase(n, m) for m in match for n in names) and match:
                    ctx.error("unknown-block", "match must name blocks or stack elements", f"{wt}.match")
                    continue
                lim_t = _num(ctx, t["limit_c"], f"{wt}.limit_c") if "limit_c" in t else None
                title = str(t.get("title", f"{lim_t:g} C" if lim_t else ""))
                targets.append(Target(title, tuple(match), lim_t))
            mc = sd.get("max_cells", 30_000)
            if isinstance(mc, bool) or not isinstance(mc, int) or not 100 <= mc <= 2_000_000:
                ctx.error("bad-value", "max_cells must be an integer from 100 to 2000000", "find_resistance.max_cells")
                mc = 30_000
            if lo and hi and tol and lo < hi and not bad:
                search = Search(face, entry, lo, hi, tol, cn, tuple(targets), mc)
            elif lo and hi and lo >= hi:
                ctx.error("bad-value", "lo must be below hi", "find_resistance")

    report = _report(ctx, raw.get("report"), blocks) if "report" in raw else None
    if name is None or extent is None or amb is None or lim is None:
        return None
    study = Study(name, "package", extent, tuple(layers), tuple(blocks), (), faces, amb, lim, tr, tuple(cases), search,
                  str(raw.get("description", "")), dx * MM if dx else None, zc * UM, caps["max_cells"], caps["crosscheck_max_cells"],
                  caps["transient_max_cells"], [], source, report)
    study.crosscheck_transient_max_cells = caps["crosscheck_transient_max_cells"]
    return study


def _report(ctx: _Ctx, raw, blocks) -> Report | None:
    rd = ctx.mapping(raw, "report") or {}
    ctx.keys(rd, REPORT_KEYS, "report")
    names = [b.name for b in blocks] + [f"{b.name}.{e.name}" for b in blocks for e in b.stack]
    groups = []
    for i, g in enumerate(ctx.seq(rd.get("groups"), "report.groups")):
        w = f"report.groups[{i}]"
        if not isinstance(g, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(g, GROUP_KEYS, w)
        title = ctx.string(g, "title", w)
        match = g.get("match")
        match = [match] if isinstance(match, str) else match
        if not (isinstance(match, list) and match and all(isinstance(x, str) for x in match)):
            ctx.error("bad-type", "match must be a block name pattern or a list of them", f"{w}.match")
            continue
        if not any(fnmatch.fnmatchcase(n, p) for p in match for n in names):
            ctx.error("unknown-block", f"{match} matches no block or stack element", f"{w}.match")
            continue
        lims = tuple(_num(ctx, v, f"{w}.limits_c") for v in ctx.seq(g.get("limits_c"), f"{w}.limits_c"))
        if title and None not in lims:
            groups.append(Group(title, tuple(match), lims))
    times = tuple(_num(ctx, v, "report.times_s", positive=True) for v in ctx.seq(rd.get("times_s"), "report.times_s"))
    return Report(tuple(groups), tuple(t for t in times if t is not None))


def _face(ctx: _Ctx, f, where: str) -> Face | None:
    if not isinstance(f, dict):
        ctx.error("bad-type", "must be a mapping with h_w_m2k, r_k_w or t_c", where)
        return None
    ctx.keys(f, FACE_KEYS, where)
    kinds = [k for k in ("h_w_m2k", "r_k_w", "t_c") if k in f]
    if len(kinds) != 1:
        ctx.error("bad-value", "give exactly one of h_w_m2k, r_k_w, t_c", where)
        return None
    k = kinds[0]
    v = _num(ctx, f[k], f"{where}.{k}", positive=(k != "t_c"))
    rect = _rect(ctx, f["rect_mm"], f"{where}.rect_mm") if "rect_mm" in f else None
    if v is None or ("rect_mm" in f and rect is None):
        return None
    return Face({"h_w_m2k": "h", "r_k_w": "r", "t_c": "t"}[k], v, rect)


def _cases(ctx: _Ctx, raw, blocks, layers, faces) -> list[Case]:
    out: list[Case] = []
    names: set[str] = set()
    block_names = [b.name for b in blocks] + [f"{b.name}.{e.name}" for b in blocks for e in b.stack]
    for i, cd in enumerate(ctx.seq(raw, "cases")):
        w = f"cases[{i}]"
        if not isinstance(cd, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(cd, CASE_KEYS, w)
        n = ctx.string(cd, "name", w, pattern=NAME_RE)
        if n in names:
            ctx.error("duplicate-id", f"case '{n}' appears twice", w)
        bo, lo = {}, {}
        for pat, ov in (ctx.mapping(cd.get("blocks"), f"{w}.blocks") or {}).items():
            wp = f"{w}.blocks.{pat}"
            if not any(fnmatch.fnmatchcase(b, str(pat)) for b in block_names):
                ctx.error("unknown-block", f"'{pat}' matches no block or stack element", wp)
                continue
            if isinstance(ov, dict):
                ctx.keys(ov, CASE_BLOCK_KEYS, wp)
                bo[str(pat)] = {k: _num(ctx, v, f"{wp}.{k}", nonneg=(k in ("power_w", "power_scale"))) for k, v in ov.items() if k in CASE_BLOCK_KEYS}
            else:
                ctx.error("bad-type", "must be a mapping", wp)
        for pat, ov in (ctx.mapping(cd.get("layers"), f"{w}.layers") or {}).items():
            wp = f"{w}.layers.{pat}"
            if not any(fnmatch.fnmatchcase(la.name, str(pat)) for la in layers):
                ctx.error("unknown-layer", f"'{pat}' matches no layer", wp)
                continue
            if isinstance(ov, dict):
                ctx.keys(ov, OVERRIDE_KEYS, wp)
                lo[str(pat)] = {k: _num(ctx, v, f"{wp}.{k}", positive=True) for k, v in ov.items() if k in OVERRIDE_KEYS}
            else:
                ctx.error("bad-type", "must be a mapping", wp)
        fo = {}
        for key, ov in (ctx.mapping(cd.get("boundary"), f"{w}.boundary") or {}).items():
            wp = f"{w}.boundary.{key}"
            face, _, rest = str(key).partition("[")
            entry = int(rest.rstrip("]")) if rest.rstrip("]").isdigit() else 0
            if face not in faces or entry >= len(faces[face]):
                ctx.error("unknown-face", f"'{key}' is not an entry of `boundary`", wp)
                continue
            nf = _face(ctx, ov, wp) if isinstance(ov, dict) else None
            if nf:
                fo[(face, entry)] = nf
        amb = _num(ctx, cd["ambient_c"], f"{w}.ambient_c") if "ambient_c" in cd else None
        if n:
            names.add(n)
            tr_on = cd.get("transient", True)
            if not isinstance(tr_on, bool):
                ctx.error("bad-type", "must be true or false", f"{w}.transient")
                tr_on = True
            out.append(Case(n, str(cd.get("description", "")), tr_on, bo, lo, {f"{k[0]}[{k[1]}]": v for k, v in fo.items()}, amb))
    return out


def apply_case(study: Study, case: Case | None) -> Study:
    """A copy of the study with the overrides of a case. Patterns are shell patterns (`hbm_s*.dram*`); later keys win."""
    if case is None:
        return study
    layers = []
    for la in study.layers:
        m = la.material
        for pat, ov in case.layers.items():
            if fnmatch.fnmatchcase(la.name, pat):
                m = m.with_(ov.get("k_w_mk"), ov.get("k_xy_w_mk"), ov.get("k_z_w_mk"), ov.get("cv_j_m3k"))
        layers.append(replace(la, material=m))

    def over(name: str, power: float, limit, mat: Material | None):
        for pat, ov in case.blocks.items():
            if fnmatch.fnmatchcase(name, pat):
                if ov.get("power_w") is not None:
                    power = ov["power_w"]
                if ov.get("power_scale") is not None:
                    power *= ov["power_scale"]
                if ov.get("limit_c") is not None:
                    limit = ov["limit_c"]
                if mat is not None and any(ov.get(k) is not None for k in OVERRIDE_KEYS):
                    mat = mat.with_(ov.get("k_w_mk"), ov.get("k_xy_w_mk"), ov.get("k_z_w_mk"), ov.get("cv_j_m3k"))
        return power, limit, mat

    blocks = []
    layer_mat = {la.name: la.material for la in layers}
    for b in study.blocks:
        if b.stack:
            els = []
            for e in b.stack:
                p, lim, m = over(f"{b.name}.{e.name}", e.power_w, e.limit_c, e.material)
                els.append(replace(e, power_w=p, limit_c=lim, material=m))
            blocks.append(replace(b, stack=tuple(els)))
        else:
            p, lim, m = over(b.name, b.power_w, b.limit_c, b.material or layer_mat[b.layer])
            blocks.append(replace(b, power_w=p, limit_c=lim, material=m if (b.material is not None or m != layer_mat[b.layer]) else None))
    faces = {k: list(v) for k, v in study.faces.items()}
    for key, nf in case.faces.items():
        face, _, rest = key.partition("[")
        faces[face][int(rest.rstrip("]"))] = nf
    return replace(study, layers=tuple(layers), blocks=tuple(blocks), faces={k: tuple(v) for k, v in faces.items()},
                   ambient_c=case.ambient_c if case.ambient_c is not None else study.ambient_c, cases=(), search=None,
                   transient=study.transient if case.transient else None)
