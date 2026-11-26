"""sta: static timing analysis of the routed design with extracted parasitics (OpenROAD.STAPostPNR and the IR drop
report). Metrics: setup and hold slack, tns, slew and cap violations, power. Built-in gate: no negative slack."""

from __future__ import annotations

from ._flow import run_slice


def run(ctx):
    return run_slice(ctx, "sta")
