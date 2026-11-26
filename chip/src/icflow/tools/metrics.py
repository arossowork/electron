"""Normalized metrics: one table from the tool's metric keys (LibreLane `metrics.json`) to the names limits use
(`<stage>.<name>`), and the built-in gates. Pure functions, no I/O.

The tool keys belong to the LibreLane version of the pinned image (settings.py).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Metric:
    name: str                            # normalized name, `<stage>.<name>` in chip.yaml limits
    keys: tuple[str, ...]                # tool keys; several keys are summed
    unit: str = ""
    cast: Callable[[float], float | int] = float

    def read(self, raw: Mapping[str, object]) -> float | int | None:
        vals = [raw.get(k) for k in self.keys]
        if any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in vals):
            return None
        return self.cast(sum(vals))      # type: ignore[arg-type]


def _int(x: float) -> int:
    return int(round(x))


# The mapping table. Tool key names appear here and nowhere else.
METRICS: dict[str, tuple[Metric, ...]] = {
    "synth": (
        Metric("cell_count", ("design__instance__count",), "cells", _int),
        Metric("area_um2", ("design__instance__area",), "um2"),
    ),
    "pnr": (
        Metric("die_area_um2", ("design__die__area",), "um2"),
        Metric("utilization", ("design__instance__utilization",), "fraction"),
        Metric("instance_count", ("design__instance__count",), "cells", _int),
        Metric("route_drc_errors", ("route__drc_errors",), "", _int),
    ),
    "sta": (
        # Worst value over all corners of the flow (nominal, min and max, three PVT each).
        Metric("setup_slack_ns", ("timing__setup__ws",), "ns"),
        Metric("hold_slack_ns", ("timing__hold__ws",), "ns"),
        Metric("setup_tns_ns", ("timing__setup__tns",), "ns"),
        Metric("max_slew_violations", ("design__max_slew_violation__count",), "", _int),
        Metric("max_cap_violations", ("design__max_cap_violation__count",), "", _int),
        Metric("power_total_w", ("power__total",), "W"),
    ),
    "signoff": (
        Metric("magic_drc_violations", ("magic__drc_error__count",), "", _int),
        Metric("klayout_drc_violations", ("klayout__drc_error__count",), "", _int),
        Metric("drc_violations", ("magic__drc_error__count", "klayout__drc_error__count"), "", _int),
        Metric("lvs_mismatches", ("design__lvs_error__count",), "", _int),
        Metric("antenna_violations", ("antenna__violating__nets",), "", _int),
        Metric("xor_differences", ("design__xor_difference__count",), "", _int),
    ),
}


@dataclass(frozen=True)
class Gate:
    metric: str            # normalized name in the same stage
    bound: str             # "min0": must be >= 0, "zero": must be 0
    what: str              # what a violation is called in the message


# Built-in gates, independent of the user's `limits`.
GATES: dict[str, tuple[Gate, ...]] = {
    "sta": (Gate("setup_slack_ns", "min0", "negative setup slack"),
            Gate("hold_slack_ns", "min0", "negative hold slack")),
    "signoff": (Gate("magic_drc_violations", "zero", "Magic DRC violations"),
                Gate("klayout_drc_violations", "zero", "KLayout DRC violations"),
                Gate("lvs_mismatches", "zero", "LVS mismatches"),
                Gate("xor_differences", "zero", "layout XOR differences against the Magic/KLayout streams"),
                Gate("antenna_violations", "zero", "nets with antenna violations")),
}


def normalize(stage: str, raw: Mapping[str, object]) -> tuple[dict, list[str]]:
    """(metrics, missing): the normalized metrics of a stage and the names whose tool keys are absent from `raw`."""
    out: dict = {}
    missing: list[str] = []
    for m in METRICS.get(stage, ()):
        v = m.read(raw)
        if v is None:
            missing.append(f"{stage}.{m.name} ({' + '.join(m.keys)})")
        else:
            out[m.name] = v
    return out, missing


def gate_violations(stage: str, metrics: Mapping[str, object]) -> list[str]:
    """One message per violated built-in gate, with the count or value."""
    out = []
    for g in GATES.get(stage, ()):
        v = metrics.get(g.metric)
        if not isinstance(v, (int, float)):
            continue
        if g.bound == "min0" and v < 0:
            out.append(f"{g.what}: {stage}.{g.metric} = {v:.4g}")
        elif g.bound == "zero" and v != 0:
            out.append(f"{v:g} {g.what}")
    return out
