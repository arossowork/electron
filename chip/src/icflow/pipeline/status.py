"""build/<pdk>/status.json and REPORT.md: paths, project hash, atomic writes. No timestamps: same input, same bytes."""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

import yaml
from hwflow.artifacts import sha256_file

from ..core import paths
from ..core.model import Project

SCHEMA = "icflow.status/1"


def project_hash(project: Project) -> str:
    """Hash of the parsed chip.yaml and requirements.yaml (comments and key order do not count) and of the bytes of
    every source, bench, data, extra source and included file (also those of sibling folders), plus the PDK in use. Results of another hash are stale.
    The `thermal` key of chip.yaml is left out: only the thermal stage reads it, and that stage keeps the hash of its own key in
    its metrics (`config_hash`), so changing it does not invalidate the other stages (see `engine.current_status`)."""
    parts: list = [project.pdk.name, project.pdk.cell_library]
    for name in ("chip.yaml", "requirements.yaml"):
        p = project.dir / name
        data = yaml.safe_load(p.read_text()) if p.is_file() else None
        if name == "chip.yaml" and isinstance(data, dict):
            data = {k: v for k, v in data.items() if k != "thermal"}      # nothing reads the thermal key but its own stage
        parts.append(data)
    extra = {f for fs in project.extra_files.values() for f in fs}
    benches = {paths.bench_rel(project, t) for t in project.tests}
    files = sorted(set(project.source_files) | set(project.data_files) | set(project.include_files) | set(project.aux_files)
                   | extra | benches)
    for f in files:
        p = project.dir / f
        parts.append([f, sha256_file(p)[0] if p.is_file() else None])
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()[:16]


def status_path(build_dir: Path) -> Path:
    return build_dir / "status.json"


def report_path(build_dir: Path) -> Path:
    return build_dir / "REPORT.md"


def dumps(data: dict) -> str:
    return json.dumps(data, indent=1, sort_keys=True) + "\n"


def write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    try:
        with os.fdopen(fd, "w") as fh:
            fh.write(text)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def read_status(build_dir: Path) -> dict | None:
    p = status_path(build_dir)
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text())
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) and data.get("schema") == SCHEMA else None
