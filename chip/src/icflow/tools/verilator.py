"""Verilator runs: build a bench with `--binary --timing` and run the executable. Same inputs and same verdict rule as
the Icarus path (`tools/simulate.py`); a test picks it with `simulator: verilator`.

Verilator is a 2-state, cycle-based simulator and lints strictly. A test it cannot run FAILS with the tool's own
message. It never falls back to Icarus: a result must say which simulator produced it.
"""

from __future__ import annotations

import json
import re
import time
from .. import settings
from ..core import paths
from ..core.model import Project, SimTest
from .runner import ToolRunner

BUILD_JOBS = 2                     # the machine is shared; the C++ build is the slow part of a short test
EXE = "simv"
OBJ = "obj"

_MODULE = re.compile(r"\bmodule\s+([A-Za-z_][A-Za-z0-9_$]*)")
# `<type> [#(...)] <name> (`: only the type names that are modules of the file matter, so keywords do no harm.
_INSTANCE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_$]*)\s+(?:#\s*\((?:[^()]|\([^()]*\))*\)\s*)?[A-Za-z_][A-Za-z0-9_$]*\s*\(")
# 4-state literals: a 2-state simulator turns x and z into 0.
FOUR_STATE = re.compile(r"\d*'[sS]?[bBhHoOdD]_?[0-9a-fA-F_]*[xXzZ?]")
_COMMENTS = re.compile(r"/\*.*?\*/|//[^\n]*", re.S)


def bench_top(text: str) -> str | None:
    """The top module of a bench file: the only module that no other module of the file instantiates. None when that
    is not unique (the caller then lets Verilator choose or fail)."""
    clean = _COMMENTS.sub(" ", text)
    mods = _MODULE.findall(clean)
    used = {m for m in _INSTANCE.findall(clean)}
    tops = [m for m in mods if m not in used]
    return tops[0] if len(tops) == 1 else None


def uses_four_state(text: str) -> bool:
    return FOUR_STATE.search(_COMMENTS.sub(" ", text)) is not None


def third_party(files: list[str]) -> list[str]:
    """The files outside the project, its sibling folders and its build folder: the PDK cell models."""
    own = (f"{settings.PROJECT_MOUNT}/", f"{settings.WORKSPACE_MOUNT}/", f"{settings.BUILD_MOUNT}/")
    return [f for f in files if not f.startswith(own)]


def waiver_text(files: list[str]) -> str:
    """A Verilator config file that switches lint warnings off in third-party files: only the project's own code is
    linted strictly (the PDK models are not ours to fix)."""
    waived = third_party(files)
    return "`verilator_config\n" + "".join(f'lint_off -file "{f}"\nlint_off -rule MULTIDRIVEN -file "{f}"\n' for f in waived) if waived else ""


def compile_argv(top: str | None, files: list[str], include_dirs: list[str], defines: tuple[str, ...],
                 extra: tuple[str, ...], cwd: str) -> list[str]:
    argv = ["verilator", "--binary", "--timing", "-Mdir", f"{cwd}/{OBJ}", "-o", EXE, "-j", str(BUILD_JOBS),
            "-CFLAGS", "-O2", "--quiet-stats"]
    if top:
        argv += ["--top-module", top]
    argv += [f"-D{d}" for d in defines]
    argv += [f"-I{d}" for d in include_dirs]
    return [*argv, *extra, *files]


def problems(text: str) -> str:
    """The `%Error` and `%Warning` lines of a Verilator log, bounded; the end of the log when there are none."""
    from .simulate import trim
    hits = [ln.rstrip() for ln in text.splitlines() if ln.startswith(("%Error", "%Warning"))]
    return trim("\n".join(hits)) if hits else trim(text)


def run_test(runner: ToolRunner, project: Project, test: SimTest, files: list[str], defines: tuple[str, ...],
             timeout_run: float = settings.SIM_RUN_TIMEOUT_S) -> dict:
    """Build and run one test with Verilator. Same result shape as `simulate.run_test`, plus `simulator`. Logs go to
    build/<pdk>/sim/<name>/ (`compile.log`, `run.log`, `timing.json`: wall seconds of both steps, kept out of the status
    because it differs from run to run)."""
    from .simulate import clock_define, include_dirs, sim_mounts, trim, verdict
    rel = f"sim/{test.name}"
    out_dir = project.build_dir / rel
    out_dir.mkdir(parents=True, exist_ok=True)
    mounts = sim_mounts(project)
    cwd = f"{settings.BUILD_MOUNT}/{rel}"
    bench_rel = paths.bench_rel(project, test)
    bench = paths.container_path(bench_rel)
    # the same include path as the Icarus path: the bench folder, the sources, the extra sources and icflow_check.vh
    includes = include_dirs(project, test)
    defines = (*defines, clock_define(project))
    top = bench_top((project.dir / bench_rel).read_text(errors="replace"))
    base = {"level": test.level, "log": f"{rel}/run.log", "simulator": "verilator"}
    t0 = time.monotonic()
    waive = waiver_text(files)
    (out_dir / "waive.vlt").write_text(waive)
    vlt = [f"{cwd}/waive.vlt"] if waive else []
    comp = runner.run(compile_argv(top, [*vlt, bench, *files], includes, defines, test.simulator_args, cwd), cwd, mounts,
                      timeout=settings.SIM_COMPILE_TIMEOUT_S)
    t_compile = time.monotonic() - t0
    log = comp.stdout + comp.stderr
    (out_dir / "compile.log").write_text(log)
    if comp.timed_out or comp.returncode != 0:
        why = "compile timed out" if comp.timed_out else "verilator cannot build this test"
        hint = ("" if comp.timed_out else
                "\nVerilator is 2-state and lints strictly: fix the code, or waive a warning with `simulator_args` "
                "(for example -Wno-WIDTH), or run this test with `simulator: iverilog`")
        return {"passed": False, **base, "log": f"{rel}/compile.log", "message": f"{why}: {problems(log)}{hint}"}
    plusargs = [f"+{a.replace('{project}', settings.PROJECT_MOUNT).replace('{workspace}', settings.WORKSPACE_MOUNT)}"
                for a in test.plusargs]
    timeout_run = test.timeout_s or timeout_run
    t1 = time.monotonic()
    run = runner.run([f"{cwd}/{OBJ}/{EXE}", *plusargs], cwd, mounts, timeout=timeout_run)
    t_run = time.monotonic() - t1
    (out_dir / "run.log").write_text(run.stdout + run.stderr)
    (out_dir / "timing.json").write_text(json.dumps({"simulator": "verilator", "compile_s": round(t_compile, 2),
                                                     "run_s": round(t_run, 2)}, indent=1) + "\n")
    ok, why = verdict(run.returncode, run.stdout, run.timed_out)
    if ok:
        return {"passed": True, **base, "message": "PASS"}
    detail = f"timeout after {timeout_run:g} s" if run.timed_out else f"{why}: {trim(run.stdout + chr(10) + run.stderr)}"
    if not run.timed_out and why.startswith("bench printed"):
        detail = why
    return {"passed": False, **base, "message": detail}
