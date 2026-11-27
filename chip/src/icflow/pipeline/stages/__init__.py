"""The stages, in pipeline order. Each stage is a function `run(ctx) -> StageResult` in its own module.

`check` is complete. The tool stages are stubs behind the same signature: a later task fills in the body of each
`run`, calling `ctx.runner`, and nothing else in the package changes.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from ...core.model import ALL_STAGE_NAMES, Project
from ...tools.runner import ToolRunner
from ..result import ERROR, StageResult


@dataclass
class StageContext:
    project_dir: Path
    runner: ToolRunner
    pdk: str | None = None                                  # the --pdk override
    project: Project | None = None                          # set by the check stage
    results: dict[str, StageResult] = field(default_factory=dict)   # stages that ran, by name

    @property
    def build_dir(self) -> Path:
        """build/<pdk>/ of the project. Only valid once `check` has produced the project."""
        assert self.project is not None, "build_dir needs the project the check stage loads"
        return self.project.build_dir

    def metrics(self) -> dict[str, dict]:
        return {n: r.metrics for n, r in self.results.items()}


StageFn = Callable[[StageContext], StageResult]


def not_implemented(stage: str) -> StageResult:
    return StageResult(stage, ERROR, messages=["stage not implemented"])


@dataclass(frozen=True)
class Stage:
    name: str
    run: StageFn


def default_stages() -> tuple[Stage, ...]:
    from . import check, equiv, formal, fpga, gds, pnr, signoff, sim, spice, sta, synth, thermal
    mods = {"check": check, "sim": sim, "formal": formal, "fpga": fpga, "synth": synth, "pnr": pnr, "sta": sta,
            "spice": spice, "thermal": thermal, "signoff": signoff, "equiv": equiv, "gds": gds}
    return tuple(Stage(n, mods[n].run) for n in ALL_STAGE_NAMES)
