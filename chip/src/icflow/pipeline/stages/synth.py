"""synth: Verilator lint, Yosys synthesis and its checkers (LibreLane steps up to Checker.NetlistAssignStatements).
Metrics: cell_count, area_um2 (and the checks of a target profile). Slice boundaries: settings.SLICES."""

from __future__ import annotations

from ._flow import run_slice
from ._profile import apply_profile_checks


def run(ctx):
    return apply_profile_checks(ctx, "synth", run_slice(ctx, "synth"))
