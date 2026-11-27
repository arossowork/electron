"""Data model of a chip project. Plain dataclasses; `core.load` builds them, `core.validate` checks them."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# The pipeline order. Limits address metrics by `<stage>.<key>`, so the names live here, below the pipeline.
STAGE_NAMES = ("check", "sim", "synth", "pnr", "sta", "signoff", "gds")
# Optional stages run only when chip.yaml asks for them (keys `formal`, `fpga`, `spice`, `thermal`). ALL_STAGE_NAMES is the
# run order. The cheap stages that need only the RTL come early, the ones that read a layout result come after it. `thermal`
# reads the placed design and the power report that `sta` writes, takes seconds, and comes right after `sta`.
OPTIONAL_STAGES = ("formal", "fpga", "thermal", "spice", "equiv")
ALL_STAGE_NAMES = ("check", "sim", "formal", "fpga", "synth", "pnr", "sta", "thermal", "spice", "signoff", "equiv", "gds")

PRIORITIES = ("must", "should", "could")
# `simulation` and `limit` are proved by the flow (linked tests, linked limits). The others are manual and need an
# `evidence` record, as in hwflow.
AUTO_METHODS = ("simulation", "limit", "formal")
MANUAL_METHODS = ("inspection", "datasheet", "analysis", "test")
METHODS = AUTO_METHODS + MANUAL_METHODS
TEST_KINDS = ("sim",)
TEST_LEVELS = ("rtl", "gate")
# `functional`: the gate test runs the netlist with the zero-delay functional cell models. `sdf`: the routed netlist runs
# with the PDK timing models annotated with the SDF of the flow's post-route extraction (docs/chip-flow.md).
TEST_TIMING = ("functional", "sdf")
# Limit of the worst static IR drop of every power and ground net, in percent of the supply (`max_ir_drop_pct`).
DEFAULT_MAX_IR_DROP_PCT = 5.0
SIMULATORS = ("iverilog", "verilator")      # the first is the default


@dataclass(frozen=True)
class Issue:
    """One finding of the load or check stage. `where` is a dotted location in the YAML ("tests[1].bench")."""
    severity: str          # "error" | "warning"
    code: str              # short slug: "unknown-key", "missing-file", ...
    message: str
    where: str = ""

    def as_dict(self) -> dict:
        return {"severity": self.severity, "code": self.code, "where": self.where, "message": self.message}

    def __str__(self) -> str:
        return f"{self.severity}: {self.where + ': ' if self.where else ''}{self.message} [{self.code}]"


@dataclass(frozen=True)
class Pdk:
    name: str
    cell_library: str | None = None


@dataclass(frozen=True)
class Clock:
    port: str
    period_ns: float


@dataclass(frozen=True)
class Die:
    utilization: float | None = None
    width_um: float | None = None
    height_um: float | None = None


@dataclass(frozen=True)
class Pnr:
    """Optional place and route tuning. An absent key leaves the LibreLane default."""
    antenna_repair_iterations: int | None = None     # GRT_ANTENNA_REPAIR_ITERS
    antenna_repair_margin_pct: float | None = None   # GRT_ANTENNA_REPAIR_MARGIN


@dataclass(frozen=True)
class Target:
    profile: str
    options: dict = field(default_factory=dict)   # profile specific keys, validated by the profile ("tiles")


@dataclass(frozen=True)
class SimTest:
    name: str
    bench: str
    level: str = "rtl"
    kind: str = "sim"
    verifies: tuple[str, ...] = ()
    plusargs: tuple[str, ...] = ()          # simulator arguments, each passed as +<entry>; {project} is the project folder
    timeout_s: float | None = None          # run timeout of this test; None: the flow default
    data: tuple[str, ...] = ()              # paths or globs of files the bench reads: they must exist and count for the hash
    timing: str = "functional"              # "functional" or "sdf" (gate level only)
    corners: tuple[str, ...] = ()           # sdf only: corner names to run; empty = the slowest and the fastest of the PDK
    dut: str | None = None                  # sdf only: hierarchical path of the design instance in the bench ("tb.dut")
    simulator: str = "iverilog"             # one of SIMULATORS
    simulator_args: tuple[str, ...] = ()    # extra arguments of the verilator command (waivers such as -Wno-WIDTH)
    extra_sources: tuple[str, ...] = ()     # paths or globs of Verilog files compiled with the sources and the bench (rtl only)


@dataclass(frozen=True)
class Limit:
    name: str
    metric: str
    min: float | None = None
    max: float | None = None
    verifies: tuple[str, ...] = ()

    def check(self, value: float) -> bool:
        return (self.min is None or value >= self.min) and (self.max is None or value <= self.max)

    def bound_text(self) -> str:
        parts = ([f">= {self.min:g}"] if self.min is not None else []) + ([f"<= {self.max:g}"] if self.max is not None else [])
        return " and ".join(parts)


@dataclass(frozen=True)
class Requirement:
    id: str
    text: str = ""
    priority: str = "must"
    verification: str | None = None   # None: whatever tests and limits name the requirement
    acceptance: str = ""
    source: str = ""
    evidence: dict | None = None


@dataclass
class Project:
    dir: Path
    name: str
    description: str
    top: str
    sources: tuple[str, ...]
    pdk: Pdk
    clocks: tuple[Clock, ...]
    die: Die
    target: Target | None
    tests: tuple[SimTest, ...]
    limits: tuple[Limit, ...]
    requirements: tuple[Requirement, ...]
    product: str = ""
    source_files: tuple[str, ...] = ()      # `sources` resolved, project relative, sorted
    data_files: tuple[str, ...] = ()        # the `data` of all tests resolved, project relative, sorted
    max_ir_drop_pct: float = DEFAULT_MAX_IR_DROP_PCT   # blocking limit of the sta stage, percent of the supply
    aux_files: tuple[str, ...] = ()         # formal property files and FPGA constraints: they count for the hash
    fpga: object = None                     # core.specs.FpgaSpec, when the project asks for the fpga stage
    formal: object = None                   # core.specs.FormalSpec: the formal and equiv stages
    spice: object = None                    # core.specs.SpiceSpec: the spice stage
    thermal: object = None                  # thermal.spec.ThermalSpec: the thermal stage
    extra_files: dict[str, tuple[str, ...]] = field(default_factory=dict)   # test name -> its `extra_sources` resolved
    bench_files: dict[str, str] = field(default_factory=dict)               # test name -> its bench, normalized
    include_files: tuple[str, ...] = ()     # files reached by `include from the sources, benches and extra sources
    pnr: Pnr = field(default_factory=Pnr)

    @property
    def build_dir(self) -> Path:
        return self.dir / "build" / self.pdk.name


def active_stages(project: Project | None) -> tuple[str, ...]:
    """The stages that run for this project, in order: the core ones and the optional ones it asked for."""
    on = {"formal": bool(project and project.formal and project.formal.tasks),
          "equiv": bool(project and project.formal and project.formal.equiv),
          "fpga": bool(project and project.fpga), "spice": bool(project and project.spice),
          "thermal": bool(project and project.thermal)}
    return tuple(n for n in ALL_STAGE_NAMES if n not in OPTIONAL_STAGES or on[n])
