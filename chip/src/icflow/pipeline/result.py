"""What a stage returns."""

from __future__ import annotations

from dataclasses import dataclass, field

PASS, FAIL, SKIPPED, ERROR = "pass", "fail", "skipped", "error"
STATUSES = (PASS, FAIL, SKIPPED, ERROR)


@dataclass
class StageResult:
    stage: str
    status: str
    metrics: dict = field(default_factory=dict)      # JSON values; nested dicts are addressed by dotted keys
    artifacts: list[str] = field(default_factory=list)   # paths relative to the build directory, sorted on output
    messages: list[str] = field(default_factory=list)
    wall_s: int | None = None                        # whole seconds the stage took; None when it did not run
    carried: bool = False                            # not run in this build: kept from an earlier one (see engine.carry_over)

    def as_dict(self) -> dict:
        d = {"stage": self.stage, "status": self.status, "metrics": self.metrics,
             "artifacts": sorted(self.artifacts), "messages": list(self.messages)}
        if self.wall_s is not None:
            d["wall_s"] = self.wall_s
        if self.carried:
            d["carried"] = True
        return d

    @classmethod
    def from_dict(cls, d: dict) -> StageResult:
        return cls(d["stage"], d["status"], d.get("metrics") or {}, list(d.get("artifacts") or []),
                   list(d.get("messages") or []), d.get("wall_s"), bool(d.get("carried")))


def skipped(stage: str, why: str) -> StageResult:
    return StageResult(stage, SKIPPED, messages=[why])
