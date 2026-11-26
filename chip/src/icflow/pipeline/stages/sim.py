"""sim: RTL simulation of every test with level rtl (Icarus Verilog, in the tool container).
Metrics: tests.<name>.passed, tests_run, tests_failed."""

from __future__ import annotations

from ... import settings
from ...tools import simulate
from ...tools.runner import ToolUnavailable
from ..result import ERROR, FAIL, PASS, StageResult


def run(ctx) -> StageResult:
    project = ctx.project
    tests = [t for t in project.tests if t.level == "rtl"]
    files = [f"{settings.PROJECT_MOUNT}/{f}" for f in project.source_files]
    results: dict[str, dict] = {}
    msgs: list[str] = []
    try:
        for t in tests:
            results[t.name] = simulate.run_test(ctx.runner, project, t, files, ())
            if not results[t.name]["passed"]:
                msgs.append(f"test {t.name} failed: {results[t.name]['message']}")
    except ToolUnavailable as e:
        return StageResult("sim", ERROR, messages=[f"tool container unavailable: {e}"])
    failed = sum(not r["passed"] for r in results.values())
    arts = sorted(f"{r['log']}" for r in results.values())
    return StageResult("sim", FAIL if failed else PASS,
                       {"tests": results, "tests_run": len(results), "tests_failed": failed}, arts, msgs)
