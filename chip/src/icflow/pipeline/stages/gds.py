"""gds: collect the final GDS (and the render PNG when there is one) into build/<pdk>/out/ and write a manifest with the
checksum of the GDS and the versions that made it. No tool runs here except a one-time version query."""

from __future__ import annotations

import json
import shutil

from hwflow.artifacts import sha256_file

from ... import settings
from ...core.profiles import profile_of
from ...tools import librelane, versions
from ...tools.runner import ToolUnavailable
from ..result import ERROR, PASS, StageResult
from ..status import project_hash

OUT = "out"


def run(ctx) -> StageResult:
    project = ctx.project
    build = project.build_dir
    info = librelane.pdk_info(project)
    gds = librelane.final_view(build, "gds", project, ".gds")
    if not gds.is_file():
        return StageResult("gds", ERROR, messages=[f"gds: the final GDS is missing: {gds.relative_to(project.dir)}"])
    size = gds.stat().st_size
    if size == 0:
        return StageResult("gds", ERROR, messages=[f"gds: the final GDS is empty: {gds.relative_to(project.dir)}"])
    try:
        tool_versions = versions.tool_versions(ctx.runner, build)
    except ToolUnavailable as e:
        return StageResult("gds", ERROR, messages=[f"tool container unavailable: {e}"])
    if not tool_versions:
        return StageResult("gds", ERROR, messages=["gds: could not query the tool versions from the container"])
    out = build / OUT
    out.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(gds, out / gds.name)
    artifacts = [f"{OUT}/{gds.name}"]
    png = librelane.final_view(build, "render", project, ".png")
    if png.is_file():
        shutil.copyfile(png, out / png.name)
        artifacts.append(f"{OUT}/{png.name}")
    manifest = {
        "project": project.name, "top": project.top, "project_hash": project_hash(project),
        "pdk": project.pdk.name, "cell_library": project.pdk.cell_library or info.cell_library,
        "image": settings.image_ref(), "tool_versions": tool_versions,
        "files": {gds.name: {"sha256": sha256_file(gds)[0], "bytes": size}},
    }
    found = profile_of(project)
    if found is not None and found[0].outputs is not None:
        try:
            extra = found[0].outputs(project, found[1], build)
        except Exception as e:
            return StageResult("gds", ERROR, messages=[f"gds: profile {found[0].name} outputs failed: {type(e).__name__}: {e}"])
        artifacts += extra.artifacts
        manifest["profile"] = extra.manifest
    (out / "manifest.json").write_text(json.dumps(manifest, indent=1, sort_keys=True) + "\n")
    artifacts.append(f"{OUT}/manifest.json")
    return StageResult("gds", PASS, {"gds_bytes": size}, artifacts)
