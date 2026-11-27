"""Where the files of a project live. A project folder may read files of its sibling project folders: everything
inside the workspace folder (the parent of the project folder) is allowed, nothing outside it.

File names are kept as paths relative to the project folder, in posix form: `rtl/a.v` is in the project,
`../shared/rtl/b.v` is in a sibling folder. The tool containers see the project folder at `/project` and, only
when a project uses a file of a sibling, the workspace folder at `/workspace` (both read-only)."""

from __future__ import annotations

import glob
import os
import posixpath
import re
from pathlib import Path

from .. import settings
from .model import Issue, Project, SimTest

_INCLUDE = re.compile(r'`include\s+"([^"\n]+)"')


def workspace_dir(project_dir: Path) -> Path:
    return project_dir.resolve().parent


def is_external(rel: str) -> bool:
    """True for a file outside the project folder (in a sibling project folder)."""
    return rel == ".." or rel.startswith("../")


def container_path(rel: str) -> str:
    """Path of a project-relative file inside the tool containers."""
    rel = posixpath.normpath(rel)
    if is_external(rel):
        return f"{settings.WORKSPACE_MOUNT}/{rel[3:]}"
    return settings.PROJECT_MOUNT if rel == "." else f"{settings.PROJECT_MOUNT}/{rel}"


def _relative(root: Path, p: Path) -> str | None:
    """`p` as a posix path relative to `root`, or None when it is outside the workspace folder of `root`."""
    real = p.resolve()
    if not real.is_relative_to(root.parent):
        return None
    return Path(os.path.relpath(real, root)).as_posix()


def _outside(pat: str, root: Path) -> str:
    return (f"'{pat}' leaves the workspace folder {root.parent} (the parent of the project folder): only the project "
            "folder and its sibling folders can be used")


def resolve_patterns(project_dir: Path, patterns: tuple[str, ...], field: str) -> tuple[list[str], list[Issue]]:
    """Expand paths and globs (relative to the project folder; `../sibling/...` is allowed) to a sorted,
    de-duplicated list of project-relative files. `field` names the key for the issue locations."""
    root = project_dir.resolve()
    files: set[str] = set()
    issues: list[Issue] = []
    for i, pat in enumerate(patterns):
        where = f"{field}[{i}]"
        if Path(pat).is_absolute():
            issues.append(Issue("error", "bad-path", f"'{pat}' must be relative to the project folder", where))
            continue
        if posixpath.normpath(pat).startswith("../.."):
            issues.append(Issue("error", "bad-path", _outside(pat, root), where))
            continue
        hits = [h for h in sorted(glob.glob(pat, root_dir=root, recursive=True, include_hidden=True)) if (root / h).is_file()]
        if not hits:
            issues.append(Issue("error", "missing-file", f"'{pat}' matches no file", where))
            continue
        rels = [_relative(root, root / h) for h in hits]
        if any(r is None for r in rels):
            issues.append(Issue("error", "bad-path", _outside(pat, root), where))
            continue
        files.update(r for r in rels if r)
    return sorted(files), issues


def resolve_file(project_dir: Path, path: str, where: str) -> tuple[str | None, list[Issue]]:
    """One file (no glob): its project-relative form, or the issue."""
    root = project_dir.resolve()
    if Path(path).is_absolute():
        return None, [Issue("error", "bad-path", f"'{path}' must be relative to the project folder", where)]
    p = root / path
    rel = None if posixpath.normpath(path).startswith("../..") else _relative(root, p)
    if rel is None:
        return None, [Issue("error", "bad-path", _outside(path, root), where)]
    if not p.is_file():
        return None, [Issue("error", "missing-file", f"'{path}' does not exist", where)]
    return rel, []


def bench_rel(project: Project, test: SimTest) -> str:
    return project.bench_files.get(test.name) or posixpath.normpath(test.bench)


def compile_files(project: Project, test: SimTest) -> list[str]:
    """The RTL files an RTL test compiles besides the bench: the project sources, then the test's extra sources
    that are not already among them."""
    own = set(project.source_files)
    return [*project.source_files, *(f for f in project.extra_files.get(test.name, ()) if f not in own)]


def include_dirs(project: Project, test: SimTest | None = None) -> list[str]:
    """Project-relative folders the simulator searches for `include files, in order: the bench's folder, the project
    folder, then the folders of the sources and of the test's extra sources. Only folders of validated files."""
    files = list(project.source_files)
    first: list[str] = []
    if test is not None:
        first = [posixpath.dirname(bench_rel(project, test)) or "."]
        files += project.extra_files.get(test.name, ())
    dirs = [*first, ".", *sorted({posixpath.dirname(f) or "." for f in files})]
    return list(dict.fromkeys(posixpath.normpath(d) for d in dirs))


def container_dirs(files: list[str] | tuple[str, ...]) -> list[str]:
    """Sorted container folders of project-relative files (for the `-I` of tools without a bench: formal, fpga, equiv)."""
    return sorted({container_path(posixpath.dirname(f) or ".") for f in files})


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def includes_of(path: Path) -> list[str]:
    """The names in the `include "..." lines of a file (comments ignored)."""
    try:
        return _INCLUDE.findall(_strip_comments(path.read_text(errors="replace")))
    except OSError:
        return []


def find_includes(project_dir: Path, roots: list[str], dirs: list[str]) -> tuple[set[str], list[tuple[str, str]]]:
    """Follow the `include lines of `roots` (project-relative files) through the included files. A name is looked
    up in `dirs` only, as the simulator does (Icarus does not search next to an included file). Returns (the files found, as project-relative paths;
    (including file, name) pairs that were not found)."""
    root = project_dir.resolve()
    found: set[str] = set()
    missing: list[tuple[str, str]] = []
    todo, seen = list(roots), set(roots)
    while todo:
        f = todo.pop()
        for name in includes_of(root / f):
            rel = None
            for d in dirs:
                cand = posixpath.normpath(posixpath.join(d, name))
                if (root / cand).is_file():
                    rel = _relative(root, root / cand)
                    break
            if rel is None:
                missing.append((f, name))
            elif rel not in seen:
                seen.add(rel)
                found.add(rel)
                todo.append(rel)
    return found, sorted(set(missing))


def source_include_dirs(project: Project) -> list[str]:
    """Container folders LibreLane gets as `VERILOG_INCLUDE_DIRS`; empty when no source has an `include line."""
    root = project.dir
    if not any(includes_of(root / f) for f in project.source_files):
        return []
    return [container_path(d) for d in include_dirs(project)]


def uses_workspace(project: Project) -> bool:
    """True when any file the tools read is in a sibling folder, so the workspace folder must be mounted."""
    files = [*project.source_files, *project.data_files, *project.include_files, *project.bench_files.values(),
             *project.aux_files, *(f for fs in project.extra_files.values() for f in fs)]
    return any(is_external(f) for f in files)
