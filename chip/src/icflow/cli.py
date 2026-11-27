"""icflow command line. Exit codes as hwflow: 0 ok or PASS, 1 findings or FAIL."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import settings
from .core.model import ALL_STAGE_NAMES, STAGE_NAMES
from .core.validate import check_project
from .pipeline import engine, status as status_mod
from .pipeline.report import render
from .pipeline.stages import StageContext
from .pipeline.stages import check as check_stage
from .pipeline.trace import format_matrix, trace
from .tools import doctor as doctor_mod
from .tools.runner import DockerRunner, FakeRunner, HostRunner


def _load(path: str, pdk: str | None):
    project, issues = check_project(path, pdk)
    errs = [i for i in issues if i.severity == "error"]
    if project is None or errs:
        for i in issues:
            print(i, file=sys.stderr)
        print("project does not pass `icflow check`", file=sys.stderr)
        return None
    return project


def cmd_check(a) -> int:
    res = check_stage.run(StageContext(Path(a.project).resolve(), FakeRunner(), a.pdk))
    for m in res.messages:
        print(m)
    print(f"check: {'FAIL' if res.status == 'fail' else 'OK'} "
          f"({res.metrics['errors']} errors, {res.metrics['warnings']} warnings)")
    return 1 if res.status == "fail" else 0


def cmd_build(a) -> int:
    try:
        status = engine.run_pipeline(a.project, a.runner or DockerRunner(), a.until, a.pdk)
    except ValueError as e:
        print(f"icflow: {e}", file=sys.stderr)
        return 2
    ran = [s for s in status["stages"] if s["status"] != "skipped"]
    for s in ran:
        msgs = s["messages"] if s["status"] != "pass" else []
        print(f"[{s['stage']}] {s['status'].upper()}" + (f": {msgs[0]}" if msgs else ""))
        for m in msgs[1:8]:
            print("    " + m.replace("\n", "\n    "))
    v = status["verdict"]
    print(f"Verdict: {'PASS' if v['ok'] else 'FAIL: ' + '; '.join(v['reasons'])}")
    return 0 if v["ok"] else 1


def cmd_equiv_selftest(a) -> int:
    """Prove the equivalence check on this project: the true netlists must be proved and every mutant must not."""
    from .pipeline.stages import equiv as equiv_stage
    project = _load(a.project, a.pdk)
    if project is None:
        return 1
    try:
        rep = equiv_stage.selftest(a.runner or DockerRunner(), project, per_kind=a.per_kind)
    except Exception as e:  # tool container problems surface as one clear line
        print(f"icflow: equiv-selftest could not run: {e}", file=sys.stderr)
        return 2
    if not rep["netlists"]:
        print("icflow: no netlist to test; run `icflow build --until pnr` first", file=sys.stderr)
        return 2
    for label, e in rep["netlists"].items():
        print(f"{label}: true netlist {e['true']['status']}; mutants not proved {e['caught']} of {len(e['mutants'])} "
              f"(difference found {e['differs']})")
        for n, r in e["mutants"].items():
            if r["status"] == "proved":
                print(f"    NOT CAUGHT: {n} ({r['what']})")
    print("equiv-selftest: " + ("ACCEPTED" if rep["accepted"] else "NOT ACCEPTED (the method does not catch every mutant)"))
    return 0 if rep["accepted"] else 1


def cmd_doctor(a) -> int:
    problems = doctor_mod.diagnose(a.runner or HostRunner())
    for p in problems:
        print(f"problem: {p}")
    if not problems:
        print(f"doctor: OK (docker works, image {settings.image_ref()} is present)")
    return 1 if problems else 0


def cmd_trace(a) -> int:
    project = _load(a.project, a.pdk)
    if project is None:
        return 1
    st = engine.current_status(project)
    if st.get("note"):
        print(f"note: {st['note']}")
    print(format_matrix(trace(project, {s["stage"]: s["metrics"] for s in st["stages"] if s["status"] != "skipped"})))
    return 0


def cmd_report(a) -> int:
    project = _load(a.project, a.pdk)
    if project is None:
        return 1
    text = render(project, engine.current_status(project))
    status_mod.write_atomic(status_mod.report_path(project.build_dir), text)
    print(text, end="")
    return 0


def main(argv=None, runner=None) -> int:
    ap = argparse.ArgumentParser(prog="icflow", description=__doc__)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn, help_ in (("check", cmd_check, "static checks, no external tool"),
                            ("build", cmd_build, "run the stages in order, stop at the first failure"),
                            ("trace", cmd_trace, "requirement verification matrix"),
                            ("report", cmd_report, "rewrite build/<pdk>/REPORT.md")):
        p = sub.add_parser(name, help=help_)
        p.add_argument("project")
        p.add_argument("--pdk", help="override pdk.name of chip.yaml; outputs go to build/<pdk>/")
        if name == "build":
            p.add_argument("--until", choices=ALL_STAGE_NAMES, default=STAGE_NAMES[-1])
        p.set_defaults(fn=fn)
    p = sub.add_parser("equiv-selftest", help="mutants of the netlists: the equivalence check must fail every one")
    p.add_argument("project")
    p.add_argument("--pdk")
    p.add_argument("--per-kind", type=int, default=3, help="mutants per kind (inverted, stuck, swapped), default 3")
    p.set_defaults(fn=cmd_equiv_selftest)
    sub.add_parser("doctor", help="docker and the pinned tool image are usable").set_defaults(fn=cmd_doctor)
    a = ap.parse_args(argv)
    a.runner = runner
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
