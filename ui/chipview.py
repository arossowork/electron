"""Chip (icflow) side of the local web UI: project discovery, the build view, sources, layout images and background jobs.

Everything here reads files that icflow wrote (`build/<pdk>/status.json`, `REPORT.md`, `raw/*.metrics.json`) or runs
`python -m icflow.cli` as a background job. It never edits a project and never writes into `build/`. Requests carry
only a project name (looked up in the discovered folders), a PDK name (checked against icflow's list) and a stage name
(checked against icflow's stage list): no path or shell string is built from request data.
"""

from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = Path(os.environ.get("HWUI_CACHE") or Path(__file__).parent / ".cache")
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,40}$")
MAX_SOURCE_BYTES = 512 * 1024
LOG_CHUNK = 64 * 1024

try:  # icflow is optional: without it the view still shows status.json and the report, but no trace
    from icflow import settings as ic_settings
    from icflow.core.model import ALL_STAGE_NAMES, active_stages
    from icflow.core.validate import check_project
    from icflow.pipeline import engine as ic_engine
    from icflow.pipeline import status as ic_status
    from icflow.pipeline.trace import trace as ic_trace
    from icflow.tools import irdrop as ic_irdrop
    from icflow.tools import librelane as ic_librelane
    from icflow.tools import metrics as ic_metrics
    HAVE_ICFLOW = True
except ImportError:  # pragma: no cover - the root environment installs icflow
    HAVE_ICFLOW = False
    ALL_STAGE_NAMES = ("check", "sim", "formal", "fpga", "synth", "pnr", "sta", "spice", "signoff", "equiv", "gds")
    ic_settings = None

PDKS = tuple(ic_settings.PDKS) if ic_settings else ("sky130A", "gf180mcuD")
IMAGE = ic_settings.image_ref() if ic_settings else "hpretl/iic-osic-tools"
STAGE_HELP = {
    "check": "static checks of chip.yaml, requirements and files", "sim": "RTL simulation of the benches",
    "formal": "formal properties (SymbiYosys)", "fpga": "FPGA bitstream and timing (nextpnr)",
    "synth": "logic synthesis (Yosys)", "pnr": "place and route (OpenROAD)",
    "sta": "static timing, slew, capacitance and IR drop", "spice": "worst paths in SPICE against STA",
    "signoff": "DRC, LVS, antenna, gate-level simulation", "equiv": "RTL against the netlists (equivalence)",
    "gds": "final GDS and manifest"}


# ---------------------------------------------------------------- discovery

def chip_roots() -> list[Path]:
    """Folders whose subfolders are chip projects: chip/examples and chip/projects, or HWUI_CHIP_ROOTS (os.pathsep list)."""
    env = os.environ.get("HWUI_CHIP_ROOTS")
    roots = [Path(p) for p in env.split(os.pathsep) if p] if env else [ROOT / "chip" / "examples", ROOT / "chip" / "projects"]
    return [r.resolve() for r in roots if r.is_dir()]


def discover() -> dict[str, Path]:
    """{name: folder} of every folder with a chip.yaml under the roots. The first root wins on a repeated name."""
    found: dict[str, Path] = {}
    for root in chip_roots():
        for d in sorted(root.iterdir()):
            if d.is_dir() and NAME_RE.match(d.name) and (d / "chip.yaml").is_file() and d.name not in found:
                found[d.name] = d.resolve()
    return found


STUDY_FILES = ("thermal.yaml", "study.yaml")


def study_file(d: Path) -> Path | None:
    """The study file of a package study folder (no chip.yaml): thermal.yaml, else study.yaml with a `layers` key."""
    if (d / "chip.yaml").is_file():
        return None
    for f in STUDY_FILES:
        p = d / f
        if p.is_file():
            if f == "thermal.yaml":
                return p
            try:
                if re.search(r"^(layers|stack|blocks):", p.read_text(errors="replace"), re.M):
                    return p
            except OSError:
                pass
    return None


def discover_studies() -> dict[str, Path]:
    """Folders with a study file and no chip.yaml: package studies (for example the thermal study of a memory stack).
    The output goes to <folder>/build/thermal, whatever the file is called."""
    found: dict[str, Path] = {}
    for root in chip_roots():
        for d in sorted(root.iterdir()):
            if d.is_dir() and NAME_RE.match(d.name) and study_file(d):
                found.setdefault(d.name, d.resolve())
    return found


def project_dir(name: str) -> Path:
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ValueError("project names use lowercase letters, digits, '-' and '_'")
    d = discover().get(name) or discover_studies().get(name)
    if d is None:
        raise KeyError(f"unknown chip project '{name}'")
    return d


def check_pdk(pdk: str | None) -> str | None:
    if pdk is not None and pdk not in PDKS:
        raise ValueError(f"unknown PDK '{pdk}' (known: {', '.join(PDKS)})")
    return pdk


def clean(x):
    """JSON-safe copy: NaN and infinities become None (browsers cannot parse them)."""
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, dict):
        return {str(k): clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [clean(v) for v in x]
    return x


# ---------------------------------------------------------------- loading

_LOADED: dict = {}


def load(name: str, pdk: str | None = None):
    """(project | None, issues as dicts). Cached for a few seconds: hashing the sources is the cost."""
    d = project_dir(name)
    key = (str(d), pdk)
    hit = _LOADED.get(key)
    if hit and time.time() - hit[0] < 5:
        return hit[1]
    if not HAVE_ICFLOW:
        out = (None, [{"severity": "warning", "code": "no-icflow", "where": "", "message": "icflow is not installed in this environment"}])
    else:
        project, issues = check_project(d, pdk)
        out = (project, [i.as_dict() for i in issues])
    _LOADED[key] = (time.time(), out)
    return out


def read_json(p: Path):
    try:
        data = json.loads(p.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def read_status(d: Path, pdk: str):
    data = read_json(d / "build" / pdk / "status.json")
    return data if data and data.get("schema") == "icflow.status/1" and isinstance(data.get("stages"), list) else None


def built_pdks(d: Path) -> list[str]:
    return [p for p in PDKS if (d / "build" / p / "status.json").is_file()]


def configured_pdk(d: Path) -> str | None:
    m = re.search(r"^pdk:\s*\n(?:[ \t]+.*\n|\s*\n)*?[ \t]+name:\s*['\"]?([\w]+)", (d / "chip.yaml").read_text(errors="replace"), re.M)
    return m.group(1) if m and m.group(1) in PDKS else None


# ---------------------------------------------------------------- the list

def _stage_summary(st: dict | None, stale: bool | None = None) -> dict:
    if st is None:
        return {"present": False}
    return {"present": True, "ok": bool(st["verdict"]["ok"]), "reasons": st["verdict"].get("reasons") or [],
            "until": st.get("until"), "requirements": st.get("requirements"), "stale": stale}


def list_projects(busy=lambda name: False, jobs=lambda name: []) -> list[dict]:
    out = []
    for name, d in discover().items():
        cfg = configured_pdk(d)
        builds = {p: _stage_summary(read_status(d, p)) for p in built_pdks(d)}
        out.append({"name": name, "kind": "chip", "root": d.parent.name, "description": _desc(d), "pdk": cfg, "builds": builds,
                    "has_readme": (d / "README.md").is_file(), "busy": busy(name), "jobs": jobs(name)})
    for name, d in discover_studies().items():
        t = d / "build" / "thermal" / "thermal.json"
        v = (read_json(t) or {}).get("verdict")
        out.append({"name": name, "kind": "study", "root": d.parent.name, "description": _first_line(d / "README.md") or "Thermal study", "pdk": None,
                    "builds": {}, "thermal": v, "has_readme": (d / "README.md").is_file(), "busy": busy(name), "jobs": jobs(name)})
    return out


def _first_line(p: Path) -> str:
    try:
        for ln in p.read_text(errors="replace").splitlines():
            if ln.strip() and not ln.startswith("#"):
                return ln.strip()[:160]
    except OSError:
        pass
    return ""


def _desc(d: Path) -> str:
    m = re.search(r"^description:\s*(.*(?:\n[ \t]+.*)*)", (d / "chip.yaml").read_text(errors="replace"), re.M)
    if not m:
        return ""
    return re.sub(r"\s+", " ", m.group(1)).strip().strip("'\"")


# ---------------------------------------------------------------- metrics tiles

def _num(x):
    return x if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def _g(v: float, nd: int = 4) -> str:
    return f"{v:.{nd}g}"


def _tile(tid, label, value=None, text=None, unit="", state="info", note="", source="", why=""):
    if value is None and text is None:
        return {"id": tid, "label": label, "value": None, "text": None, "unit": "", "state": "missing",
                "note": why or "not recorded in this build", "source": source}
    return {"id": tid, "label": label, "value": value, "text": text if text is not None else _g(value), "unit": unit,
            "state": state, "note": note, "source": source}


def metric_tiles(project, status: dict, raw_pnr: dict | None, ir_rows: dict | None) -> list[dict]:
    """Groups of tiles from the stages' metrics. A value that the build does not hold is a tile in state `missing`."""
    stages = {s["stage"]: s for s in status["stages"]}

    def get(stage, key):
        s = stages.get(stage)
        if s is None or s["status"] == "skipped":
            return None, f"stage {stage} not run"
        v = (s.get("metrics") or {}).get(key)
        return v, f"not recorded in the {stage} stage of this build"

    def num_tile(tid, label, stage, key, unit="", rule=None, fmt=None, note=""):
        v, why = get(stage, key)
        v = _num(v)
        if v is None:
            return _tile(tid, label, source=f"{stage}.{key}", why=why)
        state = "info" if rule is None else ("ok" if rule(v) else "bad")
        text = fmt(v) if fmt else _g(v)
        return _tile(tid, label, v, text, unit, state, note, f"{stage}.{key}")

    def corner(stage, key):
        s = stages.get(stage)
        c = ((s or {}).get("metrics") or {}).get(key)
        return f"worst in {c}" if isinstance(c, str) else ""

    zero = lambda v: v == 0  # noqa: E731
    nonneg = lambda v: v >= 0  # noqa: E731
    groups = []

    clk = []
    for c in (project.clocks if project else ()):
        clk.append(_tile(f"clock_{c.port}", f"Clock {c.port}", c.period_ns, f"{_g(c.period_ns)}", "ns", "info",
                         f"{_g(1000 / c.period_ns)} MHz target", "chip.yaml clocks"))
    if not clk:
        clk.append(_tile("clock", "Clock period", why="chip.yaml did not load, so the clock is not known", source="chip.yaml"))
    groups.append({"id": "timing", "title": "Timing", "tiles": clk + [
        num_tile("setup", "Setup slack", "sta", "setup_slack_ns", "ns", nonneg, note=corner("sta", "setup_slack_corner")),
        num_tile("hold", "Hold slack", "sta", "hold_slack_ns", "ns", nonneg, note=corner("sta", "hold_slack_corner")),
        num_tile("tns", "Setup TNS", "sta", "setup_tns_ns", "ns", lambda v: v >= 0),
        num_tile("slew", "Max slew violations", "sta", "max_slew_violations", "", zero, note=corner("sta", "max_slew_corner")),
        num_tile("cap", "Max capacitance violations", "sta", "max_cap_violations", "", zero, note=corner("sta", "max_cap_corner")),
    ]})
    fan, _ = get("sta", "max_fanout_violations")
    if _num(fan) is not None:
        groups[0]["tiles"].append(_tile("fanout", "Max fanout violations", fan, str(fan), "", "ok" if fan == 0 else "warn",
                                        "a guideline, does not block the verdict", "sta.max_fanout_violations"))

    # power integrity: the status when it holds the IR drop, else the report the flow left in runs/
    worst, _ = get("sta", "ir_drop_worst_fraction")
    limit, _ = get("sta", "ir_drop_limit_pct")
    net, _ = get("sta", "ir_drop_worst_net")
    src = "sta.ir_drop_worst_fraction"
    if _num(worst) is None and ir_rows:
        net, row = max(ir_rows.items(), key=lambda kv: kv[1].get("worst_drop_fraction") or 0)
        worst = row.get("worst_drop_fraction")
        limit = limit if _num(limit) is not None else (project.max_ir_drop_pct if project else None)
        src = "runs/*/irdrop.rpt"
    if _num(worst) is not None:
        pct = worst * 100
        ok = None if _num(limit) is None else pct <= limit
        ir = _tile("ir", "IR drop, worst net", pct, _g(pct, 3), "%", "info" if ok is None else "ok" if ok else "bad",
                   (f"net {net}, " if net else "") + (f"limit {_g(limit)} %" if _num(limit) is not None else "no limit known"), src)
    else:
        _, why = get("sta", "ir_drop_worst_fraction")
        ir = _tile("ir", "IR drop, worst net", source=src, why=why if "not run" in why else "not in this build (older than the IR drop report)")
    groups.append({"id": "power", "title": "Power", "tiles": [
        ir, num_tile("power", "Total power", "sta", "power_total_w", "W", fmt=lambda v: _g(v, 3))]})

    seq = raw_pnr.get("design__instance__count__class:sequential_cell") if raw_pnr else None
    groups.append({"id": "size", "title": "Size", "tiles": [
        num_tile("cells", "Cells after synthesis", "synth", "cell_count", fmt=lambda v: f"{int(v):,}"),
        num_tile("synth_area", "Synthesized area", "synth", "area_um2", "um²", fmt=lambda v: f"{v:,.0f}"),
        _tile("ffs", "Sequential cells", seq, f"{int(seq):,}" if _num(seq) is not None else None, "", "info",
              "flip-flops and latches in the placed design", "raw/pnr.metrics.json",
              why="raw/pnr.metrics.json is not in this build"),
        num_tile("die", "Die area", "pnr", "die_area_um2", "um²", fmt=lambda v: f"{v:,.0f}"),
        num_tile("util", "Utilisation", "pnr", "utilization", "%", fmt=lambda v: _g(v * 100, 3)),
        num_tile("inst", "Placed instances", "pnr", "instance_count", fmt=lambda v: f"{int(v):,}"),
        num_tile("gds", "GDS size", "gds", "gds_bytes", "bytes", fmt=lambda v: f"{int(v):,}"),
    ]})

    groups.append({"id": "signoff", "title": "Signoff", "tiles": [
        num_tile("drc", "DRC violations", "signoff", "drc_violations", "", zero),
        num_tile("magic", "Magic DRC", "signoff", "magic_drc_violations", "", zero),
        num_tile("klayout", "KLayout DRC", "signoff", "klayout_drc_violations", "", zero),
        num_tile("lvs", "LVS mismatches", "signoff", "lvs_mismatches", "", zero),
        num_tile("antenna", "Antenna violations", "signoff", "antenna_violations", "", zero),
        num_tile("xor", "Layout XOR differences", "signoff", "xor_differences", "", zero),
        num_tile("route_drc", "Route DRC errors", "pnr", "route_drc_errors", "", zero),
    ]})

    ver = []
    t = {}
    for sname in ("sim", "signoff"):
        for k, v in ((stages.get(sname) or {}).get("metrics", {}).get("tests") or {}).items():
            if isinstance(v, dict):
                t[k] = v
    if stages.get("sim", {}).get("status", "skipped") == "skipped":
        ver.append(_tile("tests", "Simulation tests passed", why="stage sim not run", source="sim.tests"))
    else:
        total = len(t)
        passed = sum(1 for v in t.values() if v.get("passed") is True)
        ver.append(_tile("tests", "Simulation tests passed", passed, f"{passed} of {total}", "",
                         "ok" if total and passed == total else "bad", "RTL and gate level" if any(
                             v.get("level") == "gate" for v in t.values()) else "RTL", "sim.tests, signoff.tests"))
    f = stages.get("formal")
    if f and f["status"] != "skipped":
        m = f["metrics"]
        ver.append(_tile("formal", "Formal tasks failed or open", (m.get("tasks_failed") or 0) + (m.get("tasks_unverified") or 0),
                         f"{(m.get('tasks_run') or 0) - (m.get('tasks_failed') or 0) - (m.get('tasks_unverified') or 0)} of {m.get('tasks_run')} proved",
                         "", "ok" if f["status"] == "pass" else "bad", "", "formal.tasks"))
    e = stages.get("equiv")
    if e and e["status"] != "skipped":
        m = e["metrics"]
        ver.append(_tile("equiv", "Equivalence mismatches", m.get("mismatches"), f"{m.get('mismatches')}", "",
                         "ok" if e["status"] == "pass" else "bad", f"{m.get('netlists_compared')} netlists compared", "equiv.mismatches"))
    fp = stages.get("fpga")
    if fp and fp["status"] != "skipped":
        m = fp["metrics"]
        if _num(m.get("fmax_mhz")) is not None:
            ver.append(_tile("fpga_fmax", "FPGA fmax", m["fmax_mhz"], _g(m["fmax_mhz"]), "MHz",
                             "ok" if m.get("timing_met") else "bad", f"target {_g(m.get('target_mhz'))} MHz" if m.get("target_mhz") else "", "fpga.fmax_mhz"))
        if _num(m.get("luts")) is not None:
            ver.append(_tile("fpga_luts", "FPGA LUTs", m["luts"], f"{m['luts']:,}", "",
                             "ok" if m.get("fits") else "bad", f"of {m['luts_available']:,}" if m.get("luts_available") else "", "fpga.luts"))
    sp = stages.get("spice")
    if sp and sp["status"] != "skipped" and _num(sp["metrics"].get("worst_error_pct")) is not None:
        v = sp["metrics"]["worst_error_pct"]
        ver.append(_tile("spice", "SPICE against STA, worst error", v, _g(v, 3), "%", "ok" if sp["status"] == "pass" else "bad",
                         f"{sp['metrics'].get('paths_simulated')} paths", "spice.worst_error_pct"))
    groups.append({"id": "verify", "title": "Verification", "tiles": ver})
    return groups


def corner_rows(status: dict, raw_sta: dict | None) -> tuple[list[dict], str]:
    """(rows, source): the per-corner table of the sta stage, or the one built from raw/sta.metrics.json, or []."""
    sta = next((s for s in status["stages"] if s["stage"] == "sta" and s["status"] != "skipped"), None)
    table = ((sta or {}).get("metrics") or {}).get("corners")
    src = "status.json sta.corners"
    if not isinstance(table, dict) and raw_sta and HAVE_ICFLOW:
        table, src = ic_metrics.corner_table(raw_sta), "raw/sta.metrics.json"
    if not isinstance(table, dict) or not table:
        return [], ""
    rows = [{"corner": c, "setup_slack_ns": v.get("setup_slack_ns"), "hold_slack_ns": v.get("hold_slack_ns"),
             "max_slew_violations": v.get("max_slew_violations"), "max_cap_violations": v.get("max_cap_violations"),
             "max_fanout_violations": v.get("max_fanout_violations")} for c, v in sorted(table.items()) if isinstance(v, dict)]
    return rows, src


def ir_table(status: dict, ir_rows: dict | None, limit) -> tuple[list[dict], str]:
    sta = next((s for s in status["stages"] if s["stage"] == "sta" and s["status"] != "skipped"), None)
    nets = ((sta or {}).get("metrics") or {}).get("ir_drop")
    src = "status.json sta.ir_drop"
    if not isinstance(nets, dict) and ir_rows:
        nets, src = ir_rows, "runs/*/irdrop.rpt"
    if not isinstance(nets, dict) or not nets:
        return [], ""
    rows = []
    for n, r in sorted(nets.items()):
        frac = r.get("worst_drop_fraction")
        rows.append({"net": n, "corner": r.get("corner"), "supply_v": r.get("supply_v"), "worst_drop_v": r.get("worst_drop_v"),
                     "average_drop_v": r.get("average_drop_v"), "worst_pct": None if frac is None else frac * 100,
                     "ok": r.get("ok") if isinstance(r.get("ok"), bool) else (None if frac is None or limit is None else frac * 100 <= limit)})
    return rows, src


def test_rows(status: dict) -> list[dict]:
    rows = []
    for sname, key in (("sim", "tests"), ("signoff", "tests"), ("formal", "tasks"), ("equiv", "netlists")):
        s = next((x for x in status["stages"] if x["stage"] == sname and x["status"] != "skipped"), None)
        for n, r in sorted((((s or {}).get("metrics") or {}).get(key) or {}).items()):
            if isinstance(r, dict):
                ok = r.get("passed")
                rows.append({"name": n, "stage": sname, "kind": {"tests": "simulation", "tasks": "formal", "netlists": "equivalence"}[key],
                             "level": r.get("level") or r.get("mode") or "", "ok": ok if isinstance(ok, bool) else None,
                             "message": str(r.get("message") or r.get("status") or "")[:200]})
    return rows


# ---------------------------------------------------------------- the overview of one project

def stage_rows(names, status: dict | None) -> list[dict]:
    by = {s["stage"]: s for s in (status or {}).get("stages", [])}
    out = []
    for n in names:
        s = by.get(n)
        out.append({"stage": n, "help": STAGE_HELP.get(n, ""),
                    "status": s["status"] if s else "none", "carried": bool(s and s.get("carried")),
                    "wall_s": s.get("wall_s") if s else None, "messages": [m for m in (s["messages"] if s else []) if m][:6]})
    return out


def default_pdk(name: str) -> str:
    """The PDK shown first: chip.yaml's own when it has a build, else the first built one, else chip.yaml's."""
    d = project_dir(name)
    if not (d / "chip.yaml").is_file():
        return STUDY
    cfg, built = configured_pdk(d), built_pdks(d)
    return cfg if cfg in built else built[0] if built else cfg or PDKS[0]


def overview(name: str, pdk: str | None = None) -> dict:
    d = project_dir(name)
    if not (d / "chip.yaml").is_file():
        return {"name": name, "kind": "study", "pdk": STUDY, "pdks": [], "built": [], "readme": (d / "README.md").is_file(),
                "description": _first_line(d / "README.md") or "Thermal study", "root": d.parent.name, "stage_names": [], "icflow": HAVE_ICFLOW}
    cfg, built = configured_pdk(d), built_pdks(d)
    pdk = check_pdk(pdk) or default_pdk(name)
    project, issues = load(name, pdk)
    statuses = {p: read_status(d, p) for p in PDKS}
    names = list(active_stages(project)) if project else sorted({s["stage"] for st in statuses.values() if st for s in st["stages"]},
                                                              key=lambda n: ALL_STAGE_NAMES.index(n) if n in ALL_STAGE_NAMES else 99)
    pipeline = {}
    for p in PDKS:
        st = statuses[p]
        stale = None
        if st and HAVE_ICFLOW:
            pr, _ = load(name, p)
            stale = pr is not None and st.get("project_hash") != ic_status.project_hash(pr)
        pipeline[p] = {**_stage_summary(st, stale), "stages": stage_rows(names, st)}
    st = statuses[pdk]
    build = d / "build" / pdk
    out = {"name": name, "pdk": pdk, "pdks": list(PDKS), "built": built_pdks(d), "configured_pdk": cfg, "stage_names": names,
           "description": _desc(d), "top": project.top if project else None, "root": d.parent.name,
           "load_issues": issues, "pipeline": pipeline, "status": None, "trace": None,
           "readme": (d / "README.md").is_file(), "report": (build / "REPORT.md").is_file(),
           "icflow": HAVE_ICFLOW, "project": project_card(project) if project else None}
    if st:
        raw_pnr, raw_sta = read_json(build / "raw" / "pnr.metrics.json"), read_json(build / "raw" / "sta.metrics.json")
        ir_rows = None
        if HAVE_ICFLOW:
            try:
                ir_rows = ic_irdrop.read_run(ic_librelane.run_dir(build)) or None
            except OSError:
                ir_rows = None
        limit = next((s["metrics"].get("ir_drop_limit_pct") for s in st["stages"] if s["stage"] == "sta"), None)
        if limit is None and project:
            limit = project.max_ir_drop_pct
        corners, csrc = corner_rows(st, raw_sta)
        irs, isrc = ir_table(st, ir_rows, limit)
        groups = metric_tiles(project, st, raw_pnr, ir_rows)
        bad = [t["label"] for g in groups for t in g["tiles"] if t["state"] == "bad"]
        out["status"] = {"verdict": st["verdict"], "attention": bad if st["verdict"]["ok"] else [], "until": st.get("until"), "requirements": st.get("requirements"),
                         "stale": pipeline[pdk]["stale"], "groups": groups,
                         "corners": corners, "corners_source": csrc, "ir_drop": irs, "ir_limit_pct": limit, "ir_source": isrc,
                         "tests": test_rows(st), "mtime": (build / "status.json").stat().st_mtime,
                         "manifest": read_json(build / "out" / "manifest.json") and _manifest(read_json(build / "out" / "manifest.json"))}
    out["trace"] = trace_view(project, st)
    return clean(out)


def project_card(p) -> dict:
    return {"clocks": [{"port": c.port, "period_ns": c.period_ns} for c in p.clocks], "pdk": p.pdk.name,
            "cell_library": p.pdk.cell_library, "target": p.target.profile if p.target else None,
            "die": {"utilization": p.die.utilization, "width_um": p.die.width_um, "height_um": p.die.height_um},
            "max_ir_drop_pct": p.max_ir_drop_pct}


def _manifest(m: dict) -> dict:
    return {"image": m.get("image"), "tool_versions": m.get("tool_versions") or {}, "cell_library": m.get("cell_library"),
            "files": {k: v.get("bytes") for k, v in (m.get("files") or {}).items() if isinstance(v, dict)}}


def trace_view(project, status: dict | None) -> dict | None:
    """The matrix `icflow trace` prints: the stored results when they belong to this project as it is now, else none."""
    if not (HAVE_ICFLOW and project):
        return None
    cur = ic_engine.current_status(project)
    results = {s["stage"]: s["metrics"] for s in cur["stages"] if s["status"] != "skipped"}
    t = ic_trace(project, results)
    return {"note": cur.get("note"), "rows": t["rows"], "total": t["total"], "covered": t["covered"], "failing": t["failing"],
            "unverified": t["unverified"], "unverified_must": t["unverified_must"], "limits": t["limits"]}


# ---------------------------------------------------------------- report, sources, files

def report_text(name: str, pdk: str) -> str | None:
    p = project_dir(name) / "build" / check_pdk(pdk) / "REPORT.md"
    return p.read_text(errors="replace") if p.is_file() else None


def sources(name: str) -> dict:
    d = project_dir(name)
    project, _ = load(name, None) if (d / "chip.yaml").is_file() else (None, [])
    groups: list[tuple[str, list[str]]] = [("Configuration", [f for f in ("chip.yaml", "requirements.yaml", "thermal.yaml", "study.yaml", "README.md") if (d / f).is_file()])]
    if not (d / "chip.yaml").is_file():
        pass
    elif project:
        benches = sorted({project.bench_files.get(t.name, t.bench) for t in project.tests})
        extra = sorted({f for fs in project.extra_files.values() for f in fs})
        groups += [("RTL", list(project.source_files)), ("Benches", benches + extra), ("Formal and constraints", list(project.aux_files)),
                   ("Data", list(project.data_files))]
    else:
        groups += [("RTL", sorted(str(p.relative_to(d)) for p in d.glob("rtl/**/*") if p.is_file()))]
    seen, out = set(), []
    for title, files in groups:
        rows = []
        for f in files:
            if f in seen:
                continue
            seen.add(f)
            p = (d / f).resolve()
            if p.is_relative_to(d) and p.is_file():
                rows.append({"path": f, "bytes": p.stat().st_size, "shown": _is_text(p) and p.stat().st_size <= MAX_SOURCE_BYTES})
        if rows:
            out.append({"title": title, "files": rows})
    return {"groups": out}


def _is_text(p: Path) -> bool:
    try:
        with open(p, "rb") as fh:
            return b"\0" not in fh.read(2048)
    except OSError:
        return False


def read_source(name: str, rel: str) -> tuple[str, str]:
    """(path, text) of a file the sources list shows. Anything else is refused: no `..`, no build folder, no file that
    the list does not name."""
    d = project_dir(name)
    if not rel or "\0" in rel or rel.startswith("/") or ".." in Path(rel).parts:
        raise PermissionError("not allowed")
    allowed = {f["path"] for g in sources(name)["groups"] for f in g["files"] if f["shown"]}
    if rel not in allowed:
        raise PermissionError("not allowed")
    p = (d / rel).resolve()
    if not p.is_relative_to(d) or not p.is_file():
        raise PermissionError("not allowed")
    return rel, p.read_text(errors="replace")


def readme(name: str) -> str | None:
    p = project_dir(name) / "README.md"
    return p.read_text(errors="replace")[:MAX_SOURCE_BYTES] if p.is_file() else None


# ---------------------------------------------------------------- the layout image

_DOCKER: tuple[float, dict] | None = None


def docker_state(force: bool = False) -> dict:
    """{ok, reason}: docker is on the PATH, answers, and has the pinned tool image. Cached for 20 s."""
    global _DOCKER
    if _DOCKER and not force and time.time() - _DOCKER[0] < 20:
        return _DOCKER[1]
    if not shutil.which("docker"):
        st = {"ok": False, "reason": "docker is not installed"}
    else:
        try:
            p = subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True, text=True, timeout=10)
            st = {"ok": True, "reason": ""} if p.returncode == 0 else {
                "ok": False, "reason": "docker is running but the tool image is missing or docker is not reachable "
                                       f"(docker pull {IMAGE})"}
        except (OSError, subprocess.TimeoutExpired) as e:
            st = {"ok": False, "reason": f"docker did not answer: {type(e).__name__}"}
    _DOCKER = (time.time(), st)
    return st


# ---------------------------------------------------------------- background jobs

class Job:
    def __init__(self, name: str, pdk: str, kind: str, until: str | None, argv: list[str], log: Path):
        self.name, self.pdk, self.kind, self.until, self.argv, self.log = name, pdk, kind, until, argv, log
        self.id = f"{int(time.time() * 1000):x}"
        self.started = time.time()
        self.ended: float | None = None
        self.code: int | None = None
        self.proc = None

    @property
    def status(self) -> str:
        return "running" if self.ended is None else "passed" if self.code == 0 else "failed"

    def command(self) -> str:
        """The command as one would type it (icflow ..., paths relative to the repository), not the interpreter line."""
        shown = []
        for a in self.argv[3:]:
            try:
                shown.append(str(Path(a).relative_to(ROOT)) if a.startswith("/") else a)
            except ValueError:
                shown.append(a)
        return " ".join(["icflow", *shown])

    def as_dict(self, offset: int = 0) -> dict:
        data, nxt = b"", offset
        try:
            size = self.log.stat().st_size
            if offset > size:
                offset = 0
            with open(self.log, "rb") as fh:
                fh.seek(offset)
                data = fh.read(LOG_CHUNK)
            nxt = offset + len(data)
        except OSError:
            pass
        return {"id": self.id, "project": self.name, "pdk": self.pdk, "kind": self.kind, "until": self.until, "status": self.status,
                "code": self.code, "started": self.started, "ended": self.ended, "command": self.command(), "log": data.decode(errors="replace"), "offset": nxt, "reset": offset == 0}


JOBS: dict[tuple[str, str], Job] = {}
JOBS_LOCK = threading.Lock()
KINDS = ("check", "build", "thermal")
# The thermal stage's command line is decided by the icflow side; this is the one place that names it.
THERMAL_ARGS = ("thermal",)


STUDY = "study"        # the "PDK" key of a standalone package study (a folder with thermal.yaml and no chip.yaml)


def job_argv(d: Path, kind: str, pdk: str, until: str | None) -> list[str]:
    target = study_file(d) if pdk == STUDY else None
    argv = [sys.executable, "-m", "icflow.cli", *(THERMAL_ARGS if kind == "thermal" else (kind,)), str(target or d)]
    if pdk != STUDY:
        argv += ["--pdk", pdk]
    if kind == "build" and until:
        argv += ["--until", until]
    return argv


def start_job(name: str, kind: str, pdk: str, until: str | None = None, on_exit=None) -> Job:
    """Start `icflow check` or `icflow build` in the background. One running job per project and PDK."""
    d = project_dir(name)
    if kind not in KINDS:
        raise ValueError(f"unknown job '{kind}' (use check or build)")
    if pdk != STUDY:
        check_pdk(pdk)
    if pdk is None:
        raise ValueError("a PDK is required")
    if kind != "thermal" and (d / "chip.yaml").is_file() is False:
        raise ValueError("this folder is a thermal study: only the thermal analysis can run")
    if until is not None and until not in ALL_STAGE_NAMES:
        raise ValueError(f"unknown stage '{until}' (stages: {', '.join(ALL_STAGE_NAMES)})")
    key = (name, pdk)
    with JOBS_LOCK:
        cur = JOBS.get(key)
        if cur and cur.status == "running":
            raise RuntimeError(f"a {cur.kind} job is already running for {name} on {pdk}")
        log = CACHE / "jobs" / f"{name}-{pdk}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        job = Job(name, pdk, kind, until if kind == "build" else None, job_argv(d, kind, pdk, until), log)
        fh = open(log, "wb")
        try:
            job.proc = subprocess.Popen(job.argv, cwd=ROOT, stdout=fh, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                        env={**os.environ, "PYTHONUNBUFFERED": "1"})
        except OSError as e:
            fh.close()
            raise RuntimeError(f"cannot start icflow: {e}") from e
        JOBS[key] = job

    def wait():
        code = job.proc.wait()
        fh.close()
        job.code, job.ended = code, time.time()
        _LOADED.clear()
        if on_exit:
            on_exit(job)

    threading.Thread(target=wait, daemon=True).start()
    return job


def job_for(name: str, pdk: str, offset: int = 0) -> dict | None:
    project_dir(name)
    if pdk != STUDY:
        check_pdk(pdk)
    job = JOBS.get((name, pdk))
    if job:
        return job.as_dict(offset)
    log = CACHE / "jobs" / f"{name}-{pdk}.log"
    if log.is_file():
        return {"id": None, "project": name, "pdk": pdk, "kind": None, "status": "earlier", "code": None, "started": log.stat().st_mtime,
                "ended": log.stat().st_mtime, "command": "", "until": None, "offset": min(log.stat().st_size, LOG_CHUNK),
                "log": log.read_bytes()[-LOG_CHUNK:].decode(errors="replace"), "reset": True}
    return None


def running_jobs(name: str) -> list[dict]:
    return [{"pdk": j.pdk, "kind": j.kind} for (n, _), j in JOBS.items() if n == name and j.status == "running"]
