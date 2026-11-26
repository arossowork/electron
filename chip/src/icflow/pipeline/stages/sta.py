"""sta: static timing analysis of the routed design with extracted parasitics (OpenROAD.STAPostPNR at every corner of
the PDK, then the IR drop report). Metrics: setup and hold slack and tns, max-slew, max-cap and max-fanout counts, power,
the table of every corner (`corners`) and the IR drop per supply net (`ir_drop`).

Built-in gates (docs/chip-flow.md, "What blocks the verdict"): negative setup or hold slack in any corner, and any
max-slew or max-capacitance violation in any corner. Max-fanout violations are a warning (a guideline of the cell
library's flow, not a limit of a cell). The IR drop of every supply net must stay within `max_ir_drop_pct` of the
supply (default 5 %); an IR drop report that is missing is an error, not a pass."""

from __future__ import annotations

from ...tools import irdrop, librelane
from ..result import ERROR, FAIL, PASS, StageResult
from ._flow import run_slice


def run(ctx) -> StageResult:
    res = run_slice(ctx, "sta")
    if not res.metrics:
        return res
    nets = irdrop.read_run(librelane.run_dir(ctx.project.build_dir))
    limit = ctx.project.max_ir_drop_pct
    res.metrics["ir_drop_limit_pct"] = limit
    if nets and all(r.get("worst_drop_fraction") is not None for r in nets.values()):
        name, row = irdrop.worst(nets)
        res.metrics["ir_drop"] = nets
        res.metrics["ir_drop_worst_v"] = row["worst_drop_v"]
        res.metrics["ir_drop_worst_fraction"] = row["worst_drop_fraction"]
        res.metrics["ir_drop_worst_net"] = name
        bad = []
        for net, r in sorted(nets.items()):
            r["ok"] = r["worst_drop_fraction"] * 100 <= limit
            if not r["ok"]:
                bad.append(f"IR drop {net} in {r.get('corner', '?')}: {r['worst_drop_fraction'] * 100:.4g} % of the supply, "
                           f"limit {limit:g} % (max_ir_drop_pct)")
        res.metrics["ir_drop_violations"] = len(bad)
        if bad:
            res.status = FAIL if res.status == PASS else res.status
            res.messages += [f"sta: {b}" for b in bad]
    else:
        res.metrics["ir_drop_violations"] = None
        why = ("sta: the tool finished but the IR drop result is missing: no usable irdrop.rpt "
               f"(OpenROAD.IRDropReport) in build/{ctx.project.pdk.name}/runs")
        if res.status == PASS:
            res.status = ERROR
        res.messages.append(why)
    fanout = res.metrics.get("max_fanout_violations")
    if fanout:
        where = res.metrics.get("max_fanout_corner")
        res.messages.append(f"warning: {fanout} max-fanout violations{f' in {where}' if where else ''} "
                            "(a soft guideline, does not block the verdict)")
    return res
