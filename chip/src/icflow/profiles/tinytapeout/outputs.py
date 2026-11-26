"""The `gds` stage output of the Tiny Tapeout profile: `out/tinytapeout/`, shaped like the folder
`tt-support-tools/project.py:587-632 create_tt_submission` builds (GDS, LEF, the powered netlist as `<top>.v`, the
SPEF files, `stats/`), plus the project's `src/` and a generated `info.yaml` (yaml_version 6).

Not written: the `.oas` copy (needs KLayout), `pdk.json` and `commit_id.json` (they describe the Tiny Tapeout CI run:
repository, commit, workflow URL). The real submission is made by the Tiny Tapeout GitHub action.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml
from hwflow.artifacts import sha256_file

from ...core.model import Project, Target
from ...core.profiles import ProfileOutputs
from ...tools import librelane
from . import tech as tt
from .rules import PIN_NAMES, language_of

OUT = "out/tinytapeout"


def clock_hz(project: Project) -> int:
    (clk,) = project.clocks
    return round(1e9 / clk.period_ns)


def info_yaml(project: Project, target: Target) -> dict:
    """The info.yaml of the project (template: ttsky-verilog-template/info.yaml). Pins without a description in
    `target.pinout` stay empty."""
    info = target.options.get("info") or {}
    pinout = target.options.get("pinout") or {}
    proj = {
        "title": info.get("title", ""),
        "author": info.get("author", ""),
    }
    if info.get("discord"):
        proj["discord"] = info["discord"]
    proj.update({
        "description": info.get("description") or project.description,
        "language": info.get("language") or language_of(project),
        "clock_hz": clock_hz(project),
        "tiles": str(target.options["tiles"]),
        "top_module": project.top,
        "source_files": [f.rsplit("/", 1)[-1] for f in project.source_files],
    })
    return {"project": proj, "pinout": {p: pinout.get(p, "") for p in PIN_NAMES}, "yaml_version": tt.INFO_YAML_VERSION}


def info_problems(data: dict, tile_keys: list[str], require_pinout: bool = True) -> list[str]:
    """The rules of `tt-support-tools/project_info.py ProjectInfo` for a digital project, applied to a loaded
    info.yaml (`require_pinout` is what `project_checks.py` passes in the CI)."""
    errs: list[str] = []
    if data.get("yaml_version") != tt.INFO_YAML_VERSION:
        errs.append(f"yaml_version must be {tt.INFO_YAML_VERSION}")
    p = data.get("project")
    if not isinstance(p, dict):
        return errs + ["missing 'project' section"]
    for key in ("title", "author", "description", "language"):
        if not isinstance(p.get(key), str) or not p[key]:
            errs.append(f"project.{key} is missing or empty")
    if p.get("tiles") not in tile_keys:
        errs.append(f"project.tiles {p.get('tiles')!r} is not one of {', '.join(tile_keys)}")
    top = p.get("top_module")
    if not isinstance(top, str) or not top.startswith(tt.TOP_PREFIX):
        errs.append(f"project.top_module must start with '{tt.TOP_PREFIX}'")
    if not p.get("source_files"):
        errs.append("project.source_files is empty")
    if not isinstance(p.get("clock_hz"), int) or isinstance(p.get("clock_hz"), bool):
        errs.append("project.clock_hz must be an integer")
    pin = data.get("pinout")
    if not isinstance(pin, dict):
        errs.append("missing 'pinout' section")
    else:
        rest = dict(pin)
        for name in PIN_NAMES:
            if name not in rest:
                errs.append(f"missing '{name}' in the pinout")
            else:
                rest.pop(name)
        if rest:
            errs.append(f"invalid keys {sorted(rest)} in the pinout")
        if require_pinout and not any(v for v in pin.values()):
            errs.append("the pinout is empty")
    return errs


def write_outputs(project: Project, target: Target, build_dir: Path) -> ProfileOutputs:
    top = project.top
    run = librelane.run_dir(build_dir)
    final = run / "final"
    out = build_dir / OUT
    shutil.rmtree(out, ignore_errors=True)
    (out / "stats").mkdir(parents=True)
    (out / "src").mkdir()

    copies: dict[Path, Path] = {
        final / "gds" / f"{top}.gds": out / f"{top}.gds",
        final / "lef" / f"{top}.lef": out / f"{top}.lef",
        final / "pnl" / f"{top}.pnl.v": out / f"{top}.v",          # project.py:615 the powered netlist is `<top>.v`
        final / "metrics.csv": out / "stats" / "metrics.csv",
        run / "resolved.json": out / "resolved.json",
    }
    for spef in sorted(final.glob("spef/*/*.spef")):                   # project.py:610
        copies[spef] = out / spef.name
    synth_rpt = sorted(run.glob("*-yosys-synthesis/reports/stat.rpt"))
    if synth_rpt:
        copies[synth_rpt[0]] = out / "stats" / "synthesis-stats.txt"
    for f in project.source_files:
        copies[project.dir / f] = out / "src" / f.rsplit("/", 1)[-1]
    for src, dst in copies.items():
        shutil.copyfile(src, dst)

    data = info_yaml(project, target)
    problems = info_problems(data, tt.tile_keys(project.pdk.name))
    if problems:
        raise ValueError("the generated info.yaml is not valid: " + "; ".join(problems))
    (out / "info.yaml").write_text("# Generated by icflow from chip.yaml (target section). yaml_version 6.\n"
                                   + yaml.safe_dump(data, sort_keys=False, allow_unicode=True, width=200))

    files = sorted(p for p in out.rglob("*") if p.is_file())
    artifacts = [f"{OUT}/{p.relative_to(out).as_posix()}" for p in files]
    manifest = {
        "name": "tinytapeout", "tiles": str(target.options["tiles"]),
        "meaning": "meets the Tiny Tapeout format and passes icflow's re-implementation of the listed precheck "
                   "items; not accepted by Tiny Tapeout (its CI uses LibreLane 3.0.14 and the full precheck)",
        "files": {p.relative_to(out).as_posix(): {"sha256": sha256_file(p)[0], "bytes": p.stat().st_size} for p in files},
    }
    return ProfileOutputs(artifacts, manifest)
