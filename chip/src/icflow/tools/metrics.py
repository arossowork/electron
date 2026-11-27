"""Normalized metrics: one table from the tool's metric keys (LibreLane `metrics.json`) to the names limits use
(`<stage>.<name>`), and the built-in gates. Pure functions, no I/O.

The tool keys belong to the LibreLane version of the pinned image (settings.py).
"""

from __future__ import annotations

import re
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
        Metric("power_grid_violations", ("design__power_grid_violation__count",), "", _int),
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
        Metric("max_fanout_violations", ("design__max_fanout_violation__count",), "", _int),   # warning, not a gate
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
    "pnr": (Gate("power_grid_violations", "zero", "power grid violations"),),
    "sta": (Gate("setup_slack_ns", "min0", "negative setup slack"),
            Gate("hold_slack_ns", "min0", "negative hold slack"),
            Gate("max_slew_violations", "zero", "max-slew violations"),
            Gate("max_cap_violations", "zero", "max-capacitance violations")),
    "signoff": (Gate("magic_drc_violations", "zero", "Magic DRC violations"),
                Gate("klayout_drc_violations", "zero", "KLayout DRC violations"),
                Gate("lvs_mismatches", "zero", "LVS mismatches"),
                Gate("xor_differences", "zero", "layout XOR differences against the Magic/KLayout streams"),
                Gate("antenna_violations", "zero", "nets with antenna violations")),
}


# Per-corner keys of the sta stage: `<tool key>__corner:<corner>`. The aggregate keys above are the worst over the
# corners of STAPostPNR (slack: the minimum, violation counts: the maximum; both checked against a real run, where
# the aggregate equals the worst row of the step's summary.rpt).
CORNER_KEYS: dict[str, tuple[str, str]] = {      # normalized name -> (tool key, worst = "min" | "max")
    "setup_slack_ns": ("timing__setup__ws", "min"),
    "hold_slack_ns": ("timing__hold__ws", "min"),
    "max_slew_violations": ("design__max_slew_violation__count", "max"),
    "max_cap_violations": ("design__max_cap_violation__count", "max"),
    "max_fanout_violations": ("design__max_fanout_violation__count", "max"),
}
_CORNER_SUFFIX = "__corner:"


def corner_table(raw: Mapping[str, object]) -> dict[str, dict]:
    """{corner: {normalized name: value}} from the per-corner keys of the tool metrics. Empty without such keys."""
    table: dict[str, dict] = {}
    for name, (key, _) in CORNER_KEYS.items():
        for k, v in raw.items():
            if k.startswith(key + _CORNER_SUFFIX) and isinstance(v, (int, float)) and not isinstance(v, bool):
                table.setdefault(k[len(key) + len(_CORNER_SUFFIX):], {})[name] = _int(v) if name.endswith("violations") else float(v)
    return dict(sorted(table.items()))


def _worst(table: Mapping[str, dict], name: str) -> tuple[str, float | int] | None:
    pick = min if CORNER_KEYS[name][1] == "min" else max
    rows = [(c, v[name]) for c, v in table.items() if name in v]
    return pick(rows, key=lambda r: r[1]) if rows else None


def _with_corners(raw: Mapping[str, object], out: dict) -> None:
    """Add the per-corner table and the corner of each worst value. A value the aggregate key hides is still found:
    the worst of the aggregate and of every corner is what the gates and the limits see."""
    table = corner_table(raw)
    if not table:
        return
    out["corners"] = table
    for name in CORNER_KEYS:
        worst = _worst(table, name)
        if worst is None:
            continue
        corner, value = worst
        if name in out:
            pick = min if CORNER_KEYS[name][1] == "min" else max
            if pick(out[name], value) != value:       # the aggregate is worse than every corner: no corner to name
                continue
            out[name] = value
        stem = name.removesuffix("_ns").removesuffix("_violations")
        out[f"{stem}_corner"] = corner


def normalize(stage: str, raw: Mapping[str, object]) -> tuple[dict, list[str]]:
    """(metrics, missing): the normalized metrics of a stage and the names whose tool keys are absent from `raw`.
    The sta stage also gets `corners` (every analysed corner with its values) and `<name>_corner`, the corner of
    each worst value (`setup_slack_corner`, `hold_slack_corner`, `max_slew_corner`, ...)."""
    out: dict = {}
    missing: list[str] = []
    for m in METRICS.get(stage, ()):
        v = m.read(raw)
        if v is None:
            missing.append(f"{stage}.{m.name} ({' + '.join(m.keys)})")
        else:
            out[m.name] = v
    if stage == "sta":
        _with_corners(raw, out)
    return out, missing


def _corner_note(metrics: Mapping[str, object], name: str) -> str:
    """` in <corner>` when the worst corner of a metric is known, with the per-corner counts of the violating ones."""
    corners = metrics.get("corners")
    stem = name.removesuffix("_ns").removesuffix("_violations")
    where = metrics.get(f"{stem}_corner")
    if not isinstance(corners, dict) or not where:
        return ""
    bad = {c: v[name] for c, v in corners.items() if v.get(name, 0) != 0 and name.endswith("violations")}
    if len(bad) > 1:
        return f" in {where}, the worst corner (" + ", ".join(f"{c} {n}" for c, n in bad.items()) + ")"
    return f" in {where}"


def gate_violations(stage: str, metrics: Mapping[str, object]) -> list[str]:
    """One message per violated built-in gate, with the count or value (and the corner, for corner metrics)."""
    out = []
    for g in GATES.get(stage, ()):
        v = metrics.get(g.metric)
        if not isinstance(v, (int, float)):
            continue
        if g.bound == "min0" and v < 0:
            out.append(f"{g.what}: {stage}.{g.metric} = {v:.4g}{_corner_note(metrics, g.metric)}")
        elif g.bound == "zero" and v != 0:
            out.append(f"{v:g} {g.what}{_corner_note(metrics, g.metric)}")
    return out
