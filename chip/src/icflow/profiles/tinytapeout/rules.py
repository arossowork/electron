"""`icflow check` rules of the Tiny Tapeout profile. No tool, no network."""

from __future__ import annotations

import re

from ...core.model import Issue, Project, Target
from . import tech as tt

INFO_KEYS = ("title", "author", "description", "language", "discord")
PIN_NAMES = tuple(f"{g}[{i}]" for g in ("ui", "uo", "uio") for i in range(8))     # project_info.py PinoutSection
_SUFFIX_LANGUAGE = {".v": "Verilog", ".vh": "Verilog", ".sv": "SystemVerilog", ".svh": "SystemVerilog"}


def language_of(project: Project) -> str:
    langs = {_SUFFIX_LANGUAGE.get(f[f.rfind("."):], "Verilog") for f in (project.source_files or project.sources)}
    return "SystemVerilog" if "SystemVerilog" in langs else "Verilog"


def check(project: Project, target: Target) -> list[Issue]:
    out: list[Issue] = []
    err = lambda code, msg, where: out.append(Issue("error", code, msg, where))     # noqa: E731

    if not project.top.startswith(tt.TOP_PREFIX):
        err("top-prefix", f"the top module of a Tiny Tapeout project starts with '{tt.TOP_PREFIX}' "
            f"(project_info.py), got '{project.top}'", "top")

    tech = tt.tech_for(project.pdk.name)
    tiles = target.options.get("tiles")
    if tech is None:
        err("profile-pdk", f"profile tinytapeout has no data for PDK '{project.pdk.name}' "
            f"(known: {', '.join(sorted(tt.TECHS))})", "pdk.name")
    elif tiles is None:
        err("missing-key", f"is required; valid keys for {tech.pdk}: {', '.join(tt.tile_keys(tech.pdk))}",
            "target.tiles")
    elif str(tiles) not in tt.tile_sizes(tech.pdk):
        extra = f" ('{tt.MICRO_TILE}' tiles have another port list and are not supported)" if tiles == tt.MICRO_TILE else ""
        err("bad-value", f"tiles {tiles!r} is not a tile size of {tech.pdk}{extra}; valid keys: "
            f"{', '.join(tt.tile_keys(tech.pdk))} (tech/{tech.pdk}/tile_sizes.yaml)", "target.tiles")

    for i, c in enumerate(project.clocks):
        if c.port != tt.CLOCK_PORT:
            err("clock-port", f"the Tiny Tapeout clock port is '{tt.CLOCK_PORT}', got '{c.port}'", f"clocks[{i}].port")
        elif c.period_ns < 1e9 / tt.CLOCK_MAX_HZ:
            out.append(Issue("warning", "clock-too-fast",
                             f"{1e3 / c.period_ns:.1f} MHz is above the 66 MHz the Tiny Tapeout clock input can take "
                             "(the clock spec: tinytapeout_www/content/specs/clock/_index.md, 'Limitations')",
                             f"clocks[{i}].period_ns"))

    info = target.options.get("info")
    if not isinstance(info, dict):
        err("missing-key", "is required: {title, author} go into info.yaml", "target.info")
        info = {}
    else:
        for k in sorted(info, key=str):
            if k not in INFO_KEYS:
                err("unknown-key", f"unknown key '{k}' (allowed: {', '.join(INFO_KEYS)})", f"target.info.{k}")
        for k in ("title", "author"):
            if not isinstance(info.get(k), str) or not info[k].strip():
                err("missing-key", f"is required and must not be empty (project_info.py rejects an empty {k})",
                    f"target.info.{k}")
        for k in ("description", "language", "discord"):
            if k in info and not isinstance(info[k], str):
                err("bad-type", "must be a string", f"target.info.{k}")
    desc = info.get("description") if isinstance(info.get("description"), str) else project.description
    if not (desc or "").strip():
        err("missing-key", "info.yaml needs a non-empty description: set `description` in chip.yaml "
            "(or target.info.description)", "description")

    pinout = target.options.get("pinout")
    if pinout is None:
        pinout = {}
    if not isinstance(pinout, dict):
        err("bad-type", "must be a mapping of pin name to description", "target.pinout")
    else:
        for k in sorted(pinout, key=str):
            if k not in PIN_NAMES:
                err("unknown-key", f"unknown pin '{k}' (valid: ui[0..7], uo[0..7], uio[0..7])", f"target.pinout.{k}")
            elif not isinstance(pinout[k], str):
                err("bad-type", "must be a string", f"target.pinout.{k}")
        if not any(isinstance(v, str) and v.strip() for v in pinout.values()):
            err("empty-pinout", "describe at least one pin: the Tiny Tapeout checks reject an info.yaml with an empty "
                "pinout (project_info.py: 'Please fill in the pinout section')", "target.pinout")

    names = [f.rsplit("/", 1)[-1] for f in (project.source_files or ())]
    for n in sorted({n for n in names if names.count(n) > 1}):
        err("source-name-clash", f"two source files are called '{n}': a Tiny Tapeout project lists its files flat "
            "in ./src, so their names must differ", "sources")
    if project.top and not re.fullmatch(r"[A-Za-z0-9_]+", project.top):
        err("bad-value", "the top module name may only hold letters, digits and '_'", "top")
    return out
