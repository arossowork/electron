"""The thermal model of a chip build, made from what the flow leaves in `build/<pdk>/runs/icflow/`:

- the die outline and the place of every instance: `final/def/<top>.def` (after `pnr`);
- the power: `55-openroad-stapostpnr/<corner>/power.rpt` of `sta` (OpenSTA `report_power` of the routed design with the
  extracted parasitics, default switching activity), one report per analysed corner, by default the one with the highest total;
  the report gives the power per group (sequential, combinational, clock, macro, pad), not per instance, so a group's power is
  shared equally among the instances of the group (see `classify`), and fill, tap and decap cells get none;
- the layer stack of the PDK, reduced to one effective layer (`pdk_stack`, `effective_beol`): the thickness is twice the sum of
  the metal thicknesses (the dielectric between metals as thick as the metal; ESTIMATE), the conductivity the area-weighted mix of
  aluminium and SiO2 (in plane a parallel mix with the metal area fraction, through the layers a mix with the via area fraction);
  a different assumption changes the result by far less than the die and package it sits in (a few thousandths of a kelvin per
  watt, since the stack is micrometres thick);
- the package and cooling from the `thermal:` key (`spec.py`).

The temperature that the timing corners assume comes from the corner names (`nom_ss_100C_1v60` is 100 C)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .. import settings
from ..tools.runner import Mount
from .materials import MATERIALS, Material
from .model import Face, Layer, PowerMap, Study, Transient
from .spec import DEFAULT_COOLING, ThermalSpec

MM = 1e-3
UM = 1e-6
ACTIVE_UM = 2.0           # the device layer where the power is released (ESTIMATE: the top few micrometres of the die)
BUMP_UM = 60.0            # flip-chip: bump and underfill layer between the die and the substrate (ESTIMATE)
MAX_BINS = 32

# Metal thicknesses of the routing layers (um) from the tech LEF of the pinned image (THICKNESS of li1 ... met5 and
# Metal1 ... Metal5). `parse_tlef` reads them again from the image at run time; this is the fallback and the test reference.
PDK_STACKS: dict[str, tuple[tuple[str, float], ...]] = {
    "sky130A": (("li1", 0.1), ("met1", 0.35), ("met2", 0.35), ("met3", 0.8), ("met4", 0.8), ("met5", 1.2)),
    "gf180mcuD": (("Metal1", 0.54), ("Metal2", 0.54), ("Metal3", 0.54), ("Metal4", 0.54), ("Metal5", 1.19)),
}

_POWER_ROW = re.compile(r"^(Sequential|Combinational|Clock|Macro|Pad|Total)\s+(\S+)\s+(\S+)\s+(\S+)\s+(\S+)", re.M)
_CORNER_T = re.compile(r"_(n?)(\d+)C_")
_NONE = re.compile(r"^(fill|decap|tap|endcap|filltie|antenna|diode|lpflow_)")
_SEQ = re.compile(r"^(s?e?dfx|sdf|edf|dfr|dfb|dfs|dff|dfxtp|dlx|dlr|dlb|dlclkp|sdlclkp|latq|latr|lats|icgt)")
_CLOCK_INST = re.compile(r"^(clkbuf_|clkload|clkinv_)")


class ChipInputError(RuntimeError):
    """An input of the model that the flow did not leave (a message for the user)."""


@dataclass
class DefData:
    die: tuple[float, float, float, float]        # um
    comps: list[tuple[str, str, float, float]]    # name, cell, x um, y um (lower-left corner)


def parse_power_report(text: str) -> dict[str, dict[str, float]]:
    """{group: {internal, switching, leakage, total}} W from a `report_power` listing."""
    out = {}
    for m in _POWER_ROW.finditer(text):
        try:
            internal, switching, leakage, total = (float(m.group(i)) for i in range(2, 6))
        except ValueError:
            continue
        out[m.group(1)] = {"internal": internal, "switching": switching, "leakage": leakage, "total": total}
    return out


def power_reports(run_dir: Path) -> dict[str, Path]:
    """{corner: power.rpt} of the sta step of the run."""
    out = {}
    for d in sorted(run_dir.glob("*-openroad-stapostpnr")):
        for p in sorted(d.glob("*/power.rpt")):
            out[p.parent.name] = p
    return out


def pick_corner(reports: dict[str, dict], want: str) -> tuple[str, dict]:
    if not reports:
        raise ChipInputError("no power report in the results of `sta` (runs/icflow/*-openroad-stapostpnr/<corner>/power.rpt)")
    if want != "worst":
        if want not in reports:
            raise ChipInputError(f"power_corner {want!r} is not a corner of this build (corners: {', '.join(sorted(reports))})")
        return want, reports[want]
    name = max(sorted(reports), key=lambda c: reports[c].get("Total", {}).get("total", 0.0))
    return name, reports[name]


def corner_temperatures(corners) -> dict[str, float]:
    out = {}
    for c in corners or ():
        m = _CORNER_T.search(c)
        if m:
            out[c] = -float(m.group(2)) if m.group(1) else float(m.group(2))
    return out


def parse_def(text: str) -> DefData:
    units = re.search(r"UNITS\s+DISTANCE\s+MICRONS\s+(\d+)", text)
    die = re.search(r"DIEAREA\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)", text)
    if not units or not die:
        raise ChipInputError("the DEF has no UNITS or DIEAREA")
    u = float(units.group(1))
    x0, y0, x1, y1 = (int(die.group(i)) / u for i in range(1, 5))
    start = re.search(r"^COMPONENTS\s+\d+\s*;", text, re.M)
    end = re.search(r"^END COMPONENTS", text, re.M)
    comps = []
    if start and end:
        body = text[start.end():end.start()]
        for rec in body.split(";"):
            m = re.match(r"\s*-\s+(\S+)\s+(\S+)", rec)
            p = re.search(r"\+\s+(?:PLACED|FIXED|COVER)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)", rec)
            if m and p:
                comps.append((m.group(1), m.group(2), int(p.group(1)) / u, int(p.group(2)) / u))
    return DefData((x0, y0, x1, y1), comps)


def classify(inst: str, cell: str) -> str:
    """The power group of an instance: `none` (fill, tap, decap, diode), `clock` (a clock tree cell, by its name), `seq`
    (a flip-flop, latch or clock gate, by its cell name) or `comb`."""
    base = cell.split("__")[-1].lower()
    if _NONE.match(base):
        return "none"
    if _CLOCK_INST.match(inst):
        return "clock"
    if _SEQ.match(base) and not base.startswith("dly"):
        return "seq"
    return "comb"


def distribute(groups: dict[str, dict], comps: list[tuple[str, str, float, float]], scale: float) -> tuple[list[float], dict]:
    """Power of each component, W: the group totals of the report (times `scale`) shared equally among the instances of the
    group. A group with power and no instance (a macro, a pad ring) is shared among all instances that burn power. Returns the
    list and a record of the shares."""
    cls = [classify(n, c) for n, c, _, _ in comps]
    want = {"seq": groups.get("Sequential", {}).get("total", 0.0), "comb": groups.get("Combinational", {}).get("total", 0.0),
            "clock": groups.get("Clock", {}).get("total", 0.0)}
    extra = groups.get("Macro", {}).get("total", 0.0) + groups.get("Pad", {}).get("total", 0.0)
    live = [i for i, c in enumerate(cls) if c != "none"]
    if not live:
        raise ChipInputError("the DEF has no instance that can burn power")
    counts = {k: cls.count(k) for k in want}
    power = [0.0] * len(comps)
    unplaced = 0.0
    for k, total in want.items():
        if counts[k]:
            for i, c in enumerate(cls):
                if c == k:
                    power[i] += total * scale / counts[k]
        else:
            unplaced += total
    spread = (unplaced + extra) * scale
    for i in live:
        power[i] += spread / len(live)
    return power, {"instances": {k: counts[k] for k in counts} | {"none": cls.count("none")},
                   "spread_w": spread, "group_w": {k: v * scale for k, v in want.items()}}


def parse_tlef(text: str) -> list[tuple[str, float]]:
    """(layer, THICKNESS um) of the routing layers of a tech LEF, in file order."""
    out = []
    for m in re.finditer(r"^LAYER\s+(\S+)\s*\n(.*?)^END\s+\1", text, re.M | re.S):
        body = m.group(2)
        if re.search(r"TYPE\s+ROUTING", body):
            t = re.search(r"THICKNESS\s+([0-9.eE+-]+)", body)
            if t:
                out.append((m.group(1), float(t.group(1))))
    return out


def effective_beol(stack: list[tuple[str, float]], metal_fraction: float, via_fraction: float) -> tuple[float, Material, str]:
    """(thickness m, material, note) of the metal stack as one layer. See the module docstring."""
    t_um = 2.0 * sum(t for _, t in stack)
    al, ox = MATERIALS["aluminium"], MATERIALS["silicon_dioxide"]
    k_xy = metal_fraction * al.k_xy + (1 - metal_fraction) * ox.k_xy
    k_z = via_fraction * al.k_z + (1 - via_fraction) * ox.k_z
    cv = metal_fraction * al.cv + (1 - metal_fraction) * ox.cv
    mat = Material("beol_effective", k_xy, k_z, cv, "area-weighted aluminium and SiO2 (ESTIMATE of the metal density)")
    names = "+".join(n for n, _ in stack)
    return t_um * UM, mat, (f"BEOL: {names}, thickness {t_um:.3g} um (twice the metal thickness), k in plane {k_xy:.3g} and through "
                            f"{k_z:.3g} W/(m K) (metal area {metal_fraction:g}, via area {via_fraction:g}; ESTIMATE)")


def read_stack(project, runner, resolved: dict) -> tuple[list[tuple[str, float]], str]:
    """The metal stack: from the tech LEF in the image when the runner can read it, else the table of this module."""
    leffs = resolved.get("TECH_LEFS") or {}
    path = next((v for k, v in leffs.items() if k.startswith("nom")), None) or next(iter(leffs.values()), None)
    if path and runner is not None:
        try:
            res = runner.run(["cat", path], settings.BUILD_MOUNT, [Mount(project.build_dir, settings.BUILD_MOUNT)], timeout=60)
            stack = parse_tlef(res.stdout) if res.returncode == 0 else []
            if stack:
                return stack, f"metal thicknesses from the tech LEF {Path(path).name} of the image"
        except Exception:  # noqa: BLE001  the table is the fallback for any tool problem
            pass
    if project.pdk.name in PDK_STACKS:
        return list(PDK_STACKS[project.pdk.name]), f"metal thicknesses from the table of icflow for {project.pdk.name} (tech LEF of the pinned image)"
    raise ChipInputError(f"no metal stack for PDK {project.pdk.name}")


def _bins(die_w: float, die_h: float, n_inst: int) -> tuple[int, int]:
    n = int(min(MAX_BINS, max(4, round((n_inst ** 0.5) / 1.5))))
    return (n, max(1, round(n * die_h / die_w))) if die_w >= die_h else (max(1, round(n * die_w / die_h)), n)


def build_study(project, spec: ThermalSpec, def_data: DefData, groups: dict, corner: str, stack_note_stack, max_cells=None) -> tuple[Study, dict]:
    """The `Study` of a build and a record of its inputs."""
    stack, stack_note = stack_note_stack
    dx0, dy0, dx1, dy1 = def_data.die
    design_w, design_h = (dx1 - dx0) * UM, (dy1 - dy0) * UM
    if spec.die_mm:
        die_w, die_h = spec.die_mm[0] * MM, spec.die_mm[1] * MM
        if die_w < design_w - 1e-12 or die_h < design_h - 1e-12:
            raise ChipInputError(f"die_mm {spec.die_mm} is smaller than the design ({design_w / MM:.4g} x {design_h / MM:.4g} mm)")
        off = spec.offset_mm if spec.offset_mm else ((die_w - design_w) / 2 / MM, (die_h - design_h) / 2 / MM)
        ox, oy = off[0] * MM, off[1] * MM
        if ox < 0 or oy < 0 or ox + design_w > die_w + 1e-12 or oy + design_h > die_h + 1e-12:
            raise ChipInputError("offset_mm puts the design outside the die")
    else:
        die_w, die_h, ox, oy = design_w, design_h, 0.0, 0.0
    margin = spec.margin_mm * MM
    ext = (die_w + 2 * margin, die_h + 2 * margin)
    die = (margin, margin, margin + die_w, margin + die_h)
    pad_m = spec.pad_margin_mm * MM
    pad = (max(0.0, die[0] - pad_m), max(0.0, die[1] - pad_m), min(ext[0], die[2] + pad_m), min(ext[1], die[3] + pad_m))
    body = MATERIALS[spec.body_material]
    silicon = MATERIALS["silicon"]
    t_beol, beol_mat, beol_note = effective_beol(stack, spec.beol_metal_fraction, spec.beol_via_fraction)
    t_die = spec.die_thickness_um * UM
    t_active = ACTIVE_UM * UM
    if t_die <= t_active + 1e-9:
        raise ChipInputError("die_thickness_um must be larger than 2 um (the device layer)")
    attach_m, attach_t = MATERIALS[spec.die_attach[0]], spec.die_attach[1] * UM
    notes = [f"power: report_power of corner {corner} (sta, OpenSTA, default switching activity), scale {spec.power_scale:g}", beol_note, stack_note]
    if spec.mount == "wirebond":
        base_name, base_t = spec.base or ("copper", 150.0)
        layers = [Layer("pad", base_t * UM, MATERIALS[base_name], pad, body),
                  Layer("die_attach", attach_t, attach_m, die, body),
                  Layer("substrate", t_die - t_active, silicon, die, body),
                  Layer("active", t_active, silicon, die, body),
                  Layer("beol", t_beol, beol_mat, die, body),
                  Layer("package_top", spec.top_um * UM, body)]
        notes.append(f"wire bond: the back of the die on {spec.die_attach[0]} ({spec.die_attach[1]:g} um) on a {base_name} pad "
                     f"({base_t:g} um), the active side up under {spec.body_material}")
    else:
        base_name, base_t = spec.base or ("organic_substrate", 800.0)
        layers = [Layer("package_base", base_t * UM, MATERIALS[base_name]),
                  Layer("bumps", BUMP_UM * UM, MATERIALS["underfill"], die, body),
                  Layer("beol", t_beol, beol_mat, die, body),
                  Layer("active", t_active, silicon, die, body),
                  Layer("substrate", t_die - t_active, silicon, die, body),
                  Layer("die_attach", attach_t, attach_m, die, body),
                  Layer("package_top", spec.top_um * UM, body)]
        notes.append(f"flip chip: the active side down on {BUMP_UM:g} um of underfill on a {base_name} substrate ({base_t:g} um), the "
                     f"back of the die up through {spec.die_attach[0]} ({spec.die_attach[1]:g} um) under {spec.body_material}")
    cooling = spec.cooling or {}
    faces = {}
    for face in ("top", "bottom"):
        kind, val = cooling.get(face, DEFAULT_COOLING[face] if not cooling else None) or (None, None)
        if kind:
            faces[face] = (Face(kind, val),)
    if not spec.cooling:
        notes.append("cooling: the default (top h = 10 W/(m2 K), bottom 40 K/W): a small package in still air on a board; ESTIMATE, set `cooling`")
    # power on a raster of the design area
    nbx, nby = _bins(design_w, design_h, len(def_data.comps))
    power, share = distribute(groups, def_data.comps, spec.power_scale)
    xs = np.array([(c[2] - dx0) * UM for c in def_data.comps])
    ys = np.array([(c[3] - dy0) * UM for c in def_data.comps])
    hist, _, _ = np.histogram2d(ys, xs, bins=[nby, nbx], range=[[0, design_h], [0, design_w]], weights=np.array(power))
    if hist.sum() > 0:
        hist *= sum(power) / hist.sum()          # an instance on the die edge must not drop out of the raster
    x_edges = tuple(float(v) for v in margin + ox + np.linspace(0.0, design_w, nbx + 1))
    y_edges = tuple(float(v) for v in margin + oy + np.linspace(0.0, design_h, nby + 1))
    pm = PowerMap("die", "active", x_edges, y_edges, tuple(tuple(float(v) for v in row) for row in hist), heat_at="volume")
    study = Study(project.name, "chip", ext, tuple(layers), (), (pm,), faces, spec.ambient_c, spec.max_junction_c, None, (), None,
                  f"thermal model of {project.name} ({project.pdk.name})", None, 200e-6, max_cells or spec.max_cells, 12_000, 10_000,
                  notes, f"build/{project.pdk.name}")
    if spec.transient_s:
        study.transient = Transient(spec.transient_s)
    info = {"corner": corner, "die_um": [die_w / UM, die_h / UM], "bins": [nbx, nby], "share": share,
            "total_power_w": float(sum(power))}
    return study, info


def load_inputs(project, spec: ThermalSpec, runner):
    """Read the files of the build; returns the arguments of `build_study` and the corner temperature table."""
    run_dir = project.build_dir / settings.RUNS_DIR / settings.RUN_TAG
    resolved_file = run_dir / "resolved.json"
    if not resolved_file.is_file() or not list(run_dir.glob("*-openroad-stapostpnr")):
        raise ChipInputError("the results of `sta` are missing (run the stages before this one)")
    resolved = json.loads(resolved_file.read_text())
    def_file = run_dir / "final" / "def" / f"{project.top}.def"
    if not def_file.is_file():
        raise ChipInputError(f"the placed design is missing: runs/icflow/final/def/{project.top}.def")
    rpts = {c: parse_power_report(p.read_text(errors="replace")) for c, p in power_reports(run_dir).items()}
    rpts = {c: g for c, g in rpts.items() if "Total" in g}
    corner, groups = pick_corner(rpts, spec.power_corner)
    temps = corner_temperatures(resolved.get("STA_CORNERS"))
    return {"def": parse_def(def_file.read_text(errors="replace")), "groups": groups, "corner": corner,
            "stack": read_stack(project, runner, resolved), "temps": temps, "all_corner_power": {c: g["Total"]["total"] for c, g in rpts.items()}}
