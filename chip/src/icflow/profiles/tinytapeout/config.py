"""LibreLane variables of a Tiny Tapeout build: the same ones `tt-support-tools` generates, merged the same way."""

from __future__ import annotations

import copy

from ...core import paths
from ...core.model import Project, Target
from ...core.profiles import ProfileConfig
from . import tech as tt


def tile_die_area(pdk: str, tiles: str) -> list:
    """DIE_AREA of a tile key, [0, 0, width, height] in um (tile_sizes.yaml holds "0 0 w h")."""
    w, h = tt.tile_sizes(pdk)[tiles]
    return [0, 0, float(w), float(h)]


# Variables of the Tiny Tapeout PDK extras that LibreLane 3.1.0.dev6 (the pinned image) no longer takes, measured by
# running it: `LIB` is deprecated for `CELL_LIBS` and is then unused; `LIB_SYNTH`, `LIB_FASTEST`, `LIB_SLOWEST` are
# unknown keys (they belong to LibreLane 3.0); `VDD_PIN_VOLTAGE` "has been removed: information should be obtained
# from dotlib files". The PDK of the image keeps its liberty files gzipped (`*.lib.gz`), Tiny Tapeout names `*.lib`.
_DROPPED_IN_PINNED = ("LIB_SYNTH", "LIB_FASTEST", "LIB_SLOWEST", "VDD_PIN_VOLTAGE")


def for_pinned_librelane(tech_config: dict) -> dict:
    """The per-PDK extras of tt-support-tools (`tech.librelane_config`) in the variables of the pinned LibreLane:
    the same corner libraries (3.3 V for gf180mcuD) and corners, under their current names."""
    out = copy.deepcopy(tech_config)
    for k in _DROPPED_IN_PINNED:
        out.pop(k, None)
    libs = out.pop("LIB", None)
    if libs is not None:
        out["CELL_LIBS"] = {corner: [p if p.endswith(".gz") else p + ".gz" for p in paths]
                            for corner, paths in libs.items()}
    return out


def user_config(project: Project, tiles: str) -> dict:
    """The user config of tt-support-tools/project.py:499-520 `create_user_config`: the project, the die, the pin
    template, the supply pin names, the top routing layer, then the per-PDK extras (`tech.librelane_config`).
    VERILOG_FILES are the project paths in the container instead of `dir::src/<file>`; FP_DEF_TEMPLATE is the
    mounted vendored template instead of `dir::../tt/tech/<pdk>/def/...`."""
    tech = tt.TECHS[project.pdk.name]
    return {
        "DESIGN_NAME": project.top,
        "VERILOG_FILES": [paths.container_path(f) for f in project.source_files],
        "DIE_AREA": tile_die_area(tech.pdk, tiles),
        "FP_DEF_TEMPLATE": f"{tt.MOUNT}/def/{tt.def_template(tech.pdk, tiles).name}",
        "VDD_PIN": "VPWR",
        "GND_PIN": "VGND",
        "RT_MAX_LAYER": tech.top_metal,
        **for_pinned_librelane(tech.config),
    }


def merged_config(project: Project, tiles: str) -> dict:
    """Template config (src/config.json), overridden by the user config (config_utils.py `override_config`; a
    `PDN_*` override also drops the deprecated `FP_PDN_*` name of the template, none of ours is one).
    The project's own clock wins over the template's `CLOCK_PERIOD: 20`: the template says that value is the one to
    change ('Increase this in case you are getting setup time violations')."""
    cfg = copy.deepcopy(tt.template_config())
    user = user_config(project, tiles)
    for key in user:
        if key.startswith("PDN_"):
            cfg.pop(f"FP_{key}", None)
    cfg.update(user)
    (clk,) = project.clocks
    cfg["CLOCK_PORT"] = clk.port
    cfg["CLOCK_PERIOD"] = clk.period_ns
    return cfg


def config(project: Project, target: Target) -> ProfileConfig:
    tech = tt.TECHS[project.pdk.name]
    return ProfileConfig(merged_config(project, str(target.options["tiles"])),
                         ((tt.DATA / tech.pdk / "def", f"{tt.MOUNT}/def"),))
