"""Semantic checks that need no external tool: files, RTL sanity, links between requirements, tests and limits."""

from __future__ import annotations

import re
from pathlib import Path

from .. import settings
from .load import load_project
from .model import AUTO_METHODS, MANUAL_METHODS, Issue, Project, active_stages
from .profiles import PROFILES

SOURCE_SUFFIXES = (".v", ".sv", ".vh", ".svh")


def resolve_sources(project_dir: Path, patterns: tuple[str, ...]) -> tuple[list[str], list[Issue]]:
    """Expand the `sources` paths and globs (relative to the project) to a sorted, de-duplicated file list."""
    files: set[str] = set()
    issues: list[Issue] = []
    root = project_dir.resolve()
    for i, pat in enumerate(patterns):
        where = f"sources[{i}]"
        if Path(pat).is_absolute() or ".." in Path(pat).parts:
            issues.append(Issue("error", "bad-path", f"'{pat}' must be relative to the project and stay inside it", where))
            continue
        hits = [p for p in sorted(root.glob(pat)) if p.is_file()]
        if not hits:
            issues.append(Issue("error", "missing-file", f"'{pat}' matches no file", where))
        for p in hits:
            files.add(p.resolve().relative_to(root).as_posix())
    return sorted(files), issues


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def find_module(files: list[Path], top: str) -> str | None:
    """Text of module `top` (from `module` to `endmodule`) in the first file that defines it, comments removed."""
    pat = re.compile(rf"\bmodule\s+{re.escape(top)}\b(.*?)\bendmodule\b", re.S)
    for f in files:
        m = pat.search(_strip_comments(f.read_text(errors="replace")))
        if m:
            return m.group(1)
    return None


def _has_input(module_text: str, port: str) -> bool:
    return re.search(rf"\binput\b[^;)]*?\b{re.escape(port)}\b", module_text, re.S) is not None


def validate(project: Project) -> list[Issue]:
    """All tool-free checks on a loaded project. Fills `project.source_files`."""
    out: list[Issue] = []
    files, issues = resolve_sources(project.dir, project.sources)
    out += issues
    project.source_files = tuple(files)
    for f in files:
        if not f.endswith(SOURCE_SUFFIXES):
            out.append(Issue("warning", "source-suffix", f"'{f}' is not a Verilog or SystemVerilog file", "sources"))

    mod = find_module([project.dir / f for f in files], project.top) if files else None
    if files and mod is None:
        out.append(Issue("error", "top-not-found", f"no module named '{project.top}' in the sources", "top"))
    if not project.clocks:
        out.append(Issue("error", "no-clock", "declare one clock (a port and a period_ns)", "clocks"))
    elif len(project.clocks) > 1:
        out.append(Issue("error", "multi-clock", f"{len(project.clocks)} clocks declared: exactly one clock is supported "
                         "for now, designs with several clocks are not supported yet", "clocks"))
    if project.pdk.name not in settings.PDKS:
        out.append(Issue("error", "unknown-pdk", f"PDK '{project.pdk.name}' is not supported "
                         f"(supported: {', '.join(sorted(settings.PDKS))})", "pdk.name"))
    for i, c in enumerate(project.clocks):
        if mod is not None and not _has_input(mod, c.port):
            out.append(Issue("error", "clock-port", f"module '{project.top}' has no input port '{c.port}'",
                             f"clocks[{i}].port"))

    data: set[str] = set()
    for i, t in enumerate(project.tests):
        found, issues = resolve_sources(project.dir, t.data)
        for iss in issues:
            out.append(Issue(iss.severity, iss.code, iss.message, iss.where.replace("sources[", f"tests[{i}].data[")))
        data.update(found)
    project.data_files = tuple(sorted(data))

    for i, t in enumerate(project.tests):
        p = Path(t.bench)
        if p.is_absolute() or ".." in p.parts:
            out.append(Issue("error", "bad-path", f"'{t.bench}' must be relative to the project", f"tests[{i}].bench"))
        elif not (project.dir / p).is_file():
            out.append(Issue("error", "missing-file", f"bench '{t.bench}' does not exist", f"tests[{i}].bench"))
        elif t.simulator == "verilator":
            from ..tools.verilator import uses_four_state
            if uses_four_state((project.dir / p).read_text(errors="replace")):
                out.append(Issue("warning", "two-state", f"bench '{t.bench}' has x or z literals: Verilator is 2-state "
                                 "and turns them into 0, so a check on them does not see what Icarus sees",
                                 f"tests[{i}].simulator"))

    extra: set[str] = set()
    wanted = [(("fpga.constraints",), (project.fpga.constraints,))] if project.fpga and project.fpga.constraints else []
    wanted += [((f"formal.tasks[{i}].files",), t.files) for i, t in enumerate(project.formal.tasks)] if project.formal else []
    for (where,), pats in wanted:
        found, issues = resolve_sources(project.dir, pats)
        for iss in issues:
            out.append(Issue(iss.severity, iss.code, iss.message, where))
        extra.update(found)
    project.extra_files = tuple(sorted(extra))
    active = set(active_stages(project))
    for i, lim in enumerate(project.limits):
        stage = lim.metric.split(".")[0]
        if stage not in active:
            out.append(Issue("error", "stage-not-enabled", f"metric '{lim.metric}' belongs to the optional stage '{stage}', "
                             "which this project did not ask for in chip.yaml", f"limits[{i}].metric"))

    ids = {q.id for q in project.requirements}
    tested: dict[str, list[str]] = {}
    limited: dict[str, list[str]] = {}
    for i, t in enumerate(project.tests):
        for rid in t.verifies:
            if rid not in ids:
                out.append(Issue("error", "unknown-requirement", f"verifies unknown requirement '{rid}'", f"tests[{i}].verifies"))
            tested.setdefault(rid, []).append(t.name)
    for i, lim in enumerate(project.limits):
        for rid in lim.verifies:
            if rid not in ids:
                out.append(Issue("error", "unknown-requirement", f"verifies unknown requirement '{rid}'", f"limits[{i}].verifies"))
            limited.setdefault(rid, []).append(lim.name)

    proved: dict[str, list[str]] = {}
    items = [(f"formal.tasks[{i}]", t.name, t.verifies) for i, t in enumerate(project.formal.tasks)] if project.formal else []
    if project.formal and project.formal.equiv:
        items.append(("formal.equiv", "equiv", project.formal.equiv.verifies))
    if project.fpga:
        items.append(("fpga", "fpga", project.fpga.verifies))
    if project.spice:
        items.append(("spice", "spice", project.spice.verifies))
    for where, name, verifies in items:
        for rid in verifies:
            if rid not in ids:
                out.append(Issue("error", "unknown-requirement", f"verifies unknown requirement '{rid}'", f"{where}.verifies"))
            proved.setdefault(rid, []).append(name)

    for q in project.requirements:
        w = f"requirements[{q.id}]"
        has_auto = q.id in tested or q.id in limited or q.id in proved
        manual = q.verification in MANUAL_METHODS
        if manual and q.evidence is None and q.priority == "must":
            out.append(Issue("error", "no-evidence", f"verification '{q.verification}' needs an `evidence` record", w))
        if q.verification == "simulation" and q.id not in tested:
            out.append(Issue("error", "no-link", "verification is 'simulation' but no test verifies it", w))
        if q.verification == "limit" and q.id not in limited:
            out.append(Issue("error", "no-link", "verification is 'limit' but no limit verifies it", w))
        if q.verification == "formal" and q.id not in proved:
            out.append(Issue("error", "no-link", "verification is 'formal' but no formal task, equiv, fpga or spice item verifies it", w))
        if q.verification in AUTO_METHODS or q.verification is None:
            if not has_auto:
                sev = "error" if q.priority == "must" else "warning"
                out.append(Issue(sev, "no-verification", f"{q.priority} requirement has no test and no limit that verifies it", w))
        elif manual and has_auto:
            out.append(Issue("warning", "mixed-verification", f"verification is '{q.verification}' but tests or limits name it too", w))

    if project.target is not None:
        out += PROFILES[project.target.profile].check(project, project.target)
    return out


def check_project(path: str | Path, pdk: str | None = None) -> tuple[Project | None, list[Issue]]:
    """Load and validate. Returns the project (None if it could not be loaded) and every issue."""
    project, issues = load_project(path, pdk)
    if project is not None:
        issues = issues + validate(project)
    return project, issues
