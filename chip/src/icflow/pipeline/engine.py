"""Run the stages in order, stop at the first failure, write status.json and REPORT.md, give the verdict."""

from __future__ import annotations

import time
import traceback
from collections.abc import Sequence
from pathlib import Path

from ..core.model import ALL_STAGE_NAMES, STAGE_NAMES, Project, active_stages
from ..tools.runner import ToolRunner
from . import report as report_mod
from . import status as status_mod
from .result import ERROR, FAIL, PASS, SKIPPED, StageResult, skipped
from .stages import Stage, StageContext, default_stages
from .trace import summary, trace

UNRESOLVED_PDK = "_unresolved"


def verdict(stages: dict[str, dict], t: dict | None, names: tuple[str, ...] = STAGE_NAMES) -> tuple[bool, list[str]]:
    """PASS only when every stage ran and passed and every must requirement is verified (hwflow's rule). `names` are
    the stages of this project: the core ones and the optional ones it asked for."""
    reasons = []
    not_run = [n for n in names if stages.get(n, {}).get("status", SKIPPED) == SKIPPED]
    for n in names:
        st = stages.get(n, {}).get("status", SKIPPED)
        if st not in (PASS, SKIPPED):
            m = stages.get(n, {}).get("metrics", {})
            word = "error" if st == ERROR else "failed"
            if st == FAIL and not (m.get("mismatches") or m.get("tasks_failed")) and (m.get("unverified") or m.get("tasks_unverified")):
                word = "inconclusive"            # a proof that did not finish is neither a pass nor a found fault
            reasons.append(f"{n} {word}")
    if not_run:
        reasons.append(f"stages not run: {', '.join(not_run)}")
    if t is None:
        reasons.append("requirements not checked")
    elif t["failing"] or t["unverified_must"]:
        reasons.append("requirements not all verified")
    return not reasons, reasons


def build_status(project: Project | None, pdk: str, until: str, results: Sequence[StageResult]) -> dict:
    by_name = {r.stage: r for r in results}
    names = active_stages(project) if project else STAGE_NAMES
    stages = {n: (by_name[n] if n in by_name else skipped(n, "not run")).as_dict() for n in names}
    t = trace(project, {n: s["metrics"] for n, s in stages.items() if s["status"] != SKIPPED}) if project else None
    ok, reasons = verdict(stages, t, names)
    return {"schema": status_mod.SCHEMA, "project": project.name if project else None, "pdk": pdk, "until": until,
            "project_hash": status_mod.project_hash(project) if project else None,
            "stages": [stages[n] for n in names], "requirements": summary(t) if t else None,
            "verdict": {"ok": ok, "reasons": reasons}}


def run_pipeline(project_dir: str | Path, runner: ToolRunner, until: str = STAGE_NAMES[-1], pdk: str | None = None,
                 stages: Sequence[Stage] | None = None, write: bool = True) -> dict:
    """Run check, then each stage up to and including `until`. Returns the status dict (also written to
    build/<pdk>/status.json with REPORT.md)."""
    if until not in ALL_STAGE_NAMES:
        raise ValueError(f"unknown stage '{until}' (stages: {', '.join(ALL_STAGE_NAMES)})")
    ctx = StageContext(Path(project_dir).resolve(), runner, pdk)
    results: list[StageResult] = []
    for stage in (stages if stages is not None else default_stages()):
        if ctx.project is not None and stage.name not in active_stages(ctx.project):
            continue
        res = _run_one(stage, ctx)
        if stage.name == "check" and ctx.project is not None and until not in active_stages(ctx.project):
            # `--until fpga` on a project without `fpga`: say so instead of running to the end
            raise ValueError(f"stage '{until}' is not enabled for this project (add the key that asks for it to chip.yaml)")
        results.append(res)
        ctx.results[stage.name] = res
        if res.status not in (PASS, SKIPPED) or stage.name == until:
            break
    project = ctx.project
    pdk_name = (project.pdk.name if project else pdk) or UNRESOLVED_PDK
    status = build_status(project, pdk_name, until, results)
    if write:
        build_dir = project.build_dir if project else ctx.project_dir / "build" / pdk_name
        status_mod.write_atomic(status_mod.status_path(build_dir), status_mod.dumps(status))
        status_mod.write_atomic(status_mod.report_path(build_dir), report_mod.render(project, status))
    return status


def _run_one(stage: Stage, ctx: StageContext) -> StageResult:
    if stage.name != "check" and ctx.project is None:
        return skipped(stage.name, "no project")
    t0 = time.monotonic()
    try:
        res = stage.run(ctx)
    except Exception as e:   # a crashing stage is an error result, not a crashed run
        tb = traceback.format_exc().strip().splitlines()[-1]
        res = StageResult(stage.name, ERROR, messages=[f"stage crashed: {type(e).__name__}: {e} ({tb})"])
    if res.stage != stage.name:
        res.stage = stage.name
    res.wall_s = int(round(time.monotonic() - t0))
    return res


def current_status(project: Project) -> dict:
    """The stored status when it belongs to this project as it is now; else a status with every stage not run and
    a note saying why (no build yet, or the project changed since the build)."""
    stored = status_mod.read_status(project.build_dir)
    if stored is not None and stored.get("project_hash") == status_mod.project_hash(project):
        return stored
    s = build_status(project, project.pdk.name, STAGE_NAMES[-1], [])
    s["note"] = ("no build results yet; run `icflow build`" if stored is None else
                 "the stored results are from an older project (stale) and are ignored; run `icflow build`")
    return s
