"""Tool versions of the container, queried once and cached in the build directory (keyed by the image digest)."""

from __future__ import annotations

import json
import re
from pathlib import Path

from .. import settings
from .runner import ToolRunner

CACHE = "tool_versions.json"

# name -> shell command printing its version
QUERIES: dict[str, str] = {
    "yosys": "yosys -V",
    "librelane": "librelane --version | head -1",
    "iverilog": "iverilog -V 2>/dev/null | head -1",
    "verilator": "verilator --version",
    "klayout": "klayout -v",
    "magic": "magic --version 2>&1 | head -1",
    "netgen": "netgen -batch quit 2>&1 | head -1",
}
_SCRIPT = "; ".join(f'echo "{n}=$({q})"' for n, q in QUERIES.items())


def parse(output: str) -> dict[str, str]:
    out = {}
    for ln in output.splitlines():
        m = re.match(r"^([a-z]+)=(.*)$", ln.strip())
        if m and m.group(1) in QUERIES:
            out[m.group(1)] = m.group(2).strip()
    return dict(sorted(out.items()))


def tool_versions(runner: ToolRunner, build_dir: Path) -> dict[str, str]:
    cache = build_dir / CACHE
    if cache.is_file():
        try:
            data = json.loads(cache.read_text())
            if data.get("image") == settings.image_ref() and data.get("versions"):
                return data["versions"]
        except json.JSONDecodeError:
            pass
    res = runner.run(["sh", "-c", _SCRIPT], settings.BUILD_MOUNT, timeout=120)
    found = parse(res.stdout)
    if found:
        build_dir.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"image": settings.image_ref(), "versions": found}, indent=1, sort_keys=True) + "\n")
    return found
