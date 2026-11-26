"""The `tinytapeout` target profile: a project hardened to the format a Tiny Tapeout shuttle expects, and the
deterministic part of the Tiny Tapeout precheck.

Sources (vendored data, see `data/SOURCE.md`): tt-support-tools (project.py, project_info.py, tech.py, precheck/),
ttsky-verilog-template (src/config.json, info.yaml), tinytapeout_www (specs/clock). What the result means: the
project meets the Tiny Tapeout format and passes icflow's re-implementation of the checks listed in
docs/chip-flow.md. It is not "accepted by Tiny Tapeout": their CI builds with LibreLane 3.0.14 and runs the full
precheck, and the real submission goes through their GitHub action.
"""

from __future__ import annotations

from ...core.profiles import Profile
from .config import config
from .outputs import write_outputs
from .ports import check_ports
from .rules import check
from .signoff import check_signoff

PROFILE = Profile(
    "tinytapeout", "Tiny Tapeout shuttle submission (fixed ports, die, pins; precheck items)",
    options=("tiles", "info", "pinout"), check=check, fixes_die=True, config=config,
    stage_checks={"synth": check_ports, "signoff": check_signoff},
    outputs=write_outputs,
)
