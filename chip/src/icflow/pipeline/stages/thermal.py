"""thermal (optional stage, key `thermal`): the temperature of the die of the build, from the power that `sta` reports.

It runs after `sta` and reads what the flow leaves in `build/<pdk>/runs/icflow/`: the placed design (`final/def`), the power
reports of `sta` (`*-openroad-stapostpnr/<corner>/power.rpt`), `resolved.json` (the corners and the tech LEF). It solves heat
conduction in the die and its package (finite volumes, `icflow/thermal/solver.py`) and checks the result with a second
method, the same network as an RC circuit in ngspice (`icflow/thermal/rcnet.py`). Output in `build/<pdk>/thermal/`:
`thermal.json` (the temperature maps, the numbers per block, the verdict: docs/chip-flow.md), `crosscheck/` (the ngspice decks).

Status: pass when the verdict is PASS; fail when the junction is above `max_junction_c`, above the temperature the timing corners
assume (`corner_check: block`), or the two methods disagree; fail with `unverified` (the engine says `inconclusive`) when the
second method did not run; error when an input is missing or a tool broke."""

from __future__ import annotations

from ...thermal import chipmodel
from ...thermal import run as trun
from ...thermal.grid import ModelError
from ...tools.runner import ToolUnavailable
from ..result import ERROR, FAIL, PASS, StageResult

OUT = "thermal"


def _err(msg: str, metrics: dict | None = None) -> StageResult:
    return StageResult("thermal", ERROR, metrics or {}, [], [f"thermal: {msg}"])


def run(ctx) -> StageResult:
    project, spec = ctx.project, ctx.project.thermal
    try:
        inputs = chipmodel.load_inputs(project, spec, ctx.runner)
        study, info = chipmodel.build_study(project, spec, inputs["def"], inputs["groups"], inputs["corner"], inputs["stack"])
    except chipmodel.ChipInputError as e:
        return _err(str(e))
    out = project.build_dir / OUT
    out.mkdir(parents=True, exist_ok=True)
    corner_t = max(inputs["temps"].values()) if inputs["temps"] else None
    notes = [f"the timing corners assume up to {corner_t:g} C ({max(inputs['temps'], key=inputs['temps'].get)})"] if corner_t is not None else \
        ["no temperature in the corner names: the timing corner check was not made"]
    opts = trun.Options(runner=ctx.runner, crosscheck=spec.crosscheck, work_dir=out / "crosscheck")
    try:
        res = trun.solve(study, opts, kind="chip", inputs={"source": f"build/{project.pdk.name}/runs/icflow", "notes": notes},
                        extra_fail=None)
    except ModelError as e:
        return _err(str(e))
    except ToolUnavailable as e:
        return _err(f"tool container unavailable: {e}")
    warn: list[str] = []
    res["timing_corner_c"] = corner_t
    res["power_corner"] = inputs["corner"]
    if corner_t is not None and res["t_max_c"] > corner_t and spec.corner_check != "off":
        msg = (f"the junction reaches {res['t_max_c']:.4g} C, above the {corner_t:g} C that the slowest timing corner assumes: "
               "the timing signoff of `sta` does not cover this operating point")
        if spec.corner_check == "block":
            res["reasons"].append(msg)
            if res["verdict"] in ("PASS", "UNVERIFIED"):
                res["verdict"] = "FAIL"
        else:
            warn.append("warning: " + msg)
    trun.write_json(out / "thermal.json", res)
    (out / "REPORT.md").write_text(trun.report_md(res))
    cc = res["solver"]["crosscheck"]
    margin = min([res["limit_c"] - res["t_max_c"]] + ([corner_t - res["t_max_c"]] if corner_t is not None and spec.corner_check != "off" else []))
    metrics = {"verdict": res["verdict"], "t_max_c": res["t_max_c"], "t_avg_c": res["t_avg_c"], "rise_max_c": res["rise_max_c"],
               "limit_c": res["limit_c"], "margin_c": round(margin, 4), "total_power_w": res["total_power_w"],
               "power_corner": inputs["corner"], "timing_corner_c": corner_t, "cells": res["solver"]["cells"],
               "crosscheck_status": cc["status"], "crosscheck_diff_c": cc["max_abs_diff_c"], "crosscheck_tolerance_c": cc["tolerance_c"],
               "config_hash": spec.digest, "unverified": 1 if res["verdict"] == "UNVERIFIED" else 0}
    if res["transient"]:
        metrics["transient_peak_c"] = max(res["transient"]["t_max_c"])
    arts = [f"{OUT}/thermal.json", f"{OUT}/REPORT.md"]
    msgs = [f"thermal: {r}" for r in res["reasons"]] + warn
    if res["verdict"] == "PASS":
        return StageResult("thermal", PASS, metrics, arts, msgs)
    if res["verdict"] == "ERROR":
        return StageResult("thermal", ERROR, metrics, arts, msgs)
    return StageResult("thermal", FAIL, metrics, arts, msgs)

