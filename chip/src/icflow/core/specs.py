"""The optional parts of chip.yaml that switch on optional stages: `fpga`, `formal`, `spice`. Dataclasses and the loaders
(`load.py` calls them with its own error collector `ctx`). A project without these keys has none of those stages and its
verdict does not change."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]*$")
PORT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*(\[\d+\])?$")        # a port bit as nextpnr and the LPF spell it
PARAM_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")

# ---- FPGA (stage `fpga`) -------------------------------------------------------------------------------------------
FPGA_FAMILIES = ("ecp5",)
ECP5_DEVICES = ("12k", "25k", "45k", "85k", "um-25k", "um-45k", "um-85k", "um5g-25k", "um5g-45k", "um5g-85k")
ECP5_SPEEDS = (6, 7, 8)

# ---- formal (stages `formal` and `equiv`) --------------------------------------------------------------------------
FORMAL_MODES = ("prove", "bmc", "cover")
EQUIV_NETLISTS = ("synth", "final")        # the netlist after synthesis, and the one after place and route
DEFAULT_DEPTH = 20


@dataclass(frozen=True)
class FpgaPin:
    loc: str
    io_type: str
    drive: int | None = None
    pullmode: str | None = None


@dataclass(frozen=True)
class FpgaSpec:
    family: str
    device: str
    package: str
    speed: int = 6
    freq_mhz: float | None = None           # None: the clock of the ASIC flow
    pins: dict = field(default_factory=dict)     # port bit -> FpgaPin; empty when `constraints` is used
    constraints: str | None = None          # project relative LPF file
    verifies: tuple[str, ...] = ()


@dataclass(frozen=True)
class SpiceSpec:
    setup_paths: int = 5                    # the N worst setup paths, one per endpoint
    hold_paths: int = 1                     # the worst hold paths
    max_error_pct: float | None = None      # |SPICE - STA| / STA in percent; None: report only, no verdict
    timeout_s: float | None = None
    verifies: tuple[str, ...] = ()


@dataclass(frozen=True)
class FormalTask:
    name: str
    mode: str = "prove"
    depth: int = DEFAULT_DEPTH
    files: tuple[str, ...] = ()             # extra files besides `sources` (properties, a wrapper)
    top: str | None = None                  # None: the chip top
    parameters: dict = field(default_factory=dict)   # chparam on the top module
    timeout_s: float | None = None
    verifies: tuple[str, ...] = ()


@dataclass(frozen=True)
class EquivSpec:
    netlists: tuple[str, ...] = EQUIV_NETLISTS
    verifies: tuple[str, ...] = ()


@dataclass(frozen=True)
class FormalSpec:
    tasks: tuple[FormalTask, ...] = ()
    equiv: EquivSpec | None = None


def _strings(ctx, obj: dict, key: str, where: str) -> tuple[str, ...]:
    raw = obj.get(key)
    if raw is None:
        return ()
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not all(isinstance(x, str) and x.strip() for x in raw):
        ctx.error("bad-type", "must be a list of non-empty strings", f"{where}.{key}")
        return ()
    return tuple(raw)


def load_fpga(ctx, raw) -> FpgaSpec | None:
    fd = ctx.mapping(raw, "fpga")
    if fd is None:
        return None
    ctx.keys(fd, ("family", "device", "package", "speed", "freq_mhz", "io_type", "pins", "constraints", "verifies"), "fpga")
    family = fd.get("family", FPGA_FAMILIES[0])
    if family not in FPGA_FAMILIES:
        ctx.error("bad-value", f"family must be one of {', '.join(FPGA_FAMILIES)}, got {family!r}", "fpga.family")
    device = ctx.string(fd, "device", "fpga")
    if device is not None and device not in ECP5_DEVICES:
        ctx.error("bad-value", f"device must be one of {', '.join(ECP5_DEVICES)}, got {device!r}", "fpga.device")
    package = ctx.string(fd, "package", "fpga")
    speed = fd.get("speed", ECP5_SPEEDS[0])
    if speed not in ECP5_SPEEDS:
        ctx.error("bad-value", f"speed must be one of {', '.join(map(str, ECP5_SPEEDS))}, got {speed!r}", "fpga.speed")
        speed = ECP5_SPEEDS[0]
    freq = ctx.number(fd, "freq_mhz", "fpga", positive=True)
    default_io = ctx.string(fd, "io_type", "fpga", required=False)
    constraints = ctx.string(fd, "constraints", "fpga", required=False)
    pins: dict[str, FpgaPin] = {}
    pd = ctx.mapping(fd.get("pins"), "fpga.pins")
    for name, p in (pd or {}).items():
        w = f"fpga.pins.{name}"
        if not isinstance(name, str) or not PORT_RE.match(name):
            ctx.error("bad-value", f"'{name}' is not a port bit (write a vector bit as count[0])", w)
            continue
        if isinstance(p, str):
            p = {"loc": p}
        if not isinstance(p, dict):
            ctx.error("bad-type", "must be a site name or a mapping {loc, io_type, drive, pullmode}", w)
            continue
        ctx.keys(p, ("loc", "io_type", "drive", "pullmode"), w)
        loc = ctx.string(p, "loc", w)
        io = ctx.string(p, "io_type", w, required=False) or default_io
        if loc and io is None:
            ctx.error("missing-key", "give io_type here or once in fpga.io_type (the flow does not guess it)", f"{w}.io_type")
        drive = p.get("drive")
        if drive is not None and (isinstance(drive, bool) or not isinstance(drive, int) or drive <= 0):
            ctx.error("bad-value", "drive must be a positive integer (mA)", f"{w}.drive")
            drive = None
        pull = ctx.string(p, "pullmode", w, required=False)
        if loc and io:
            pins[name] = FpgaPin(loc, io, drive, pull)
    if pins and constraints:
        ctx.error("conflict", "give either pins or constraints (an LPF file), not both", "fpga")
    elif not pins and not constraints and "pins" not in fd:
        ctx.error("missing-key", "give the pin constraints: `pins` (port to site) or `constraints` (an LPF file); "
                  "the flow never guesses pins", "fpga")
    elif "pins" in fd and not pins and not constraints and pd is not None and not pd:
        ctx.error("missing-key", "pins is empty", "fpga.pins")
    if device is None or package is None:
        return None
    return FpgaSpec(family if family in FPGA_FAMILIES else FPGA_FAMILIES[0], device, package, speed, freq, pins,
                    constraints, ctx.idlist(fd, "verifies", "fpga"))


def load_spice(ctx, raw) -> SpiceSpec | None:
    sd = ctx.mapping(raw, "spice")
    if sd is None:
        return None
    ctx.keys(sd, ("setup_paths", "hold_paths", "max_error_pct", "timeout_s", "verifies"), "spice")
    counts = []
    for key, default, low in (("setup_paths", 5, 1), ("hold_paths", 1, 0)):
        v = sd.get(key, default)
        if isinstance(v, bool) or not isinstance(v, int) or not low <= v <= 50:
            ctx.error("bad-value", f"{key} must be an integer from {low} to 50, got {v!r}", f"spice.{key}")
            v = default
        counts.append(v)
    return SpiceSpec(counts[0], counts[1], ctx.number(sd, "max_error_pct", "spice", positive=True),
                     ctx.number(sd, "timeout_s", "spice", positive=True), ctx.idlist(sd, "verifies", "spice"))


def load_formal(ctx, raw) -> FormalSpec | None:
    fd = ctx.mapping(raw, "formal")
    if fd is None:
        return None
    ctx.keys(fd, ("equiv", "tasks"), "formal")
    equiv = None
    ed = fd.get("equiv")
    if ed is True:
        ed = {}
    if ed is not None and ed is not False:
        ed = ctx.mapping(ed, "formal.equiv")
        if ed is not None:
            ctx.keys(ed, ("netlists", "verifies"), "formal.equiv")
            nets = _strings(ctx, ed, "netlists", "formal.equiv") or EQUIV_NETLISTS
            bad = [n for n in nets if n not in EQUIV_NETLISTS]
            if bad:
                ctx.error("bad-value", f"netlists must be among {', '.join(EQUIV_NETLISTS)}, got {', '.join(bad)}",
                          "formal.equiv.netlists")
                nets = tuple(n for n in nets if n in EQUIV_NETLISTS)
            equiv = EquivSpec(tuple(dict.fromkeys(nets)), ctx.idlist(ed, "verifies", "formal.equiv"))
    tasks: list[FormalTask] = []
    names: set[str] = set()
    for i, t in enumerate(ctx.seq(fd.get("tasks"), "formal.tasks")):
        w = f"formal.tasks[{i}]"
        if not isinstance(t, dict):
            ctx.error("bad-type", "must be a mapping", w)
            continue
        ctx.keys(t, ("name", "mode", "depth", "files", "top", "parameters", "timeout_s", "verifies"), w)
        n = ctx.string(t, "name", w, pattern=NAME_RE)
        mode = t.get("mode", FORMAL_MODES[0])
        if mode not in FORMAL_MODES:
            ctx.error("bad-value", f"mode must be one of {', '.join(FORMAL_MODES)}, got {mode!r}", f"{w}.mode")
            mode = FORMAL_MODES[0]
        depth = t.get("depth", DEFAULT_DEPTH)
        if isinstance(depth, bool) or not isinstance(depth, int) or depth <= 0:
            ctx.error("bad-value", f"depth must be a positive integer, got {depth!r}", f"{w}.depth")
            depth = DEFAULT_DEPTH
        top = ctx.string(t, "top", w, required=False)
        params: dict = {}
        pd = ctx.mapping(t.get("parameters"), f"{w}.parameters")
        for k, v in (pd or {}).items():
            if not isinstance(k, str) or not PARAM_RE.match(k) or isinstance(v, bool) or not isinstance(v, int):
                ctx.error("bad-value", "parameters maps a parameter name to an integer", f"{w}.parameters.{k}")
            else:
                params[k] = v
        if n in names:
            ctx.error("duplicate-id", f"formal task name '{n}' appears twice", w)
        if n:
            names.add(n)
            tasks.append(FormalTask(n, mode, depth, _strings(ctx, t, "files", w), top, params,
                                    ctx.number(t, "timeout_s", w, positive=True), ctx.idlist(t, "verifies", w)))
    if not tasks and equiv is None:
        ctx.error("missing-key", "give `tasks`, `equiv` or both (or remove `formal`)", "formal")
    return FormalSpec(tuple(tasks), equiv)
