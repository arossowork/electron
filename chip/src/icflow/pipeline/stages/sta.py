"""sta: static timing analysis of the routed design with extracted parasitics (OpenROAD.STAPostPNR at every corner of
the PDK, then the IR drop report). Metrics: setup and hold slack and tns, max-slew, max-cap and max-fanout counts, power,
the table of every corner (`corners`) and the IR drop per supply net (`ir_drop`).

Built-in gates (docs/chip-flow.md, "What blocks the verdict"): negative setup or hold slack in any corner, and any
max-slew or max-capacitance violation in any corner. Max-fanout violations are a warning (a guideline of the cell
library's flow, not a limit of a cell). The IR drop is reported and not judged: its limit is a product decision."""

from __future__ import annotations

from ...tools import irdrop, librelane
from ..result import StageResult
from ._flow import run_slice


def run(ctx) -> StageResult:
    res = run_slice(ctx, "sta")
    if not res.metrics:
        return res
    nets = irdrop.read_run(librelane.run_dir(ctx.project.build_dir))
    if nets:
        name, row = irdrop.worst(nets)
        res.metrics["ir_drop"] = nets
        res.metrics["ir_drop_worst_v"] = row["worst_drop_v"]
        res.metrics["ir_drop_worst_fraction"] = row["worst_drop_fraction"]
        res.metrics["ir_drop_worst_net"] = name
    fanout = res.metrics.get("max_fanout_violations")
    if fanout:
        where = res.metrics.get("max_fanout_corner")
        res.messages.append(f"warning: {fanout} max-fanout violations{f' in {where}' if where else ''} "
                            "(a soft guideline, does not block the verdict)")
    return res
