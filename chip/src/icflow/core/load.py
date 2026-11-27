"""Load chip.yaml and requirements.yaml into a Project. Every problem is collected as an Issue, none is raised."""

from __future__ import annotations

import difflib
import re
from pathlib import Path

import yaml

from ..pdk import PDK_NAME
from .model import (ALL_STAGE_NAMES, DEFAULT_MAX_IR_DROP_PCT, METHODS, PRIORITIES, SIMULATORS, TEST_KINDS, TEST_LEVELS,
                    TEST_TIMING, Clock, Die, Issue, Limit, Pdk, Pnr, Project, Requirement, SimTest, Target)
from .profiles import PROFILES
from ..thermal.spec import load_thermal
from .specs import load_formal, load_fpga, load_spice

TOP_KEYS = ("name", "description", "top", "sources", "pdk", "clocks", "die", "pnr", "target", "tests", "limits",
            "max_ir_drop_pct", "fpga", "formal", "spice", "thermal")
REQ_FILE_KEYS = ("product", "requirements")
REQ_KEYS = ("id", "text", "priority", "verification", "acceptance", "source", "evidence")
ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_.-]*$")
NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
DUT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*(\.[A-Za-z_][A-Za-z0-9_$]*)+$")      # a hierarchical path: tb.dut
VERILOG_ID = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")
METRIC_RE = re.compile(r"^[a-z]+(\.[A-Za-z0-9_-]+)+$")


class _Ctx:
    def __init__(self) -> None:
        self.issues: list[Issue] = []

    def error(self, code: str, msg: str, where: str = "") -> None:
        self.issues.append(Issue("error", code, msg, where))

    def warn(self, code: str, msg: str, where: str = "") -> None:
        self.issues.append(Issue("warning", code, msg, where))

    def keys(self, obj: dict, allowed: tuple[str, ...], where: str) -> None:
        """Reject unknown keys and say which key was probably meant."""
        for k in sorted(obj, key=str):
            if k not in allowed:
                near = difflib.get_close_matches(str(k), allowed, n=1)
                hint = f"; did you mean '{near[0]}'?" if near else ""
                self.error("unknown-key", f"unknown key '{k}' (allowed: {', '.join(allowed)}){hint}",
                           f"{where}.{k}" if where else str(k))

    def mapping(self, v, where: str, required: bool = False):
        if v is None:
            if required:
                self.error("missing-key", "is required", where)
            return None
        if not isinstance(v, dict):
            self.error("bad-type", f"must be a mapping, got {type(v).__name__}", where)
            return None
        return v

    def seq(self, v, where: str):
        if v is None:
            return []
        if not isinstance(v, list):
            self.error("bad-type", f"must be a list, got {type(v).__name__}", where)
            return []
        return v

    def string(self, obj: dict, key: str, where: str, required: bool = True, pattern: re.Pattern | None = None):
        v = obj.get(key)
        w = f"{where}.{key}" if where else key
        if v is None:
            if required:
                self.error("missing-key", "is required", w)
            return None
        if not isinstance(v, str) or not v.strip():
            self.error("bad-type", "must be a non-empty string", w)
            return None
        if pattern and not pattern.match(v):
            self.error("bad-value", f"'{v}' is not a valid name", w)
            return None
        return v

    def number(self, obj: dict, key: str, where: str, positive: bool = False):
        v = obj.get(key)
        w = f"{where}.{key}" if where else key
        if v is None:
            return None
        if isinstance(v, bool) or not isinstance(v, (int, float)):
            self.error("bad-type", f"must be a number, got {v!r}", w)
            return None
        if positive and not v > 0:
            self.error("bad-value", f"must be greater than 0, got {v:g}", w)
            return None
        return float(v)

    def idlist(self, obj: dict, key: str, where: str) -> tuple[str, ...]:
        raw = obj.get(key)
        w = f"{where}.{key}"
        if raw is None:
            return ()
        if isinstance(raw, str):
            raw = [raw]
        if not isinstance(raw, list) or not all(isinstance(x, str) and x for x in raw):
            self.error("bad-type", "must be a list of requirement ids", w)
            return ()
        return tuple(raw)


def _strings(ctx: _Ctx, obj: dict, key: str, where: str, no_space: bool = False) -> tuple[str, ...]:
    """An optional list of non-empty strings (a lone string counts as a list of one)."""
    raw = obj.get(key)
    if raw is None:
        return ()
    if isinstance(raw, str):
        raw = [raw]
    ok = isinstance(raw, list) and all(isinstance(x, str) and x.strip() for x in raw)
    if not ok or (no_space and any(re.search(r"\s", x) for x in raw)):
        ctx.error("bad-type", "must be a list of non-empty strings" + (" without spaces" if no_space else ""), f"{where}.{key}")
        return ()
    return tuple(raw)


def _read_yaml(path: Path, ctx: _Ctx, required: bool):
    if not path.is_file():
        if required:
            ctx.error("missing-file", f"{path.name} not found in {path.parent}", path.name)
        return None
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        ctx.error("yaml-syntax", str(e).replace("\n", " "), path.name)
        return None
    if data is None:
        return {}
    if not isinstance(data, dict):
        ctx.error("bad-type", "the file must hold a mapping at the top level", path.name)
        return None
    return data


def load_requirements(raw: dict, ctx: _Ctx) -> tuple[str, list[Requirement]]:
    ctx.keys(raw, REQ_FILE_KEYS, "requirements.yaml")
    product = raw.get("product") if isinstance(raw.get("product"), str) else ""
    out: list[Requirement] = []
    seen: set[str] = set()
    for i, q in enumerate(ctx.seq(raw.get("requirements"), "requirements")):
        w = f"requirements[{i}]"
        if not isinstance(q, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(q, REQ_KEYS, w)
        rid = ctx.string(q, "id", w, pattern=ID_RE)
        if rid is None:
            continue
        w = f"requirements[{rid}]"
        if rid in seen:
            ctx.error("duplicate-id", f"requirement id '{rid}' appears twice", w)
            continue
        seen.add(rid)
        prio = q.get("priority", "must")
        if prio not in PRIORITIES:
            ctx.error("bad-value", f"priority must be one of {', '.join(PRIORITIES)}, got {prio!r}", f"{w}.priority")
            prio = "must"
        method = q.get("verification")
        if method is not None and method not in METHODS:
            ctx.error("bad-value", f"verification must be one of {', '.join(METHODS)}, got {method!r}",
                      f"{w}.verification")
            method = None
        ev = q.get("evidence")
        if ev is not None and not isinstance(ev, dict):
            ctx.error("bad-type", "evidence must be a mapping {status, artifact}", f"{w}.evidence")
            ev = None
        out.append(Requirement(id=rid, text=str(q.get("text") or ""), priority=prio, verification=method,
                               acceptance=str(q.get("acceptance") or ""), source=str(q.get("source") or ""),
                               evidence=ev))
    return product, out


def load_project(path: str | Path, pdk: str | None = None) -> tuple[Project | None, list[Issue]]:
    """(project, issues). The project is None when a structural error makes the rest meaningless; semantic checks
    (files, links, profile) are `core.validate`. `pdk` overrides `pdk.name` (the cell library then falls back to the
    PDK default, because a library of one PDK is wrong for another)."""
    root = Path(path).resolve()
    ctx = _Ctx()
    if not root.is_dir():
        ctx.error("missing-file", f"project folder {root} does not exist")
        return None, ctx.issues
    raw = _read_yaml(root / "chip.yaml", ctx, True)
    rraw = _read_yaml(root / "requirements.yaml", ctx, True)
    product, reqs = ("", [])
    if rraw is not None:
        product, reqs = load_requirements(rraw, ctx)
    if raw is None:
        return None, ctx.issues
    ctx.keys(raw, TOP_KEYS, "")
    name = ctx.string(raw, "name", "", pattern=NAME_RE)
    top = ctx.string(raw, "top", "", pattern=VERILOG_ID)
    desc = raw.get("description")
    if desc is not None and not isinstance(desc, str):
        ctx.error("bad-type", "must be a string", "description")
        desc = ""

    srcs = raw.get("sources")
    if isinstance(srcs, str):
        srcs = [srcs]
    if not isinstance(srcs, list) or not srcs or not all(isinstance(s, str) and s for s in srcs):
        ctx.error("bad-type" if srcs else "missing-key", "must be a non-empty list of paths or globs", "sources")
        srcs = []

    pd = ctx.mapping(raw.get("pdk"), "pdk", required=True)
    pname, lib = None, None
    if pd is not None:
        ctx.keys(pd, ("name", "cell_library"), "pdk")
        pname = ctx.string(pd, "name", "pdk", pattern=PDK_NAME)
        lib = ctx.string(pd, "cell_library", "pdk", required=False)
    if pdk is not None:
        if not PDK_NAME.match(pdk):
            ctx.error("bad-value", f"--pdk '{pdk}' is not a valid PDK name", "--pdk")
        elif pdk != pname:
            pname, lib = pdk, None
    from ..pdk import default_cell_library
    if pname and lib is None:
        lib = default_cell_library(pname)

    clocks: list[Clock] = []
    seen_ports: set[str] = set()
    for i, c in enumerate(ctx.seq(raw.get("clocks"), "clocks")):
        w = f"clocks[{i}]"
        if not isinstance(c, dict):
            ctx.error("bad-type", "must be a mapping {port, period_ns}", w)
            continue
        ctx.keys(c, ("port", "period_ns"), w)
        port = ctx.string(c, "port", w, pattern=VERILOG_ID)
        per = ctx.number(c, "period_ns", w, positive=True)
        if c.get("period_ns") is None:
            ctx.error("missing-key", "is required", f"{w}.period_ns")
        if port in seen_ports:
            ctx.error("duplicate-id", f"clock port '{port}' listed twice", w)
        if port and per is not None:
            seen_ports.add(port)
            clocks.append(Clock(port, per))

    target = None
    td = ctx.mapping(raw.get("target"), "target")
    if td is not None:
        prof = td.get("profile")
        if not isinstance(prof, str) or not prof:
            ctx.error("missing-key", "is required", "target.profile")
        elif prof not in PROFILES:
            near = difflib.get_close_matches(prof, PROFILES, n=1)
            ctx.error("unknown-profile", f"unknown profile '{prof}' (known: {', '.join(sorted(PROFILES))})"
                      + (f"; did you mean '{near[0]}'?" if near else ""), "target.profile")
        else:
            ctx.keys(td, ("profile",) + PROFILES[prof].options, "target")
            target = Target(prof, {k: v for k, v in td.items() if k != "profile"})

    die = Die()
    dd = ctx.mapping(raw.get("die"), "die", required=not (target and PROFILES[target.profile].fixes_die))
    if dd is not None and target and PROFILES[target.profile].fixes_die:
        ctx.error("die-fixed-by-profile", f"profile '{target.profile}' fixes the die size (from target.tiles): "
                  "remove `die` from chip.yaml", "die")
    elif dd is not None:
        ctx.keys(dd, ("utilization", "width_um", "height_um"), "die")
        u, wd, ht = (ctx.number(dd, k, "die", positive=True) for k in ("utilization", "width_um", "height_um"))
        if u is not None and u > 1:
            ctx.error("bad-value", f"utilization is a fraction in (0, 1], got {u:g}", "die.utilization")
        if u is not None and (wd is not None or ht is not None):
            ctx.error("conflict", "give either utilization or width_um and height_um, not both", "die")
        elif u is None and (wd is None or ht is None):
            ctx.error("missing-key", "give utilization, or both width_um and height_um", "die")
        else:
            die = Die(u, wd, ht)

    pnr = Pnr()
    pd = ctx.mapping(raw.get("pnr"), "pnr", required=False)
    if pd is not None:
        ctx.keys(pd, ("antenna_repair_iterations", "antenna_repair_margin_pct"), "pnr")
        it = ctx.number(pd, "antenna_repair_iterations", "pnr", positive=True)
        if it is not None and (it != int(it) or it > 20):
            ctx.error("bad-value", f"antenna_repair_iterations is a whole number from 1 to 20, got {it:g}",
                      "pnr.antenna_repair_iterations")
        mg = ctx.number(pd, "antenna_repair_margin_pct", "pnr")
        if mg is not None and not 0 <= mg < 100:
            ctx.error("bad-value", f"antenna_repair_margin_pct is a percentage in [0, 100), got {mg:g}",
                      "pnr.antenna_repair_margin_pct")
            mg = None
        if it is not None and (it != int(it) or it > 20):
            it = None
        pnr = Pnr(int(it) if it is not None else None, mg)

    tests: list[SimTest] = []
    names: set[str] = set()
    for i, t in enumerate(ctx.seq(raw.get("tests"), "tests")):
        w = f"tests[{i}]"
        if not isinstance(t, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(t, ("name", "kind", "bench", "level", "verifies", "plusargs", "timeout_s", "data", "timing", "corners", "dut",
                     "simulator", "simulator_args", "extra_sources"), w)
        n = ctx.string(t, "name", w, pattern=NAME_RE)
        bench = ctx.string(t, "bench", w)
        kind, level = t.get("kind", "sim"), t.get("level", "rtl")
        if kind not in TEST_KINDS:
            ctx.error("bad-value", f"kind must be one of {', '.join(TEST_KINDS)}, got {kind!r}", f"{w}.kind")
        if level not in TEST_LEVELS:
            ctx.error("bad-value", f"level must be one of {', '.join(TEST_LEVELS)}, got {level!r}", f"{w}.level")
        timing = t.get("timing", "functional")
        if timing not in TEST_TIMING:
            ctx.error("bad-value", f"timing must be one of {', '.join(TEST_TIMING)}, got {timing!r}", f"{w}.timing")
            timing = "functional"
        corners = _strings(ctx, t, "corners", w, no_space=True)
        dut = ctx.string(t, "dut", w, pattern=DUT_RE) if "dut" in t else None
        if timing != "sdf" and (corners or dut):
            ctx.error("bad-value", "corners and dut apply to `timing: sdf` tests only", w)
        if timing == "sdf" and level != "gate":
            ctx.error("bad-value", "`timing: sdf` needs `level: gate` (the SDF belongs to the routed netlist)", f"{w}.timing")
        if len(set(corners)) != len(corners):
            ctx.error("duplicate-id", "a corner is listed twice", f"{w}.corners")
        simulator = t.get("simulator", SIMULATORS[0])
        if simulator not in SIMULATORS:
            ctx.error("bad-value", f"simulator must be one of {', '.join(SIMULATORS)}, got {simulator!r}", f"{w}.simulator")
            simulator = SIMULATORS[0]
        sim_args = _strings(ctx, t, "simulator_args", w, no_space=True)
        if sim_args and simulator != "verilator":
            ctx.error("bad-value", "simulator_args only applies to `simulator: verilator`", f"{w}.simulator_args")
        if simulator == "verilator" and timing == "sdf":
            ctx.error("bad-value", "`timing: sdf` needs Icarus: Verilator does not model the delays of the specify blocks",
                      f"{w}.simulator")
        if n in names:
            ctx.error("duplicate-id", f"test name '{n}' appears twice", w)
        if n and bench and kind in TEST_KINDS and level in TEST_LEVELS:
            names.add(n)
            tests.append(SimTest(n, bench, level, kind, ctx.idlist(t, "verifies", w),
                                 _strings(ctx, t, "plusargs", w, no_space=True), ctx.number(t, "timeout_s", w, positive=True),
                                 _strings(ctx, t, "data", w), timing, corners, dut, simulator, sim_args,
                                 _strings(ctx, t, "extra_sources", w)))

    limits: list[Limit] = []
    lnames: set[str] = set()
    for i, lim in enumerate(ctx.seq(raw.get("limits"), "limits")):
        w = f"limits[{i}]"
        if not isinstance(lim, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(lim, ("name", "metric", "min", "max", "verifies"), w)
        n = ctx.string(lim, "name", w, pattern=NAME_RE)
        metric = ctx.string(lim, "metric", w)
        lo, hi = ctx.number(lim, "min", w), ctx.number(lim, "max", w)
        if metric is not None:
            if not METRIC_RE.match(metric) or metric.split(".")[0] not in ALL_STAGE_NAMES:
                ctx.error("bad-value", f"metric '{metric}' must be '<stage>.<key>[.<key>...]' with stage one of "
                          f"{', '.join(ALL_STAGE_NAMES)}", f"{w}.metric")
                metric = None
        if lo is None and hi is None:
            ctx.error("missing-key", "needs min, max or both", w)
        elif lo is not None and hi is not None and lo > hi:
            ctx.error("bad-value", f"min {lo:g} is above max {hi:g}", w)
            lo = hi = None
        if n in lnames:
            ctx.error("duplicate-id", f"limit name '{n}' appears twice", w)
        if n and metric and (lo is not None or hi is not None):
            lnames.add(n)
            limits.append(Limit(n, metric, lo, hi, ctx.idlist(lim, "verifies", w)))

    ir_limit = ctx.number(raw, "max_ir_drop_pct", "", positive=True)
    if ir_limit is not None and ir_limit > 100:
        ctx.error("bad-value", f"is a percent of the supply in (0, 100], got {ir_limit:g}", "max_ir_drop_pct")
        ir_limit = None
    if any(i.severity == "error" for i in ctx.issues) and not (name and top and pname):
        return None, ctx.issues
    project = Project(dir=root, name=name or root.name, description=desc or "", top=top or "", sources=tuple(srcs),
                      pdk=Pdk(pname or "", lib), clocks=tuple(clocks), die=die, pnr=pnr, target=target, tests=tuple(tests),
                      limits=tuple(limits), requirements=tuple(reqs), product=product,
                      max_ir_drop_pct=DEFAULT_MAX_IR_DROP_PCT if ir_limit is None else ir_limit,
                      fpga=load_fpga(ctx, raw.get("fpga")), formal=load_formal(ctx, raw.get("formal")),
                      spice=load_spice(ctx, raw.get("spice")),
                      thermal=load_thermal(ctx, raw.get("thermal")) if "thermal" in raw else None)
    return project, ctx.issues
