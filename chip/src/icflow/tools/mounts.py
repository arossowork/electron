"""The mounts of a tool call on a project: the project folder, the build folder, and the workspace folder when a
file of a sibling project folder is used."""

from __future__ import annotations

from .. import settings
from ..core import paths
from ..core.model import Project
from .runner import Mount


def project_mounts(project: Project) -> list[Mount]:
    """Project folder (read-only), build folder (writable) and, only when the project uses a file of a sibling
    folder, the workspace folder (read-only) at its own mount point."""
    out = [Mount(project.dir, settings.PROJECT_MOUNT, read_only=True), Mount(project.build_dir, settings.BUILD_MOUNT)]
    if paths.uses_workspace(project):
        out.append(Mount(paths.workspace_dir(project.dir), settings.WORKSPACE_MOUNT, read_only=True))
    return out
