"""The one place that names the tool container, the PDKs and the step boundaries of the flow.

Everything here belongs to ONE image: when the image changes, re-measure the PDK paths, the step ids and the
metric keys (tools/librelane.py) and change this file in the same commit.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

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
CHECK_HEADER_MOUNT = "/icflow"          # read-only: icflow's own data/ folder (icflow_check.vh), on every bench's include path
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
    default_slow_corner: str               # the slowest corner of the PDK's own STA_CORNERS (a profile may use others)
    sdf_model_cuts: tuple[str, ...] = ()   # regexes whose matches are cut out of the timing models for Icarus (below)
    sdf_cut_files: tuple[str, ...] = ()    # the model files the cuts apply to (the others are used as the PDK ships them)
    layers_rc: Mapping[str, Mapping[str, Mapping[str, float]]] = field(default_factory=dict)   # LibreLane LAYERS_RC (below)
    cts_buffer_distance_um: float | None = None   # CTS_DISTANCE_BETWEEN_BUFFERS (below); None: the tool's own choice
    cts_clk_buffers: tuple[str, ...] | None = None   # CTS_CLK_BUFFERS (below); None: the PDK's own list
    repair_with_profile: bool = True       # the repair settings below also apply when a profile brings its own libraries
    repair_margin_pct: int | None = None   # DESIGN_REPAIR_MAX_SLEW_PCT and _CAP_PCT (below); None: LibreLane's 20
    default_fast_corner: str = ""          # the fastest corner of the PDK's own STA_CORNERS: hold is repaired there too; "": slow corner only


# The PDK to default-library mapping is the one of the image's `sak-pdk` script
# (/foss/tools/sak/sak-pdk-script.sh): sky130A -> sky130_fd_sc_hd, gf180mcuD -> gf180mcu_fd_sc_mcu7t5v0.
# Sim defines were found by running a gate-level simulation of the counter on each PDK: both models need FUNCTIONAL
# (gf180 does not compile without it: iverilog does not support its timing `ifnone` paths); sky130 also takes an
# empty UNIT_DELAY.
#
# SDF simulation (`timing: sdf`) compiles the same models WITHOUT those defines (their specify blocks carry the timing).
# sky130 compiles as it is. The gf180 model has `ifnone` paths with an edge (`ifnone (posedge A => (S:A)) = ...`) in
# the cells addf, addh, mux4, xor3, xnor3 and the scan flip-flops; Icarus stops with "sorry: ifnone with an edge-sensitive
# path is not supported". `sdf_model_cuts` removes exactly those statements from a copy of the model (tools/sdf.py);
# the conditional paths of the same cells stay, and the cut paths are the ones the SDF cannot address either.
# The corner names are LibreLane's `<rc>_<process>_<temperature>_<voltage>`; both exist in the run's `final/sdf/`.
_EDGE_IFNONE = r"ifnone\s*(?://[^\n]*\n\s*)*\(\s*(?:posedge|negedge)[^;]*;"
#
# Repair settings (`make_config`). Measured on the rv32i_core example (about 1050 flip-flops), see docs/chip-flow.md,
# "Why max-slew and max-cap violations appeared":
# - `layers_rc`: the wire capacitance per um that the resizer assumes while it repairs (estimate_parasitics on the
#   placement, one layer's `set_wire_rc`) was 0.078 fF/um on sky130A (tech LEF, met2: `layer_values_after.rpt` of the
#   DumpRCValues step) against the extracted 0.188 fF/um: the sum of the `Wire capacitance` of `report_net` with the
#   nominal SPEF over the 400 longest nets (at least 100 um) divided by their routed length (`wire_lengths.csv`).
#   min / max RC: 0.167 / 0.208. A second design (uart_tx, 33 nets of at least 30 um) gave 0.158 / 0.142 / 0.174: the
#   same order, a little lower. gf180mcuD ships a fit (0.135 to 0.151 fF/um on Metal2 to Metal4); extracted: nominal
#   0.178, min 0.158, max 0.203. The tables below put the extracted value on the layers the estimate uses
#   (SIGNAL_WIRE_RC_LAYERS: met2 on sky130A; Metal2 Metal3 Metal4 on gf180mcuD), keyed by the corner's RC prefix; the
#   resistance is the one the PDK already has. Units: kohm and pF per um, those of the liberty files.
# - `cts_buffer_distance_um`: with the tool's own choice the clock root net of rv32i_core on sky130A had 0.316 pF (limit
#   0.2 pF, 16 clkbuf_16 loads); at 100 um the clock tree had 5 buffers instead of 3 on the path and no clock net above 0.2.
# - `repair_margin_pct`: DESIGN_REPAIR_MAX_SLEW_PCT / DESIGN_REPAIR_MAX_CAP_PCT, the share of the slew and capacitance
#   limit the resizer keeps free (LibreLane's default is 20). sky130A, rv32i_core, with the settings above: 20 left one net
#   at 0.879 ns (limit 0.75, 4 pins, `nor2b_1` driver) in max_ss_100C_1v60, 30 left none. rv32i_pipe at 22 ns: 30 left 4 to 9
#   nets, 50 left 6 (the slew budget at 50 is 0.246 ns = 2.3 x driver resistance x repeater capacitance of a single-size
#   `a222oi_1`, so the resizer gives up on those nets: RSZ-0170), 40 left none; nets routed twice as long as globally
#   routed (0.0626 pF extracted, 0.0251 pF estimated) remain a risk that no margin removes. gf180mcuD, rv32i_core at 50 ns:
#   20 left no violation (setup slack +3.60 ns), 30 left one clock net above 0.2 pF and setup slack -3.58 ns; so it keeps
#   the default. The values are the ones tried, not fitted optima, and the target is the stated limit, not a margin on it.
# - `cts_clk_buffers` (gf180mcuD only): the PDK lists clkbuf_2, _4 and _8 and the tool picked clkbuf_8 as sink buffer
#   (input 0.0113 pF). In rv32i_core one intermediate clock net had eight of them over 576 um: 0.2165 pF (limit 0.2),
#   the only violation left of the slow-corner repair and the extracted wire above. Without clkbuf_8 the tool built the
#   tree from clkbuf_2 and _4 (root clkbuf_16, the PDK's `CTS_ROOT_BUFFER`) and no net was above 0.2 pF.
# - `repair_with_profile` (False on gf180mcuD): the Tiny Tapeout profile runs gf180mcuD with 3.3 V libraries. With the
#   settings above OpenROAD aborts there: `RSZ_CORNERS` = `max_ss_125C_3v00` or all corners, with any `LAYERS_RC` above the
#   PDK's own, stops `repair_design` (`OpenROAD.RepairDesignPostGPL`); with a repair in `nom_tt_025C_3v30` and our
#   `LAYERS_RC` it stops `OpenROAD.CTS`; both with `Assertion '__n < this->size()' failed` in `sta::Table::findValueOrder2`
#   (called from `GateTableModel::gateDelay`). The PDK's own `LAYERS_RC` verbatim does not stop it, 1.2 times its
#   capacitance does (tt_counter example). So icflow adds none of these settings there and the profile's flow runs as
#   before; the slew and capacitance gates still look at every corner.
# - `default_fast_corner` (sky130A only): `RSZ_CORNERS` also holds `min_ff`. With the slow corner alone the hold repair after
#   the clock tree said "No hold violations" and rv32i_pipe kept 9 paths at -0.043 ns in `min_ff` (flop to flop, capture
#   clock later than launch clock); with both corners: 72 endpoints, 69 hold buffers, hold +0.09 ns. The order of the
#   corners in the resizer is a Tcl hash order that the config cannot set, and the slew repair with two corners is not
#   the one of the slow corner alone: on gf180mcuD (`max_ss_125C_4v50`, `min_ff_n40C_5v50`) `uart_tx` kept 5 slew
#   violations (4.06 ns against 3.0) that the slow corner alone repairs. So gf180mcuD keeps the slow corner only.
_SKY130_MET2_RES = 8.928571e-04            # tech LEF, met2, kohm/um (DumpRCValues step, layer_values_after.rpt)
_GF180_RES = {"Metal2": 3.85861e-04, "Metal3": 2.06673e-04, "Metal4": 1.68609e-04}   # the PDK's LAYERS_RC (config.tcl)
PDKS: dict[str, PdkInfo] = {
    "sky130A": PdkInfo(
        "sky130A", "sky130_fd_sc_hd", "/foss/pdks/sky130A/libs.ref/sky130_fd_sc_hd/verilog",
        ("sky130_fd_sc_hd.v", "primitives.v"), ("FUNCTIONAL", "UNIT_DELAY="), "max_ss_100C_1v60",
        layers_rc={rc: {"met2": {"res": _SKY130_MET2_RES, "cap": cap}}
                   for rc, cap in (("nom_*", 1.88e-4), ("min_*", 1.67e-4), ("max_*", 2.08e-4))},
        cts_buffer_distance_um=100.0, repair_margin_pct=40, default_fast_corner="min_ff_n40C_1v95"),
    "gf180mcuD": PdkInfo(
        "gf180mcuD", "gf180mcu_fd_sc_mcu7t5v0", "/foss/pdks/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/verilog",
        ("gf180mcu_fd_sc_mcu7t5v0.v", "primitives.v"), ("FUNCTIONAL",), "max_ss_125C_4v50",
        (_EDGE_IFNONE,), ("gf180mcu_fd_sc_mcu7t5v0.v",),
        layers_rc={rc: {layer: {"res": res, "cap": cap} for layer, res in _GF180_RES.items()}
                   for rc, cap in (("nom_*", 1.78e-4), ("min_*", 1.58e-4), ("max_*", 2.03e-4))},
        cts_buffer_distance_um=100.0,
        cts_clk_buffers=("gf180mcu_fd_sc_mcu7t5v0__clkbuf_2", "gf180mcu_fd_sc_mcu7t5v0__clkbuf_4"),
        repair_with_profile=False),
}


def _corner_parts(name: str) -> tuple[str, str]:
    """(RC corner, process corner) of a LibreLane corner name `<rc>_<process>_<temperature>_<voltage>`."""
    parts = name.split("_")
    if len(parts) < 4 or parts[0] not in ("min", "nom", "max") or parts[1] not in ("tt", "ss", "ff"):
        raise ValueError(f"'{name}' is not a corner name of the form <min|nom|max>_<tt|ss|ff>_<temperature>_<voltage>")
    return parts[0], parts[1]


def slowest_corner(names: Iterable[str]) -> str:
    """The slowest of the corners a run analysed: maximum wire RC, slow process. Found by name, so it holds for any
    PDK and for a profile that changes the voltage (a run has one such corner)."""
    found = sorted(n for n in names if _corner_parts(n) == ("max", "ss"))
    if not found:
        raise ValueError(f"no max_ss corner among: {', '.join(names)}")
    return found[0]


def fastest_corner(names: Iterable[str]) -> str:
    """The fastest of the corners a run analysed: minimum wire RC, fast process."""
    found = sorted(n for n in names if _corner_parts(n) == ("min", "ff"))
    if not found:
        raise ValueError(f"no min_ff corner among: {', '.join(names)}")
    return found[0]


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
