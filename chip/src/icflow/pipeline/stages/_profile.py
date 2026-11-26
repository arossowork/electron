"""Run the checks a target profile attaches to a stage (`Profile.stage_checks`) and fold them into the stage result:
`profile_checks` (name -> passed, message) and `profile_violations` in the metrics, one message per failed check,
the stage fails when any check fails."""

from __future__ import annotations

from ...core.profiles import profile_of
from ..result import ERROR, FAIL, PASS, StageResult


def apply_profile_checks(ctx, stage: str, res: StageResult) -> StageResult:
    project = ctx.project
    found = profile_of(project)
    if res.status != PASS or found is None or stage not in found[0].stage_checks:
        return res
    profile, target = found
    try:
        rows = profile.stage_checks[stage](project, target, project.build_dir)
    except Exception as e:      # a check that cannot read its input is an error, not a verdict
        res.status = ERROR
        res.messages.append(f"{stage}: profile {profile.name} checks could not run: {type(e).__name__}: {e}")
        return res
    res.metrics["profile_checks"] = {r.name: r.as_dict() for r in rows}
    res.metrics["profile_violations"] = sum(1 for r in rows if not r.passed)
    for r in rows:
        if not r.passed:
            res.messages.append(f"{stage}: profile {profile.name}: {r.name}: {r.message}")
    if res.metrics["profile_violations"]:
        res.status = FAIL
    return res
