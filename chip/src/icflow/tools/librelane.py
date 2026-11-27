"""LibreLane: config generation, the command line of a slice, and reading what a slice left in the run directory."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .. import settings
from ..core import paths
from ..core.model import Project
from ..core.profiles import ProfileConfig, profile_of

MAX_TAIL_LINES = 12


def pdk_info(project: Project) -> settings.PdkInfo:
    info = settings.PDKS.get(project.pdk.name)
    if info is None:
        raise ValueError(f"PDK '{project.pdk.name}' is not supported (known: {', '.join(sorted(settings.PDKS))})")
    return info


# The checks of icflow's own signoff. A profile may carry a template that switches some of them off (to save
# time); they stay on: a violation is reported, never hidden. LibreLane variable names of the pinned version.
SIGNOFF_SWITCHES = ("RUN_MAGIC_DRC", "RUN_KLAYOUT_DRC", "RUN_KLAYOUT_XOR", "RUN_LVS")


# LibreLane's Checker.MaxSlewViolations and Checker.MaxCapViolations take their corners from these variables. Their
# default is `[""]`, the "match no corner" wildcard, so by default both checkers only warn and never stop the flow
# (measured on the rv32i_core run: 2659 slew violations in max_ss_100C_1v60, flow exit code 0; the checker's own source,
# librelane/steps/checker.py `TimingViolations`, `corner_override = [""]`). `*` makes every corner an error.
CHECKER_CORNERS = {"MAX_SLEW_VIOLATION_CORNERS": ["*"], "MAX_CAP_VIOLATION_CORNERS": ["*"]}


def repair_config(project: Project, profile_vars: dict | None = None) -> dict:
    """What makes the resizer repair against the corner that fails and the parasitics that sign-off sees (measured, see
    `settings.PDKS`): the slowest corner for repair_design, the extracted wire capacitance for the layers the estimate
    uses, the clock buffer spacing and, where the data table says so, the repair margins and the clock buffer list.
    LibreLane repairs in the default (typical) corner with the tech-LEF capacitance, which has no coupling: the repaired
    design then fails slew and capacitance after extraction in the slow corner. `profile_vars`: the variables a target
    profile set (it may bring its own corners and libraries; the slowest corner is then one of those)."""
    info = pdk_info(project)
    sta = (profile_vars or {}).get("STA_CORNERS")
    if sta and not info.repair_with_profile:
        return {}
    cfg: dict = {
        "RSZ_CORNERS": [settings.slowest_corner(sta) if sta else info.default_slow_corner],
    }
    if info.default_fast_corner:        # hold is worst in the fastest corner (the data table says where adding it is safe)
        cfg["RSZ_CORNERS"].append(settings.fastest_corner(sta) if sta else info.default_fast_corner)
    if info.repair_margin_pct is not None:
        cfg["DESIGN_REPAIR_MAX_SLEW_PCT"] = cfg["DESIGN_REPAIR_MAX_CAP_PCT"] = info.repair_margin_pct
    if info.layers_rc:
        cfg["LAYERS_RC"] = {rc: {layer: dict(v) for layer, v in layers.items()} for rc, layers in info.layers_rc.items()}
    if info.cts_buffer_distance_um is not None:
        cfg["CTS_DISTANCE_BETWEEN_BUFFERS"] = info.cts_buffer_distance_um
    if info.cts_clk_buffers is not None:
        cfg["CTS_CLK_BUFFERS"] = list(info.cts_clk_buffers)
    return cfg


def profile_config(project: Project) -> ProfileConfig | None:
    """What the target profile adds to the run (variables and read-only mounts); None without a profile."""
    found = profile_of(project)
    if found is None or found[0].config is None:
        return None
    return found[0].config(project, found[1])


def make_config(project: Project) -> dict:
    """The LibreLane config of a project. One clock only (check enforces it). Variable names are the ones of the
    pinned LibreLane: CLOCK_PORT, CLOCK_PERIOD (ns), FP_SIZING with FP_CORE_UTIL (percent) or with DIE_AREA
    (x0 y0 x1 y1 in um). A target profile lays its variables over these (it fixes the die itself, then `die` is
    empty); the signoff switches are forced on afterwards."""
    (clk,) = project.clocks
    cfg: dict = {
        "DESIGN_NAME": project.top,
        "VERILOG_FILES": [paths.container_path(f) for f in project.source_files],
        "CLOCK_PORT": clk.port,
        "CLOCK_PERIOD": clk.period_ns,
        **CHECKER_CORNERS,
    }
    die = project.die
    if die.utilization is not None:
        cfg["FP_SIZING"] = "relative"
        cfg["FP_CORE_UTIL"] = round(die.utilization * 100, 6)
    elif die.width_um is not None:
        cfg["FP_SIZING"] = "absolute"
        cfg["DIE_AREA"] = [0, 0, die.width_um, die.height_um]
    if project.pnr.antenna_repair_iterations is not None:
        cfg["GRT_ANTENNA_REPAIR_ITERS"] = project.pnr.antenna_repair_iterations
    if project.pnr.antenna_repair_margin_pct is not None:
        cfg["GRT_ANTENNA_REPAIR_MARGIN"] = project.pnr.antenna_repair_margin_pct
    inc = paths.source_include_dirs(project)
    if inc:
        cfg["VERILOG_INCLUDE_DIRS"] = inc
    extra = profile_config(project)
    if extra is not None:
        cfg.update(extra.variables)
        cfg.update({k: True for k in SIGNOFF_SWITCHES if k in cfg and not cfg[k]})
    # after the profile: it may set its own corners (Tiny Tapeout runs gf180mcuD at 3.3 V), and the repair corner must be one of them
    cfg.update(repair_config(project, cfg))
    return cfg


def config_text(project: Project) -> str:
    return json.dumps(make_config(project), indent=2, sort_keys=True) + "\n"


def slice_argv(project: Project, sl: settings.Slice, *, first: bool) -> list[str]:
    """`librelane` call of one slice. All slices share one run tag; the first one starts a fresh run."""
    info = pdk_info(project)
    scl = project.pdk.cell_library or info.cell_library
    argv = ["librelane", "-p", project.pdk.name, "-s", scl, "--run-tag", settings.RUN_TAG, "--hide-progress-bar"]
    if first:
        argv.append("--overwrite")
    if sl.first:
        argv += ["-F", sl.first]
    if sl.last:
        argv += ["-T", sl.last]
    return [*argv, "config.json"]


def run_dir(build_dir: Path) -> Path:
    return build_dir / settings.RUNS_DIR / settings.RUN_TAG


_STEP_DIR = re.compile(r"^(\d+)-")


def last_state(build_dir: Path) -> dict | None:
    """The state the latest finished step left (`state_out.json` of the highest step directory that has one).
    Its `metrics` are cumulative: the tool's metrics up to that step. None when no step finished."""
    rd = run_dir(build_dir)
    if not rd.is_dir():
        return None
    steps = sorted((d for d in rd.iterdir() if d.is_dir() and _STEP_DIR.match(d.name)),
                   key=lambda d: int(_STEP_DIR.match(d.name).group(1)), reverse=True)  # type: ignore[union-attr]
    for d in steps:
        f = d / "state_out.json"
        if f.is_file():
            try:
                data = json.loads(f.read_text())
            except json.JSONDecodeError:
                continue
            return data if isinstance(data, dict) else None
    return None


def last_metrics(build_dir: Path) -> dict:
    st = last_state(build_dir)
    m = st.get("metrics") if st else None
    return m if isinstance(m, dict) else {}


def final_view(build_dir: Path, kind: str, project: Project, suffix: str) -> Path:
    """Path of a final view: `runs/<tag>/final/<kind>/<top><suffix>`."""
    return run_dir(build_dir) / "final" / kind / f"{project.top}{suffix}"


def error_tail(build_dir: Path, output: str) -> list[str]:
    """The last relevant lines of a failed slice: the run's error.log when it has content, else the end of the
    tool output."""
    log = run_dir(build_dir) / "error.log"
    text = log.read_text(errors="replace") if log.is_file() else ""
    lines = [ln.rstrip() for ln in (text or output).splitlines() if ln.strip()]
    return lines[-MAX_TAIL_LINES:]
