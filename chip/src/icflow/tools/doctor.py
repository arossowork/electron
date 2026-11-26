"""`icflow doctor`: is docker usable and is the pinned tool image present. Pure given a runner for host commands."""

from __future__ import annotations

from .. import settings
from .runner import ToolRunner


def diagnose(host: ToolRunner) -> list[str]:
    """Problems found, each one a message that says what to do. Empty when the flow can run."""
    ref = settings.image_ref()
    ver = host.run(["docker", "version", "--format", "{{.Server.Version}}"], ".", timeout=30)
    if ver.returncode == 127:
        return ["docker is not installed (the `docker` command was not found): install Docker Engine or Docker Desktop"]
    if ver.returncode != 0:
        return ["docker is installed but the daemon does not answer "
                f"({(ver.stderr or ver.stdout).strip().splitlines()[-1] if (ver.stderr or ver.stdout).strip() else 'no message'}): "
                "start it, and add your user to the `docker` group if it is a permission error"]
    img = host.run(["docker", "image", "inspect", "--format", "{{.Id}}", ref], ".", timeout=30)
    if img.returncode != 0:
        return [f"the tool image is not present ({ref}). Pull it ({settings.IMAGE_DISK_GB} GB on disk):\n"
                f"    {settings.pull_command()}"]
    return []
