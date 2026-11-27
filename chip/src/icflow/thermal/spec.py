"""The `thermal:` key of chip.yaml (optional stage `thermal`): a package and cooling description for the die of the build.
Dataclasses and the loader (`core.load` calls it with its own error collector `ctx`, as `core.specs` does). The keys, units and
defaults are in docs/chip-yaml.md, "thermal"."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field

from .materials import MATERIALS
from .model import DEFAULT_AMBIENT_C, DEFAULT_LIMIT_C

MOUNTS = ("wirebond", "flipchip")
CORNER_CHECKS = ("block", "warn", "off")
KEYS = ("ambient_c", "max_junction_c", "power_corner", "power_scale", "corner_check", "die_thickness_um", "die_mm", "offset_mm",
        "mount", "die_attach", "package", "cooling", "beol_metal_fraction", "beol_via_fraction", "crosscheck", "transient_s",
        "max_cells", "verifies")
ATTACH_KEYS = ("material", "thickness_um")
PACKAGE_KEYS = ("base", "body_material", "top_um", "margin_mm", "pad_margin_mm")
BASE_KEYS = ("material", "thickness_um")
COOLING_KEYS = ("top", "bottom")
FACE_KEYS = ("h_w_m2k", "r_k_w", "t_c")

# Defaults of the package model. Where there is no source these are ESTIMATE values of a small QFN on a board in still air:
# the cooling default is a convection coefficient of 10 W/(m2 K) on the top (natural convection in air is 5 to 25,
# Incropera, Table 1.1) and 40 K/W from the pad through the board to the ambient (the junction-to-ambient resistance of small
# QFN packages on a JEDEC board is 30 to 60 K/W). Replace them with your package and board.
DEFAULT_COOLING = {"top": ("h", 10.0), "bottom": ("r", 40.0)}


@dataclass(frozen=True)
class ThermalSpec:
    ambient_c: float = DEFAULT_AMBIENT_C
    max_junction_c: float = DEFAULT_LIMIT_C
    power_corner: str = "worst"                 # `worst`: the sta corner with the highest total power; else a corner name
    power_scale: float = 1.0
    corner_check: str = "block"
    die_thickness_um: float = 300.0
    die_mm: tuple[float, float] | None = None   # physical die; None: the die of the build (DEF DIEAREA)
    offset_mm: tuple[float, float] | None = None
    mount: str = "wirebond"
    die_attach: tuple[str, float] = ("die_attach_epoxy", 25.0)       # material, um
    base: tuple[str, float] | None = None       # pad or substrate under the die attach: material, um (default by mount)
    body_material: str = "mould_compound"
    top_um: float = 800.0                       # package body above the die
    margin_mm: float = 1.0                      # body around the die
    pad_margin_mm: float = 0.3                  # pad around the die (wirebond)
    cooling: dict = field(default_factory=dict)     # face -> (kind, value), kind h | r | t; empty: DEFAULT_COOLING
    beol_metal_fraction: float = 0.25
    beol_via_fraction: float = 0.02
    crosscheck: bool = True
    transient_s: float | None = None
    max_cells: int = 60_000
    verifies: tuple[str, ...] = ()
    digest: str = ""                            # hash of the parsed key: a changed key makes a stored result stale


def _face(ctx, f, where: str):
    if not isinstance(f, dict):
        ctx.error("bad-type", "must be a mapping with h_w_m2k, r_k_w or t_c", where)
        return None
    ctx.keys(f, FACE_KEYS, where)
    kinds = [k for k in FACE_KEYS if k in f]
    if len(kinds) != 1:
        ctx.error("bad-value", "give exactly one of h_w_m2k, r_k_w, t_c", where)
        return None
    v = ctx.number(f, kinds[0], where, positive=(kinds[0] != "t_c"))
    return None if v is None else ({"h_w_m2k": "h", "r_k_w": "r", "t_c": "t"}[kinds[0]], v)


def _material(ctx, v, where: str):
    if v not in MATERIALS:
        ctx.error("unknown-material", f"unknown material {v!r} (known: {', '.join(sorted(MATERIALS))})", where)
        return None
    return v


def load_thermal(ctx, raw) -> ThermalSpec | None:
    if raw is True or raw == {}:
        raw = {}
    td = ctx.mapping(raw, "thermal")
    if td is None:
        return None
    ctx.keys(td, KEYS, "thermal")
    amb = ctx.number(td, "ambient_c", "thermal")
    amb = DEFAULT_AMBIENT_C if amb is None else amb
    lim = ctx.number(td, "max_junction_c", "thermal")
    lim = DEFAULT_LIMIT_C if lim is None else lim
    if lim <= amb:
        ctx.error("bad-value", f"max_junction_c {lim:g} must be above ambient_c {amb:g}", "thermal.max_junction_c")
    corner = td.get("power_corner", "worst")
    if not isinstance(corner, str) or not corner.strip():
        ctx.error("bad-type", "must be `worst` or the name of an sta corner", "thermal.power_corner")
        corner = "worst"
    scale = ctx.number(td, "power_scale", "thermal", positive=True) or 1.0
    cc = td.get("corner_check", "block")
    if cc not in CORNER_CHECKS:
        ctx.error("bad-value", f"corner_check must be one of {', '.join(CORNER_CHECKS)}, got {cc!r}", "thermal.corner_check")
        cc = "block"
    thick = ctx.number(td, "die_thickness_um", "thermal", positive=True) or 300.0
    pair = {}
    for key in ("die_mm", "offset_mm"):
        v = td.get(key)
        pair[key] = None
        if v is not None:
            if not (isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) and not isinstance(x, bool) for x in v)
                    and (key == "offset_mm" or all(x > 0 for x in v))):
                ctx.error("bad-type", "must be a list of two numbers (mm)" + (", above 0" if key == "die_mm" else ""), f"thermal.{key}")
            else:
                pair[key] = (float(v[0]), float(v[1]))
    mount = td.get("mount", "wirebond")
    if mount not in MOUNTS:
        ctx.error("bad-value", f"mount must be one of {', '.join(MOUNTS)}, got {mount!r}", "thermal.mount")
        mount = "wirebond"
    attach = ("die_attach_epoxy", 25.0)
    if "die_attach" in td:
        ad = ctx.mapping(td["die_attach"], "thermal.die_attach") or {}
        ctx.keys(ad, ATTACH_KEYS, "thermal.die_attach")
        mname = _material(ctx, ad.get("material", attach[0]), "thermal.die_attach.material")
        t = ctx.number(ad, "thickness_um", "thermal.die_attach", positive=True)
        attach = (mname or attach[0], t or attach[1])
    base = None
    pk = ctx.mapping(td.get("package"), "thermal.package") or {}
    ctx.keys(pk, PACKAGE_KEYS, "thermal.package")
    if "base" in pk:
        bd = ctx.mapping(pk["base"], "thermal.package.base") or {}
        ctx.keys(bd, BASE_KEYS, "thermal.package.base")
        bm = _material(ctx, bd.get("material"), "thermal.package.base.material")
        bt = ctx.number(bd, "thickness_um", "thermal.package.base", positive=True)
        if bm and bt:
            base = (bm, bt)
        elif bm is None and "material" not in bd:
            ctx.error("missing-key", "is required", "thermal.package.base.material")
    body = _material(ctx, pk.get("body_material", "mould_compound"), "thermal.package.body_material") or "mould_compound"
    top_um = ctx.number(pk, "top_um", "thermal.package", positive=True) or 800.0
    margin = ctx.number(pk, "margin_mm", "thermal.package", positive=True) or 1.0
    pad_margin = ctx.number(pk, "pad_margin_mm", "thermal.package")
    pad_margin = 0.3 if pad_margin is None else pad_margin
    if pad_margin < 0:
        ctx.error("bad-value", "must not be negative", "thermal.package.pad_margin_mm")
        pad_margin = 0.3
    cooling: dict = {}
    cd = ctx.mapping(td.get("cooling"), "thermal.cooling") or {}
    ctx.keys(cd, COOLING_KEYS, "thermal.cooling")
    for face in COOLING_KEYS:
        if face in cd:
            f = _face(ctx, cd[face], f"thermal.cooling.{face}")
            if f:
                cooling[face] = f
    fractions = []
    for key, default in (("beol_metal_fraction", 0.25), ("beol_via_fraction", 0.02)):
        v = td.get(key, default)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1 or not math.isfinite(v):
            ctx.error("bad-value", f"{key} is a fraction from 0 to 1, got {v!r}", f"thermal.{key}")
            v = default
        fractions.append(float(v))
    cross = td.get("crosscheck", True)
    if not isinstance(cross, bool):
        ctx.error("bad-type", "must be true or false", "thermal.crosscheck")
        cross = True
    trans = ctx.number(td, "transient_s", "thermal", positive=True)
    mc = td.get("max_cells", 60_000)
    if isinstance(mc, bool) or not isinstance(mc, int) or not 1000 <= mc <= 1_000_000:
        ctx.error("bad-value", f"max_cells must be an integer from 1000 to 1000000, got {mc!r}", "thermal.max_cells")
        mc = 60_000
    digest = hashlib.sha256(json.dumps(td, sort_keys=True, default=str).encode()).hexdigest()[:16]
    return ThermalSpec(amb, lim, corner, scale, cc, thick, pair["die_mm"], pair["offset_mm"], mount, attach, base, body, top_um,
                       margin, pad_margin, cooling, fractions[0], fractions[1], cross, trans, mc, ctx.idlist(td, "verifies", "thermal"),
                       digest)
