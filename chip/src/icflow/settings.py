"""The one place that names the tool container, the PDKs and the step boundaries of the flow.

Everything here belongs to ONE image: when the image changes, re-measure the PDK paths, the step ids and the
metric keys (tools/librelane.py) and change this file in the same commit.
"""

from __future__ import annotations

from dataclasses import dataclass

TOOL_IMAGE = "hpretl/iic-osic-tools"
# Verified by running: yosys 0.71, LibreLane v3.1.0.dev6, iverilog 14.0, verilator 5.054, klayout 0.30.14.
TOOL_IMAGE_DIGEST = "sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380"
IMAGE_DISK_GB = 16.7

# Seconds one tool call may take (a stage can pass less).
DEFAULT_TIMEOUT_S = 3600
SIM_COMPILE_TIMEOUT_S = 300
SIM_RUN_TIMEOUT_S = 600

# Mount points inside the container. The project is read-only; `build/<pdk>/` is the only place tools write.
PROJECT_MOUNT = "/project"
# The parent of the project folder, mounted read-only (next to the project mount) only when the project uses a file
# of a sibling project folder. `../shared/x.v` is then `/workspace/shared/x.v`.
WORKSPACE_MOUNT = "/workspace"
BUILD_MOUNT = "/work"

# Where LibreLane writes inside `build/<pdk>/`, and the run tag all slices of one build share.
RUN_TAG = "icflow"
RUNS_DIR = "runs"


def image_ref() -> str:
    return f"{TOOL_IMAGE}@{TOOL_IMAGE_DIGEST}"


def pull_command() -> str:
    return f"docker pull {image_ref()}"


@dataclass(frozen=True)
class PdkInfo:
    name: str
    cell_library: str                      # default standard cell library
    models_dir: str                        # Verilog models of the cells, in the container
    model_files: tuple[str, ...]           # compiled after the netlist in a gate-level simulation
    sim_defines: tuple[str, ...]           # iverilog -D arguments the models need (measured: see below)


# The PDK to default-library mapping is the one of the image's `sak-pdk` script
# (/foss/tools/sak/sak-pdk-script.sh): sky130A -> sky130_fd_sc_hd, gf180mcuD -> gf180mcu_fd_sc_mcu7t5v0.
# Sim defines were found by running a gate-level simulation of the counter on each PDK: both models need FUNCTIONAL
# (gf180 does not compile without it: iverilog does not support its timing `ifnone` paths); sky130 also takes an
# empty UNIT_DELAY.
PDKS: dict[str, PdkInfo] = {
    "sky130A": PdkInfo(
        "sky130A", "sky130_fd_sc_hd", "/foss/pdks/sky130A/libs.ref/sky130_fd_sc_hd/verilog",
        ("sky130_fd_sc_hd.v", "primitives.v"), ("FUNCTIONAL", "UNIT_DELAY=")),
    "gf180mcuD": PdkInfo(
        "gf180mcuD", "gf180mcu_fd_sc_mcu7t5v0", "/foss/pdks/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/verilog",
        ("gf180mcu_fd_sc_mcu7t5v0.v", "primitives.v"), ("FUNCTIONAL",)),
}


@dataclass(frozen=True)
class Slice:
    """One `librelane` call: steps from `first` (None: the start of the flow) to `last` (None: the end), both
    inclusive step ids of the Classic flow of this LibreLane version."""
    stage: str
    first: str | None
    last: str | None


# One slice per tool stage, in order. The ids are the `Running '<id>'` names of the flow log. Slices run on one run
# tag: each starts from the state the previous one left.
SLICES: tuple[Slice, ...] = (
    Slice("synth", None, "Checker.NetlistAssignStatements"),
    Slice("pnr", "OpenROAD.CheckSDCFiles", "OpenROAD.RCX"),
    Slice("sta", "OpenROAD.STAPostPNR", "OpenROAD.IRDropReport"),
    Slice("signoff", "Magic.StreamOut", None),
)
