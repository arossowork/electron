"""Icarus Verilog runs: compile a bench with the sources (RTL) or the netlist and the cell models (gate), run it,
and decide from the output. The pass rule is the one documented in docs/chip-yaml.md."""

from __future__ import annotations

import re
from pathlib import Path

from .. import settings
from ..core import paths
from ..core.model import Project, SimTest
from . import sdf
from .mounts import project_mounts
from .runner import Mount, ToolRunner

MAX_DETAIL_LINES = 6
MAX_DETAIL_CHARS = 600


def verdict(returncode: int, stdout: str, timed_out: bool = False) -> tuple[bool, str]:
    """(passed, why). PASS needs exit code 0, a line that is exactly `PASS`, no line starting with `FAIL` and no line
    starting with the tag of a timing-check violation (SDF simulation, tools/sdf.py)."""
    if timed_out:
        return False, "timeout"
    lines = [ln.strip() for ln in stdout.splitlines()]
    fails = [ln for ln in lines if ln.startswith("FAIL")]
    violations = [ln for ln in lines if ln.startswith(sdf.VIOLATION_TAG)]
    if returncode != 0:
        return False, f"exit code {returncode}"
    if violations:
        return False, f"timing check violated: {violations[0]!r}" + (f" (and {len(violations) - 1} more)" if len(violations) > 1 else "")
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


def compile_argv(vvp: str, defines: tuple[str, ...], files: list[str], include_dirs: list[str],
                 extra: tuple[str, ...] = ()) -> list[str]:
    argv = ["iverilog", "-g2012", "-Wall", "-o", vvp, *extra]
    argv += [f"-D{d}" for d in defines]
    argv += [f"-I{d}" for d in include_dirs]
    return [*argv, *files]


def sim_mounts(project: Project) -> list[Mount]:
    """The mounts of the project (project, build and, for a sibling-folder file, workspace: `tools.mounts`) and icflow's
    data folder with `icflow_check.vh` (read-only)."""
    data = Path(__file__).resolve().parent.parent / "data"
    return [*project_mounts(project), Mount(data, settings.CHECK_HEADER_MOUNT, read_only=True)]


def include_dirs(project: Project, test: SimTest | None = None) -> list[str]:
    """Container folders a simulator searches for `include files: the bench's folder, the project, the folders of the
    sources and of the test's extra sources (`core.paths.include_dirs`), then icflow's own `icflow_check.vh` folder."""
    return [*(paths.container_path(d) for d in paths.include_dirs(project, test)), settings.CHECK_HEADER_MOUNT]


def clock_define(project: Project) -> str:
    """`ICFLOW_CLOCK_PERIOD_NS=<period of the one clock>`: every compile of a bench gets the declared period, so a bench
    can follow chip.yaml (`always #(`ICFLOW_CLOCK_PERIOD_NS / 2.0) clk = ~clk;`) instead of repeating the number."""
    (clk,) = project.clocks
    return f"ICFLOW_CLOCK_PERIOD_NS={float(clk.period_ns)!r}"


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
    mounts = sim_mounts(project)
    cwd = f"{settings.BUILD_MOUNT}/{rel}"
    vvp = f"{cwd}/tb.vvp"
    includes = include_dirs(project, test)
    bench = paths.container_path(paths.bench_rel(project, test))
    defines = (*defines, clock_define(project))
    comp = runner.run(compile_argv(vvp, defines, [bench, *files], includes), cwd, mounts,
                      timeout=settings.SIM_COMPILE_TIMEOUT_S)
    (out_dir / "compile.log").write_text(comp.stdout + comp.stderr)
    base = {"level": test.level, "log": f"{rel}/run.log"}
    if comp.timed_out or comp.returncode != 0:
        why = "compile timed out" if comp.timed_out else "compile error"
        return {"passed": False, **base, "log": f"{rel}/compile.log",
                "message": f"{why}: {compile_errors(comp.stderr + chr(10) + comp.stdout)}"}
    plusargs = [f"+{a.replace('{project}', settings.PROJECT_MOUNT).replace('{workspace}', settings.WORKSPACE_MOUNT)}"
                for a in test.plusargs]
    timeout_run = test.timeout_s or timeout_run
    run = runner.run(["vvp", "-n", vvp, *plusargs], cwd, mounts, timeout=timeout_run)
    (out_dir / "run.log").write_text(run.stdout + run.stderr)
    ok, why = verdict(run.returncode, run.stdout, run.timed_out)
    if ok:
        return {"passed": True, **base, "message": "PASS"}
    detail = f"timeout after {timeout_run:g} s" if run.timed_out else f"{why}: {trim(run.stdout + chr(10) + run.stderr)}"
    if not run.timed_out and why.startswith(("bench printed", "timing check")):
        detail = why
    return {"passed": False, **base, "message": detail}


# ---- timing simulation with the SDF ---------------------------------------------------------------------------------

SDF_COMPILE_FLAGS = ("-gspecify", "-ginterconnect")      # without them Icarus drops the specify blocks and `$sdf_annotate`


def bench_scope(bench_text: str, top: str, dut: str | None = None) -> tuple[str, str]:
    """(bench top module, hierarchical path of the design instance), read from the bench source. `dut` (the test's
    `dut:` key) overrides the search. The instance must sit directly in the bench top module; otherwise name it."""
    if dut:
        return dut.split(".")[0], dut
    text = re.sub(r"//[^\n]*|/\*.*?\*/", "", bench_text, flags=re.S)
    mods = [(m.start(), m.group(1)) for m in re.finditer(r"^\s*module\s+([A-Za-z_]\w*)", text, re.M)]
    inst = re.search(rf"^\s*{re.escape(top)}\s*(?:#\s*\([^;]*?\)\s*)?([A-Za-z_]\w*)\s*\(", text, re.M | re.S)
    if not mods or inst is None:
        raise ValueError(f"cannot find an instance of {top} in the bench: write `dut: <bench module>.<instance>` in the test")
    owner = [name for pos, name in mods if pos < inst.start()][-1]
    return owner, f"{owner}.{inst.group(1)}"


def sdf_path(project: Project, corner: str) -> Path:
    """Host path of the SDF of one corner in the run directory (LibreLane's `final/sdf/<corner>/<top>__<corner>.sdf`)."""
    return project.build_dir / settings.RUNS_DIR / settings.RUN_TAG / "final" / "sdf" / corner / f"{project.top}__{corner}.sdf"


def available_corners(project: Project) -> list[str]:
    d = project.build_dir / settings.RUNS_DIR / settings.RUN_TAG / "final" / "sdf"
    return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def prepare_models(runner: ToolRunner, project: Project, info: settings.PdkInfo) -> tuple[list[str], list[str]]:
    """(model files in the container, notes). The timing models as the PDK ships them, except for the statements a PDK
    lists in `sdf_model_cuts`: those go to a copy under `build/<pdk>/sim/models/`, made inside the container."""
    srcs = [f"{info.models_dir}/{m}" for m in info.model_files]
    if not info.sdf_model_cuts:
        return srcs, []
    out_rel = "sim/models"
    (project.build_dir / out_rel).mkdir(parents=True, exist_ok=True)
    mounts = [Mount(project.build_dir, settings.BUILD_MOUNT)]
    code = ("import re,sys\n"
            "src,dst=sys.argv[1:3]; t=open(src).read(); n=0\n"
            "for pat in sys.argv[3:]:\n"
            "    t,k=re.subn(pat,'',t); n+=k\n"
            "open(dst,'w').write(t); print('cut',n)\n")
    files, notes = [], []
    for m, src in zip(info.model_files, srcs):
        if m not in info.sdf_cut_files:
            files.append(src)
            continue
        dst = f"{settings.BUILD_MOUNT}/{out_rel}/{m}"
        res = runner.run(["python3", "-I", "-c", code, src, dst, *info.sdf_model_cuts], settings.BUILD_MOUNT, mounts, timeout=120)
        if res.returncode != 0:
            raise RuntimeError(f"could not prepare the timing model {m}: {trim(res.stderr or res.stdout)}")
        files.append(dst)
        cut = re.search(r"cut (\d+)", res.stdout)
        if cut and int(cut.group(1)):
            notes.append(f"{m}: {cut.group(1)} edge-sensitive ifnone paths cut (Icarus cannot compile them)")
    return files, notes


def run_sdf_test(runner: ToolRunner, project: Project, test: SimTest, netlist: str, info: settings.PdkInfo,
                 models: list[str], timeout_run: float = settings.SIM_RUN_TIMEOUT_S) -> dict:
    """Run one `timing: sdf` test: for each corner, the routed netlist and the PDK timing models, annotated with the
    SDF of that corner, plus icflow's own timing checks from the same SDF. Returns the result of the test with
    `corners: {corner: {passed, message, ...}}`; the test passes only when every corner does."""
    have = available_corners(project)
    try:
        corners = list(test.corners) or [settings.slowest_corner(have), settings.fastest_corner(have)]
    except ValueError as e:
        return {"passed": False, "level": test.level, "timing": "sdf", "log": f"sim/{test.name}/", "corners": {},
                "message": f"cannot pick the slowest and the fastest corner of the run: {e}"}
    rel = f"sim/{test.name}"
    base = {"level": test.level, "timing": "sdf", "log": f"{rel}/", "corners": {}}
    missing = [c for c in corners if c not in have or not sdf_path(project, c).is_file()]
    if missing:
        return {"passed": False, **base, "message": f"no SDF for corner {', '.join(missing)} in the run "
                f"(corners it has: {', '.join(have) or 'none'})"}
    bench_text = (project.dir / paths.bench_rel(project, test)).read_text(errors="replace")
    try:
        top_mod, scope = bench_scope(bench_text, project.top, test.dut)
    except ValueError as e:
        return {"passed": False, **base, "message": str(e)}
    mounts = sim_mounts(project)
    bench = paths.container_path(paths.bench_rel(project, test))
    includes = include_dirs(project, test)
    plusargs = [f"+{a.replace('{project}', settings.PROJECT_MOUNT).replace('{workspace}', settings.WORKSPACE_MOUNT)}"
                for a in test.plusargs]
    timeout_run = test.timeout_s or timeout_run
    defines = (clock_define(project),)
    for corner in corners:
        crel = f"{rel}/{corner}"
        out_dir = project.build_dir / crel
        out_dir.mkdir(parents=True, exist_ok=True)
        cwd = f"{settings.BUILD_MOUNT}/{crel}"
        parsed = sdf.parse_timing_checks(sdf_path(project, corner).read_text(errors="replace"))
        sdf_in_container = f"{settings.BUILD_MOUNT}/{settings.RUNS_DIR}/{settings.RUN_TAG}/final/sdf/{corner}/{project.top}__{corner}.sdf"
        text, counts = sdf.render_checks(parsed, scope, sdf_in_container)
        (out_dir / "icflow_sdf_checks.v").write_text(text)
        vvp = f"{cwd}/tb.vvp"
        argv = compile_argv(vvp, defines, [bench, f"{cwd}/icflow_sdf_checks.v", netlist, *models], includes,
                            (*SDF_COMPILE_FLAGS, "-s", top_mod, "-s", "icflow_sdf_checks"))
        comp = runner.run(argv, cwd, mounts, timeout=settings.SIM_COMPILE_TIMEOUT_S)
        (out_dir / "compile.log").write_text(comp.stdout + comp.stderr)
        row: dict = {"checks": counts, "unsupported_checks": len(parsed.unsupported)}
        if comp.timed_out or comp.returncode != 0:
            row.update(passed=False, log=f"{crel}/compile.log",
                       message=("compile timed out" if comp.timed_out else "compile error: " +
                                compile_errors(comp.stderr + chr(10) + comp.stdout)))
        else:
            run = runner.run(["vvp", "-n", vvp, *plusargs], cwd, mounts, timeout=timeout_run)
            (out_dir / "run.log").write_text(run.stdout + run.stderr)
            ok, why = verdict(run.returncode, run.stdout, run.timed_out)
            row.update(annotation=sdf.annotation_problems(run.stdout + chr(10) + run.stderr), log=f"{crel}/run.log")
            detail = f"timeout after {timeout_run:g} s" if run.timed_out else why
            if not ok and not run.timed_out and not why.startswith(("bench printed", "timing check", "exit code")):
                detail = f"{why}: {trim(run.stdout + chr(10) + run.stderr)}"
            row.update(passed=ok, message="PASS" if ok else detail)
        base["corners"][corner] = row
    bad = {c: r for c, r in base["corners"].items() if not r["passed"]}
    ok = not bad
    msg = "PASS" if ok else "; ".join(f"{c}: {r['message']}" for c, r in bad.items())
    return {**base, "passed": ok, "message": msg}
