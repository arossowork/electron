"""The port contract of a Tiny Tapeout top module, read from the Yosys JSON header LibreLane writes in the synthesis
slice (step `Yosys.JsonHeader`: the design after `hierarchy -top` and `proc`, the same view
`tt-support-tools/project.py:147-215 check_ports` reads with `write_json`)."""

from __future__ import annotations

import json
from pathlib import Path

from ...core.model import Project, Target
from ...core.profiles import CheckResult
from ...tools import librelane
from . import tech as tt

POWER_NAMES = ("VPWR", "VDPWR", "VGND")


def header_path(project: Project, build_dir: Path) -> Path:
    state = librelane.last_state(build_dir) or {}
    ref = state.get("json_h")
    if isinstance(ref, str):
        p = build_dir / ref.removeprefix("/work/")
        if p.is_file():
            return p
    hits = sorted(librelane.run_dir(build_dir).glob(f"*-yosys-jsonheader/{project.top}.h.json"))
    if not hits:
        raise FileNotFoundError(f"no Yosys JSON header for '{project.top}' in {librelane.run_dir(build_dir)}")
    return hits[-1]


def port_problems(ports: dict) -> list[str]:
    """What differs between the ports of the module (Yosys JSON `ports`: name -> {direction, bits}) and the
    contract: missing, wrong direction, wrong width, extra (check_ports: the same four failures)."""
    out: list[str] = []
    seen = dict(ports)
    for direction, name, width in tt.PORTS:
        p = seen.pop(name, None)
        if p is None:
            out.append(f"port '{name}' is missing (needs {direction} [{width - 1}:0])" if width > 1
                       else f"port '{name}' is missing (needs {direction})")
            continue
        if p.get("direction") != direction:
            out.append(f"port '{name}' is {p.get('direction')}, must be {direction}")
        if len(p.get("bits", [])) != width:
            out.append(f"port '{name}' is {len(p.get('bits', []))} bit wide, must be {width}")
    for name in sorted(seen):
        why = " (power ports are added by the flow, do not declare them in the RTL)" if name in POWER_NAMES else ""
        out.append(f"extra port '{name}'{why}")
    return out


def check_ports(project: Project, target: Target, build_dir: Path) -> list[CheckResult]:
    data = json.loads(header_path(project, build_dir).read_text())
    module = data["modules"].get(project.top)
    if module is None:
        return [CheckResult("top-ports", False, f"module '{project.top}' is not in the synthesized design")]
    problems = port_problems(module["ports"])
    if problems:
        return [CheckResult("top-ports", False, "; ".join(problems))]
    return [CheckResult("top-ports", True, "8 ports match the Tiny Tapeout contract (ui_in, uo_out, uio_in, uio_out, "
                        "uio_oe, ena, clk, rst_n)")]
