"""pnr: SDC check, floorplan, placement, clock tree, routing, parasitics extraction (OpenROAD; LibreLane steps
OpenROAD.CheckSDCFiles to OpenROAD.RCX). Metrics: die_area_um2, utilization, instance_count, route_drc_errors."""

from __future__ import annotations

from ._flow import run_slice


def run(ctx):
    return run_slice(ctx, "pnr")
