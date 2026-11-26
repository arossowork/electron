"""signoff: GDS stream-out, XOR check, Magic and KLayout DRC, LVS, antenna and timing checkers (LibreLane steps from
Magic.StreamOut to the end), then the gate-level tests against the final netlist with the PDK cell models.
Metrics: drc_violations (and per tool), lvs_mismatches, antenna_violations, xor_differences, tests.<name>.passed.
Built-in gate: any DRC, LVS, XOR or antenna violation fails the stage."""

from __future__ import annotations

from ... import settings
from ...tools import librelane, simulate
from ...tools.runner import ToolUnavailable
from ..result import ERROR, FAIL, PASS, StageResult
from ._flow import run_slice
from ._profile import apply_profile_checks


def run(ctx) -> StageResult:
    res = apply_profile_checks(ctx, "signoff", run_slice(ctx, "signoff"))
    if res.status != PASS:
        return res
    project = ctx.project
    gate_tests = [t for t in project.tests if t.level == "gate"]
    if not gate_tests:
        return res
    info = librelane.pdk_info(project)
    netlist_rel = f"{settings.RUNS_DIR}/{settings.RUN_TAG}/final/nl/{project.top}.nl.v"
    if not (project.build_dir / netlist_rel).is_file():
        res.status = ERROR
        res.messages.append(f"signoff: the final netlist build/{project.pdk.name}/{netlist_rel} is missing; gate-level tests not run")
        return res
    files = [f"{settings.BUILD_MOUNT}/{netlist_rel}", *[f"{info.models_dir}/{m}" for m in info.model_files]]
    results: dict[str, dict] = {}
    try:
        for t in gate_tests:
            results[t.name] = simulate.run_test(ctx.runner, project, t, files, info.sim_defines)
            if not results[t.name]["passed"]:
                res.messages.append(f"gate test {t.name} failed: {results[t.name]['message']}")
    except ToolUnavailable as e:
        res.status = ERROR
        res.messages.append(f"tool container unavailable: {e}")
        return res
    res.metrics["tests"] = results
    res.artifacts += [r["log"] for r in results.values()]
    if any(not r["passed"] for r in results.values()):
        res.status = FAIL
    return res
