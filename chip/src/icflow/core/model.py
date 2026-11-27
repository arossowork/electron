"""Data model of a chip project. Plain dataclasses; `core.load` builds them, `core.validate` checks them."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

# The pipeline order. Limits address metrics by `<stage>.<key>`, so the names live here, below the pipeline.
STAGE_NAMES = ("check", "sim", "synth", "pnr", "sta", "signoff", "gds")

PRIORITIES = ("must", "should", "could")
# `simulation` and `limit` are proved by the flow (linked tests, linked limits). The others are manual and need an
# `evidence` record, as in hwflow.
AUTO_METHODS = ("simulation", "limit")
MANUAL_METHODS = ("inspection", "datasheet", "analysis", "test")
METHODS = AUTO_METHODS + MANUAL_METHODS
TEST_KINDS = ("sim",)
TEST_LEVELS = ("rtl", "gate")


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
    extra_files: dict[str, tuple[str, ...]] = field(default_factory=dict)   # test name -> its `extra_sources` resolved
    bench_files: dict[str, str] = field(default_factory=dict)               # test name -> its bench, normalized
    include_files: tuple[str, ...] = ()     # files reached by `include from the sources, benches and extra sources
    pnr: Pnr = field(default_factory=Pnr)

    @property
    def build_dir(self) -> Path:
        return self.dir / "build" / self.pdk.name
