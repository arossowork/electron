"""Per-PDK data of the Tiny Tapeout profile: the vendored files and the constants of `tt-support-tools`.

Every constant cites its source as `<file>:<line>` in the repositories named in `data/SOURCE.md` (tt-support-tools at
commit 21568ef7dc77). Layer numbers come from the PDK's KLayout layer properties (`libs.tech/klayout/tech/*.lyp` in
the tool image), the file `precheck/precheck.py` reads with `load_layers`; each was read from the pinned image.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from decimal import Decimal
from functools import cache
from pathlib import Path

import yaml

DATA = Path(__file__).parent / "data"
MOUNT = "/profile/tinytapeout"          # where the PDK data folder is mounted (read-only) in the tool container

# The shape of the ports: tt-support-tools/project.py:196-205 (the digital, non-micro, non-analog branch).
PORTS: tuple[tuple[str, str, int], ...] = (
    ("input", "clk", 1), ("input", "ena", 1), ("input", "rst_n", 1), ("input", "ui_in", 8),
    ("input", "uio_in", 8), ("output", "uio_oe", 8), ("output", "uio_out", 8), ("output", "uo_out", 8),
)
TOP_PREFIX = "tt_um_"                   # tt-support-tools/project_info.py:177, "Top module must start with 'tt_um_'"
CLOCK_PORT = "clk"                      # the port the template config clocks: src/config.json "CLOCK_PORT": "clk"
# tinytapeout_www/content/specs/clock/_index.md:17 "maximum input frequency of 66 MHz ... around 66 MHz"
CLOCK_MAX_HZ = 66_000_000
# tt-support-tools/precheck/precheck.py:310 INVALID_CELL_NAME_CHAR
CELL_NAME_BAD_CHAR = r"[^A-Za-z0-9_$-]"
# tt-support-tools/precheck/pin_check.py:389-399 (a power port may be at most 10 um from the top and bottom edge)
POWER_PIN_MAX_EDGE_DISTANCE_NM = 10_000
# The yaml_version of info.yaml: tt-support-tools/project_info.py:9 YAML_VERSION = 6
INFO_YAML_VERSION = 6
# tt-support-tools/project_info.py:7 MICRO_TILE_SIZE: a different port list, different forbidden layers; not supported.
MICRO_TILE = "micro"


@dataclass(frozen=True)
class Tech:
    pdk: str
    def_suffix: str                         # tech.py:74 (sky130A "pg"), :252 (gf180mcuD "pgvdd")
    top_metal: str                          # tech.py:81, :259: project_top_metal_layer = RT_MAX_LAYER = power pin layer
    power_pin_min_width_nm: int             # precheck/tech_data.py:235 power_pins_min_width
    pin_gds_layer: dict[str, tuple[int, int]]   # LEF layer -> GDS pin layer: tech_data.py:180-206 valid_lef_port_layers
    forbidden: dict[str, tuple[int, int]]   # tech_data.py:208-228 forbidden_layers: name -> (layer, datatype)
    config: dict = field(default_factory=dict)  # tech.py:82 (sky130A: none), :260-290 (gf180mcuD)


TECHS: dict[str, Tech] = {
    "sky130A": Tech(
        "sky130A", "pg", "met4", 1200,
        {"met1": (68, 16), "met2": (69, 16), "met3": (70, 16), "met4": (71, 16)},     # met1..4.pin
        {"met5.drawing": (72, 20), "met5.pin": (72, 16), "met5.label": (72, 5)}),
    "gf180mcuD": Tech(
        "gf180mcuD", "pgvdd", "Metal4", 800,
        {"Metal1": (34, 10), "Metal2": (36, 10), "Metal3": (42, 10), "Metal4": (46, 10)},   # Metal1..4_label
        {"Metal5": (81, 0), "Metal5_Label": (81, 10)},
        # tech.py:260-290: TT targets a 3.3 V supply; the PDK default is 5 V. Values copied verbatim.
        {
            "VDD_PIN_VOLTAGE": 3.3,
            "LIB_SYNTH": "pdk_dir::libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__tt_025C_3v30.lib",
            "LIB_FASTEST": "pdk_dir::libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__ff_n40C_3v60.lib",
            "LIB_SLOWEST": "pdk_dir::libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__ss_125C_3v00.lib",
            "DEFAULT_CORNER": "nom_tt_025C_3v30",
            "STA_CORNERS": [
                "nom_tt_025C_3v30", "nom_ss_125C_3v00", "nom_ff_n40C_3v60",
                "min_tt_025C_3v30", "min_ss_125C_3v00", "min_ff_n40C_3v60",
                "max_tt_025C_3v30", "max_ss_125C_3v00", "max_ff_n40C_3v60",
            ],
            "LIB": {
                "*_tt_025C_3v30": ["pdk_dir::libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__tt_025C_3v30.lib"],
                "*_ss_125C_3v00": ["pdk_dir::libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__ss_125C_3v00.lib"],
                "*_ff_n40C_3v60": ["pdk_dir::libs.ref/gf180mcu_fd_sc_mcu7t5v0/lib/gf180mcu_fd_sc_mcu7t5v0__ff_n40C_3v60.lib"],
            },
        }),
}


def tech_for(pdk: str) -> Tech | None:
    return TECHS.get(pdk)


@cache
def tile_sizes(pdk: str) -> dict[str, tuple[Decimal, Decimal]]:
    """Tile key -> (width, height) in um, from `tile_sizes.yaml` ("0 0 161.00 111.52"). The micro tile is left
    out (see MICRO_TILE)."""
    raw = yaml.safe_load((DATA / pdk / "tile_sizes.yaml").read_text())
    out = {}
    for key, area in raw.items():
        if key == MICRO_TILE:
            continue
        x0, y0, x1, y1 = (Decimal(v) for v in str(area).split())
        out[str(key)] = (x1 - x0, y1 - y0)
    return out


def tile_keys(pdk: str) -> list[str]:
    return list(tile_sizes(pdk))


def def_template(pdk: str, tiles: str) -> Path:
    """Host path of the DEF template of a tile key: `tech/<pdk>/def/tt_block_<tiles>_<suffix>.def`
    (tt-support-tools/project.py:505-507)."""
    return DATA / pdk / "def" / f"tt_block_{tiles}_{TECHS[pdk].def_suffix}.def"


@cache
def template_config() -> dict:
    """The template `src/config.json` without its "//" comment keys (config_utils.py:read_json_config)."""
    cfg = json.loads((DATA / "config.json").read_text())
    cfg.pop("//", None)
    return cfg
