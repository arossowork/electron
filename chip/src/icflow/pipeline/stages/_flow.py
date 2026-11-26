"""Shared body of the four LibreLane stages (synth, pnr, sta, signoff): run one slice, read the metrics, decide.

Decision (see docs/chip-flow.md):
- timeout: error.
- exit code non-zero and the step that stopped the flow is not a LibreLane checker (`Checker.*`): error, a tool step
  crashed or could not finish (its last log lines are kept; the metrics may be stale and decide nothing).
- the built-in gates of the stage find a violation in the metrics: fail, with the counts (LibreLane exits non-zero
  when its checkers find violations, and the metrics say more than the exit code).
- exit code non-zero, stopped by a checker, no gate violation: fail with the checker's message.
- an expected metric is missing: error.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from ... import settings
from ...tools import librelane
from ...tools.metrics import gate_violations, normalize
from ...tools.runner import Mount, ToolUnavailable
from ..result import ERROR, FAIL, PASS, StageResult

# The flow log announces every step as "Running 'Checker.LVS' at ...". The last one is the step that stopped the flow.
_RUNNING = re.compile(r"Running '([A-Za-z0-9_.]+)'")


def mounts(project) -> list[Mount]:
    out = [Mount(project.dir, settings.PROJECT_MOUNT, read_only=True), Mount(project.build_dir, settings.BUILD_MOUNT)]
    extra = librelane.profile_config(project)
    if extra is not None:
        out += [Mount(host, container, read_only=True) for host, container in extra.mounts]
    return out


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def failed_step(output: str) -> str | None:
    """Id of the last step the flow started (the one that stopped it), from the tool output."""
    ids = _RUNNING.findall(output)
    return ids[-1] if ids else None


def run_slice(ctx, stage: str) -> StageResult:
    project = ctx.project
    build = project.build_dir
    sl = next(s for s in settings.SLICES if s.stage == stage)
    first = sl is settings.SLICES[0]
    build.mkdir(parents=True, exist_ok=True)
    write_text(build / "config.json", librelane.config_text(project))
    log = f"logs/{stage}.log"
    try:
        res = ctx.runner.run(librelane.slice_argv(project, sl, first=first), settings.BUILD_MOUNT, mounts(project),
                             timeout=settings.DEFAULT_TIMEOUT_S)
    except ToolUnavailable as e:
        return StageResult(stage, ERROR, messages=[f"tool container unavailable: {e}"])
    out = res.stdout + (("\n" + res.stderr) if res.stderr.strip() else "")
    write_text(build / log, out)
    artifacts = [log, "config.json"]
    if res.timed_out:
        return StageResult(stage, ERROR, artifacts=artifacts,
                           messages=[f"{stage}: the tool did not finish within {settings.DEFAULT_TIMEOUT_S} s (log: build/{project.pdk.name}/{log})"])

    raw = librelane.last_metrics(build)
    metrics: dict = {}
    if raw:
        raw_path = f"raw/{stage}.metrics.json"
        write_text(build / raw_path, json.dumps(raw, indent=1, sort_keys=True) + "\n")
        artifacts.append(raw_path)
        metrics, missing = normalize(stage, raw)
    else:
        missing = ["no metrics in the run directory"]
    where = f"log: build/{project.pdk.name}/{log}"
    step = failed_step(out) if res.returncode != 0 else None
    if res.returncode != 0 and not (step or "").startswith("Checker."):
        # A tool step died: the metrics may be left over from an earlier slice, so they decide nothing.
        tail = librelane.error_tail(build, out)
        return StageResult(stage, ERROR, {}, artifacts,
                           [f"{stage}: the flow stopped in step {step or '?'} (exit {res.returncode}); {where}", *tail])
    violations = gate_violations(stage, metrics)
    if violations:
        return StageResult(stage, FAIL, metrics, artifacts, [f"{stage}: {v}" for v in violations])
    if res.returncode != 0:
        tail = librelane.error_tail(build, out)
        return StageResult(stage, FAIL, metrics, artifacts,
                           [f"{stage}: the tool's check {step} found a violation (exit {res.returncode}); {where}", *tail])
    if missing:
        return StageResult(stage, ERROR, metrics, artifacts,
                           [f"{stage}: the tool finished but these metrics are missing: {', '.join(missing)}; {where}"])
    return StageResult(stage, PASS, metrics, artifacts)
