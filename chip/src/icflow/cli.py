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


def _print_thermal(res: dict, where: str) -> None:
    cc = res["solver"]["crosscheck"]
    print(f"thermal {res['name']}: {res['verdict']}" + (f": {'; '.join(res['reasons'])}" if res["reasons"] else ""))
    print(f"  total {res['total_power_w']:.4g} W, hottest cell {res['t_max_c']:.4g} C (ambient {res['ambient_c']:g}, limit "
          f"{res['limit_c']:g}), cells {res['solver']['cells']}, cross-check {cc['status']}"
          + (f" (largest difference {cc['max_abs_diff_c']:.3g} C, tolerance {cc['tolerance_c']:.3g} C)" if cc["max_abs_diff_c"] is not None else ""))
    for c in res.get("cases", []):
        print(f"  case {c['name']}: {c['verdict']}, total {c['total_power_w']:.4g} W, max {c['t_max_c']:.4g} C")
    for sr in res.get("search", []):
        print(f"  largest {sr['face']} resistance for {sr['target'] or 'the limits'}" + (f" (case {sr['case']})" if sr["case"] else "") + f": {sr['r_k_w']} K/W ({sr['status']})")
    print(f"  results: {where}")


def cmd_thermal(a) -> int:
    from .thermal import run as trun
    from .thermal import study as tstudy
    from .thermal import tables as ttables
    from .thermal.grid import ModelError
    target = Path(a.path)
    runner = a.runner or DockerRunner()
    code = {"PASS": 0, "FAIL": 1, "UNVERIFIED": 1, "ERROR": 2}
    if target.is_file():
        study, issues = tstudy.load_study(target)
        for i in issues:
            print(i, file=sys.stderr)
        if study is None:
            print("the study file does not pass the checks", file=sys.stderr)
            return 1
        out = Path(a.out) if a.out else target.resolve().parent / "build" / "thermal"
        opts = trun.Options(runner=runner, crosscheck=not a.no_crosscheck, work_dir=out / "crosscheck")
        try:
            res = trun.run_study(study, opts, out, a.case)
        except ModelError as e:
            print(f"icflow: {e}", file=sys.stderr)
            return 2
        _print_thermal(res, str(out / "thermal.json"))
        if a.sync_note:
            names = ttables.sync_note(a.sync_note, res.get("tables", {}))
            print(f"  note {a.sync_note}: " + (", ".join(names) + " rewritten" if names else "no <!-- thermal:NAME --> block to rewrite"))
        return code.get(res["verdict"], 2)
    if target.is_dir() and (target / "chip.yaml").is_file():
        project = _load(a.path, a.pdk)
        if project is None:
            return 1
        if project.thermal is None:
            print("icflow: chip.yaml has no `thermal:` key (add `thermal: {}` for the defaults, docs/chip-yaml.md)", file=sys.stderr)
            return 2
        if a.no_crosscheck:
            from dataclasses import replace
            project.thermal = replace(project.thermal, crosscheck=False)
        res, status = engine.run_stage_on_build(project, runner, "thermal")
        for m in res.messages:
            print(m)
        print(f"[thermal] {res.status.upper()}" + _line(res.metrics))
        if status is None:
            print("note: no current build of this project: only build/<pdk>/thermal/ was written; run `icflow build` for the verdict")
            return 0 if res.status == "pass" else 1
        v = status["verdict"]
        print(f"Verdict: {'PASS' if v['ok'] else 'FAIL: ' + '; '.join(v['reasons'])}")
        return 0 if v["ok"] else 1
    print(f"icflow: {a.path} is neither a study file nor a chip project folder", file=sys.stderr)
    return 2


def _line(m: dict) -> str:
    if "t_max_c" not in m:
        return ""
    return (f" (Tmax {m['t_max_c']:.5g} C, limit {m['limit_c']:g} C, power {m['total_power_w']:.4g} W, cross-check {m['crosscheck_status']}"
            + (f" diff {m['crosscheck_diff_c']:.3g} C" if m.get("crosscheck_diff_c") is not None else "") + ")")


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
    p = sub.add_parser("thermal", help="thermal analysis: a package study file, or the thermal stage on an existing chip build")
    p.add_argument("path", help="a study .yaml file, or a chip project folder with a `thermal:` key (reads its build, no place and route)")
    p.add_argument("--pdk", help="chip project: override pdk.name of chip.yaml")
    p.add_argument("--out", help="study file: output folder (default: <study folder>/build/thermal)")
    p.add_argument("--case", help="study file: run only this case")
    p.add_argument("--no-crosscheck", action="store_true", help="skip the ngspice second method (the result then says so)")
    p.add_argument("--sync-note", metavar="FILE", help="study file: rewrite the <!-- thermal:NAME --> blocks of a markdown file")
    p.set_defaults(fn=cmd_thermal)
    sub.add_parser("doctor", help="docker and the pinned tool image are usable").set_defaults(fn=cmd_doctor)
    a = ap.parse_args(argv)
    a.runner = runner
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
