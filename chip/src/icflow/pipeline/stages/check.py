"""check: schema, files, top and clock sanity, links between requirements and tests or limits, target profile.
Needs no external tool."""

from __future__ import annotations

from ...core.validate import check_project
from ..result import FAIL, PASS, StageResult


def run(ctx) -> StageResult:
    project, issues = check_project(ctx.project_dir, ctx.pdk)
    ctx.project = project
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    return StageResult("check", FAIL if errors else PASS,
                       metrics={"errors": len(errors), "warnings": len(warnings), "issues": [i.as_dict() for i in issues]},
                       messages=[str(i) for i in errors + warnings])
