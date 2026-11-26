"""Icarus Verilog runs: compile a bench with the sources (RTL) or the netlist and the cell models (gate), run it,
and decide from the output. The pass rule is the one documented in docs/chip-yaml.md."""

from __future__ import annotations

from pathlib import Path

from .. import settings
from ..core.model import Project, SimTest
from .runner import Mount, ToolRunner

MAX_DETAIL_LINES = 6
MAX_DETAIL_CHARS = 600


def verdict(returncode: int, stdout: str, timed_out: bool = False) -> tuple[bool, str]:
    """(passed, why). PASS needs exit code 0, a line that is exactly `PASS`, and no line starting with `FAIL`."""
    if timed_out:
        return False, "timeout"
    lines = [ln.strip() for ln in stdout.splitlines()]
    fails = [ln for ln in lines if ln.startswith("FAIL")]
    if returncode != 0:
        return False, f"exit code {returncode}"
    if fails:
        return False, f"bench printed {fails[0]!r}"
    if "PASS" not in lines:
        return False, "no PASS line in the output"
    return True, "PASS"


def trim(text: str) -> str:
    """Last lines of a tool message, bounded."""
    lines = [ln.rstrip() for ln in text.splitlines() if ln.strip()]
    out = "\n".join(lines[-MAX_DETAIL_LINES:])
    return out if len(out) <= MAX_DETAIL_CHARS else "..." + out[-MAX_DETAIL_CHARS:]


def compile_errors(text: str) -> str:
    """The error lines of a compile log (iverilog also prints timescale warnings); the end of the log if there is none."""
    errs = [ln.rstrip() for ln in text.splitlines() if "error" in ln.lower() or "syntax" in ln.lower()]
    return trim("\n".join(errs)) if errs else trim(text)


def compile_argv(vvp: str, defines: tuple[str, ...], files: list[str], include_dirs: list[str]) -> list[str]:
    argv = ["iverilog", "-g2012", "-Wall", "-o", vvp]
    argv += [f"-D{d}" for d in defines]
    argv += [f"-I{d}" for d in include_dirs]
    return [*argv, *files]


def run_test(runner: ToolRunner, project: Project, test: SimTest, files: list[str], defines: tuple[str, ...],
             timeout_run: float = settings.SIM_RUN_TIMEOUT_S) -> dict:
    """Compile and run one test. Returns {passed, level, message} and writes its logs under build/<pdk>/sim/<name>/.
    `files` are container paths: for the RTL level the sources, for gate level the netlist and the cell models; the
    bench is added first."""
    if test.simulator == "verilator":
        from . import verilator
        return verilator.run_test(runner, project, test, files, defines, timeout_run)
    rel = f"sim/{test.name}"
    out_dir = project.build_dir / rel
    out_dir.mkdir(parents=True, exist_ok=True)
    mounts = [Mount(project.dir, settings.PROJECT_MOUNT, read_only=True), Mount(project.build_dir, settings.BUILD_MOUNT)]
    cwd = f"{settings.BUILD_MOUNT}/{rel}"
    vvp = f"{cwd}/tb.vvp"
    includes = sorted({f"{settings.PROJECT_MOUNT}/{Path(f).parent.as_posix()}" for f in project.source_files})
    bench = f"{settings.PROJECT_MOUNT}/{test.bench}"
    comp = runner.run(compile_argv(vvp, defines, [bench, *files], includes), cwd, mounts,
                      timeout=settings.SIM_COMPILE_TIMEOUT_S)
    (out_dir / "compile.log").write_text(comp.stdout + comp.stderr)
    base = {"level": test.level, "log": f"{rel}/run.log"}
    if comp.timed_out or comp.returncode != 0:
        why = "compile timed out" if comp.timed_out else "compile error"
        return {"passed": False, **base, "log": f"{rel}/compile.log",
                "message": f"{why}: {compile_errors(comp.stderr + chr(10) + comp.stdout)}"}
    plusargs = [f"+{a.replace('{project}', settings.PROJECT_MOUNT)}" for a in test.plusargs]
    timeout_run = test.timeout_s or timeout_run
    run = runner.run(["vvp", "-n", vvp, *plusargs], cwd, mounts, timeout=timeout_run)
    (out_dir / "run.log").write_text(run.stdout + run.stderr)
    ok, why = verdict(run.returncode, run.stdout, run.timed_out)
    if ok:
        return {"passed": True, **base, "message": "PASS"}
    detail = f"timeout after {timeout_run:g} s" if run.timed_out else f"{why}: {trim(run.stdout + chr(10) + run.stderr)}"
    if not run.timed_out and why.startswith("bench printed"):
        detail = why
    return {"passed": False, **base, "message": detail}
