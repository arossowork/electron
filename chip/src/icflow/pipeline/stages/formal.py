"""formal (optional stage, key `formal.tasks`): SymbiYosys properties on the RTL, one run per task.

A task is `{name, mode: prove|bmc|cover, depth, files, top, parameters, timeout_s, verifies}`. The properties live in the RTL
(`ifdef FORMAL`) or in a file named in `files`; `sby` reads them with Yosys `-formal`. Status per task:

- `proved`: `mode: prove` and the induction converged (a proof for every depth).
- `bounded`: `mode: bmc` and no violation up to `depth` (what the project asked for; not a proof).
- `covered`: `mode: cover` and every cover statement is reachable.
- `failed`: a counterexample (the trace is in the artifacts) or an unreachable cover.
- `unverified`: UNKNOWN or a timeout. A `prove` task whose induction does not converge is this, never `bounded`.

Metrics: tasks.<name>.{status, passed, mode, depth, detail}, tasks_run, tasks_failed, tasks_unverified. The stage passes when
every task passed; `unverified` fails it, with a message that says so."""

from __future__ import annotations

import shutil
from pathlib import Path

from ... import settings
from ...tools import sby
from ...tools.runner import Mount, ToolUnavailable
from ..result import ERROR, FAIL, PASS, StageResult

OUT = "formal"


def run(ctx) -> StageResult:
    project = ctx.project
    tasks = project.formal.tasks
    mounts = [Mount(project.dir, settings.PROJECT_MOUNT, read_only=True), Mount(project.build_dir, settings.BUILD_MOUNT)]
    results: dict[str, dict] = {}
    msgs: list[str] = []
    arts: list[str] = []
    for t in tasks:
        rel = f"{OUT}/{t.name}"
        work = project.build_dir / rel
        work.mkdir(parents=True, exist_ok=True)
        files = [f"{settings.PROJECT_MOUNT}/{f}" for f in (*project.source_files, *t.files)]
        includes = sorted({f"{settings.PROJECT_MOUNT}/{Path(f).parent.as_posix()}" for f in (*project.source_files, *t.files)})
        (work / f"{t.name}.sby").write_text(sby.sby_text(t, t.top or project.top, files, includes))
        w = f"{settings.BUILD_MOUNT}/{rel}"
        shutil.rmtree(work / "out", ignore_errors=True)
        try:
            res = ctx.runner.run(["sby", "-f", "-d", f"{w}/out", f"{w}/{t.name}.sby"], w, mounts,
                                 timeout=t.timeout_s or settings.DEFAULT_TIMEOUT_S)
        except ToolUnavailable as e:
            return StageResult("formal", ERROR, {"tasks": results}, arts, [f"tool container unavailable: {e}"])
        log_file = work / "out" / "logfile.txt"
        log = log_file.read_text(errors="replace") if log_file.is_file() else res.stdout + res.stderr
        r = sby.classify(t, res.returncode, log, res.timed_out)
        results[t.name] = {"status": r.status, "passed": r.passed, "mode": t.mode, "depth": t.depth, "detail": r.detail}
        arts += [f"{rel}/{t.name}.sby", f"{rel}/out/logfile.txt"]
        if r.status == "failed" and (work / "out" / "engine_0").is_dir():
            arts += [f"{rel}/out/engine_0/{p.name}" for p in sorted((work / "out" / "engine_0").glob("*.vcd"))]
        if r.status not in ("proved", "bounded", "covered"):
            msgs.append(f"formal task {t.name}: {r.status}: {r.detail}")
            msgs += [f"  {m}" for m in r.messages]
    failed = sum(v["status"] == "failed" for v in results.values())
    unver = sum(v["status"] == "unverified" for v in results.values())
    broken = any(v["status"] == "error" for v in results.values())
    metrics = {"tasks": results, "tasks_run": len(results), "tasks_failed": failed, "tasks_unverified": unver}
    return StageResult("formal", ERROR if broken else PASS if not (failed or unver) else FAIL, metrics, arts, msgs)
