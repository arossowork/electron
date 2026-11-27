"""Run the stages in order, stop at the first failure, write status.json and REPORT.md, give the verdict."""

from __future__ import annotations

import json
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


def _comparable(stage: dict) -> str:
    """What decides whether two runs of a stage gave the same result: status and metrics (no wall time, no logs)."""
    return json.dumps([stage["status"], stage["metrics"]], sort_keys=True)


def carry_over(previous: dict | None, project: Project | None, results: Sequence[StageResult], until: str) -> list[StageResult]:
    """Results of the stages after `until` that a partial build may keep from the build before it.

    `build --until X` restarts the flow, so the stages after X are not run. Their old results stay valid only when
    nothing they depend on changed: the stored status belongs to this project (same hash of the yaml files, sources,
    benches and data, same PDK) and every stage that did run now (up to X) has the same status and metrics as in the
    stored build. The flow is deterministic, so equal results mean equal inputs for the later stages. Anything else
    drops them (they show as not run), because a result of other inputs must never read as current. A kept result is
    marked `carried` in status.json and says so in its first message."""
    if previous is None or project is None or previous.get("project_hash") != status_mod.project_hash(project):
        return []
    old = {s["stage"]: s for s in previous.get("stages", [])}
    ran = [r for r in results if r.stage != "check"]
    for r in ran:
        o = old.get(r.stage)
        if o is None or _comparable(o) != _comparable(r.as_dict()):
            return []
    out = []
    order = active_stages(project)
    for name in order[order.index(until) + 1:]:
        o = old.get(name)
        if o is None or o["status"] == SKIPPED:
            break
        if name == "thermal" and (o.get("metrics") or {}).get("config_hash") != project.thermal.digest:
            break                    # computed with another `thermal` key: not current
        r = StageResult.from_dict(o)
        r.carried = True
        r.messages = [f"carried over from the previous build: the project and the results of the stages up to {until} "
                      "are unchanged (this run did not execute this stage)", *r.messages]
        out.append(r)
    return out


def run_pipeline(project_dir: str | Path, runner: ToolRunner, until: str = STAGE_NAMES[-1], pdk: str | None = None,
                 stages: Sequence[Stage] | None = None, write: bool = True) -> dict:
    """Run check, then each stage up to and including `until`. Returns the status dict (also written to
    build/<pdk>/status.json with REPORT.md)."""
    if until not in ALL_STAGE_NAMES:
        raise ValueError(f"unknown stage '{until}' (stages: {', '.join(ALL_STAGE_NAMES)})")
    ctx = StageContext(Path(project_dir).resolve(), runner, pdk)
    results: list[StageResult] = []
    previous: dict | None = None
    for stage in (stages if stages is not None else default_stages()):
        if ctx.project is not None and stage.name not in active_stages(ctx.project):
            continue
        res = _run_one(stage, ctx)
        if stage.name == "check" and ctx.project is not None:
            if until not in active_stages(ctx.project):
                # `--until fpga` on a project without `fpga`: say so instead of running to the end
                raise ValueError(f"stage '{until}' is not enabled for this project (add the key that asks for it to chip.yaml)")
            previous = status_mod.read_status(ctx.project.build_dir)       # before this build overwrites it
        results.append(res)
        ctx.results[stage.name] = res
        if res.status not in (PASS, SKIPPED) or stage.name == until:
            break
    project = ctx.project
    if results[-1].stage == until and results[-1].status == PASS:
        results += carry_over(previous, project, results, until)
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


def _usable_results(project: Project, stored: dict) -> list[StageResult]:
    """The stored results that are still current for this project: every stage that ran, except a thermal result computed
    from another `thermal` key (the hash of the project leaves that key out, so the stage keeps the hash of its own)."""
    out = []
    for st in stored.get("stages", []):
        if st["status"] == SKIPPED:
            continue
        if st["stage"] == "thermal" and project.thermal is not None and \
                (st.get("metrics") or {}).get("config_hash") != project.thermal.digest:
            continue
        out.append(StageResult.from_dict(st))
    return out


def current_status(project: Project) -> dict:
    """The stored status when it belongs to this project as it is now; else a status with every stage not run and
    a note saying why (no build yet, or the project changed since the build). A stored status that predates the `thermal` key,
    or holds a thermal result of another key, is rebuilt with that stage not run."""
    stored = status_mod.read_status(project.build_dir)
    if stored is not None and stored.get("project_hash") == status_mod.project_hash(project):
        names = [s["stage"] for s in stored.get("stages", [])]
        usable = _usable_results(project, stored)
        if names == list(active_stages(project)) and len(usable) == sum(s["status"] != SKIPPED for s in stored["stages"]):
            return stored
        return build_status(project, project.pdk.name, stored.get("until", active_stages(project)[-1]), usable)
    s = build_status(project, project.pdk.name, active_stages(project)[-1], [])
    s["note"] = ("no build results yet; run `icflow build`" if stored is None else
                 "the stored results are from an older project (stale) and are ignored; run `icflow build`")
    return s


def run_stage_on_build(project: Project, runner: ToolRunner, name: str, write: bool = True) -> tuple[StageResult, dict | None]:
    """Run one stage against the files an earlier build left, without running the stages before it again (the stage must read
    only those files: `thermal` does). The stored status is updated with the new result when it belongs to this project;
    otherwise the status is left alone and None is returned in its place."""
    from .stages import default_stages
    ctx = StageContext(project.dir, runner, project.pdk.name)
    ctx.project = project
    stage = next(s for s in default_stages() if s.name == name)
    res = _run_one(stage, ctx)
    stored = status_mod.read_status(project.build_dir)
    if stored is None or stored.get("project_hash") != status_mod.project_hash(project):
        return res, None
    results = [r for r in _usable_results(project, stored) if r.stage != name] + [res]
    status = build_status(project, project.pdk.name, stored.get("until", name), results)
    if write:
        status_mod.write_atomic(status_mod.status_path(project.build_dir), status_mod.dumps(status))
        status_mod.write_atomic(status_mod.report_path(project.build_dir), report_mod.render(project, status))
    return res, status
