"""Semantic checks that need no external tool: files, RTL sanity, links between requirements, tests and limits."""

from __future__ import annotations

import re
from pathlib import Path

from .. import settings
from . import paths
from .load import load_project
from .model import AUTO_METHODS, MANUAL_METHODS, Issue, Project, active_stages
from .profiles import PROFILES

SOURCE_SUFFIXES = (".v", ".sv", ".vh", ".svh")


def resolve_sources(project_dir: Path, patterns: tuple[str, ...], field: str = "sources") -> tuple[list[str], list[Issue]]:
    """Expand the `sources` paths and globs (relative to the project folder, `../sibling/...` allowed, see
    `core.paths`) to a sorted, de-duplicated file list."""
    return paths.resolve_patterns(project_dir, patterns, field)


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


def _includes(project: Project) -> list[Issue]:
    """Fill `project.include_files` (files reached by `include from sources, benches and extra sources) and warn about
    an include that no folder the simulator searches holds."""
    out: list[Issue] = []
    found: set[str] = set()
    missing: set[tuple[str, str]] = set()
    runs = [(None, [*project.source_files])] if not project.tests else []
    runs += [(t, [*project.source_files, paths.bench_rel(project, t), *project.extra_files.get(t.name, ())])
             for t in project.tests]
    for t, roots in runs:
        roots = [r for r in roots if (project.dir / r).is_file()]
        f, m = paths.find_includes(project.dir, roots, paths.include_dirs(project, t))
        found |= f
        missing |= set(m)
    project.include_files = tuple(sorted(found))
    own = Path(__file__).resolve().parent.parent / "data"      # icflow's own headers (icflow_check.vh) are on every bench's path
    for f, name in sorted(missing):
        if (own / name).is_file():
            continue
        out.append(Issue("warning", "include-not-found", f"`include \"{name}\" in '{f}' is not found in the folders the "
                         "simulator searches (bench, project, sources); the simulation may fail", f))
    return out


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
    extra: dict[str, tuple[str, ...]] = {}
    benches: dict[str, str] = {}
    for i, t in enumerate(project.tests):
        found, issues = paths.resolve_patterns(project.dir, t.data, f"tests[{i}].data")
        out += issues
        data.update(found)
        if t.extra_sources and t.level != "rtl":
            out.append(Issue("error", "extra-sources-level", "extra_sources needs level: rtl; a gate-level test compiles the "
                             "project's own netlist and the cell models, so extra RTL files have no place in it",
                             f"tests[{i}].extra_sources"))
        else:
            found, issues = paths.resolve_patterns(project.dir, t.extra_sources, f"tests[{i}].extra_sources")
            out += issues
            for f in found:
                if not f.endswith(SOURCE_SUFFIXES):
                    out.append(Issue("warning", "source-suffix", f"'{f}' is not a Verilog or SystemVerilog file",
                                     f"tests[{i}].extra_sources"))
            if found:
                extra[t.name] = tuple(found)
        rel, issues = paths.resolve_file(project.dir, t.bench, f"tests[{i}].bench")
        out += issues
        if rel is not None:
            benches[t.name] = rel
    project.data_files = tuple(sorted(data))
    project.extra_files = extra
    project.bench_files = benches

    for i, t in enumerate(project.tests):
        rel = benches.get(t.name)
        if rel is not None and t.simulator == "verilator":
            from ..tools.verilator import uses_four_state
            if uses_four_state((project.dir / rel).read_text(errors="replace")):
                out.append(Issue("warning", "two-state", f"bench '{t.bench}' has x or z literals: Verilator is 2-state "
                                 "and turns them into 0, so a check on them does not see what Icarus sees",
                                 f"tests[{i}].simulator"))

    aux: set[str] = set()
    wanted = [(("fpga.constraints",), (project.fpga.constraints,))] if project.fpga and project.fpga.constraints else []
    wanted += [((f"formal.tasks[{i}].files",), t.files) for i, t in enumerate(project.formal.tasks)] if project.formal else []
    for (where,), pats in wanted:
        found, issues = resolve_sources(project.dir, pats)
        for iss in issues:
            out.append(Issue(iss.severity, iss.code, iss.message, where))
        aux.update(found)
    project.aux_files = tuple(sorted(aux))
    active = set(active_stages(project))
    for i, lim in enumerate(project.limits):
        stage = lim.metric.split(".")[0]
        if stage not in active:
            out.append(Issue("error", "stage-not-enabled", f"metric '{lim.metric}' belongs to the optional stage '{stage}', "
                             "which this project did not ask for in chip.yaml", f"limits[{i}].metric"))
    out += _includes(project)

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
    if project.thermal:
        items.append(("thermal", "thermal", project.thermal.verifies))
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
            out.append(Issue("error", "no-link", "verification is 'formal' but no formal task, equiv, fpga, spice or thermal item verifies it", w))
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
