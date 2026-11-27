"""equiv (optional stage, key `formal.equiv`): the RTL against the synthesized netlist and against the netlist after place
and route, with Yosys. The method and its limits are in `icflow/tools/equiv.py` and `docs/chip-flow.md`. A method is only
trusted when `selftest` (below, and `icflow equiv-selftest`) shows that it fails every mutant of a netlist and passes the
true one.

Metrics: netlists.<synth|final>.{status, passed, detail, points, unproven}, netlists_compared, mismatches, unverified.
Status of the stage: pass when every netlist is proved; fail when one differs or is inconclusive (the message says which:
an inconclusive netlist is never counted as verified); error when a tool broke or a netlist is missing."""

from __future__ import annotations

import json
from pathlib import Path

from ... import settings
from ...tools import equiv as te
from ...tools import librelane, mutants
from ...tools.runner import Mount, ToolUnavailable
from ..result import ERROR, FAIL, PASS, StageResult

OUT = "equiv"


def netlist_path(project, label: str) -> Path | None:
    """Host path of the netlist `label` ('synth': after synthesis, 'final': after place and route), or None."""
    run = project.build_dir / settings.RUNS_DIR / settings.RUN_TAG
    if label == "final":
        p = run / "final" / "nl" / f"{project.top}.nl.v"
        return p if p.is_file() else None
    hits = sorted(run.glob(f"*-yosys-synthesis/{project.top}.nl.v"))
    return hits[0] if hits else None


def container(project, host: Path) -> str:
    return f"{settings.BUILD_MOUNT}/{host.relative_to(project.build_dir).as_posix()}"


def _prepare(project, label: str, netlist: Path) -> str:
    """Write the netlist (physical-only cells removed) next to its check; returns its container path."""
    work = project.build_dir / OUT / label
    work.mkdir(parents=True, exist_ok=True)
    clean, _ = te.strip_unconnected(netlist.read_text())
    (work / "netlist.v").write_text(clean)
    return f"{settings.BUILD_MOUNT}/{OUT}/{label}/netlist.v"


def check_netlist(runner, project, label: str, netlist: Path, reference: Path | None = None) -> te.Outcome:
    """Compare a netlist file (inside build/<pdk>/) with the RTL of the project, or with another netlist (`reference`:
    the synthesized netlist, for the netlist after place and route). Writes build/<pdk>/equiv/<label>/."""
    info = librelane.pdk_info(project)
    lib = te.liberty_path(project.pdk.name, project.pdk.cell_library or info.cell_library)
    work_rel = f"{OUT}/{label}"
    work = project.build_dir / work_rel
    work.mkdir(parents=True, exist_ok=True)
    w = f"{settings.BUILD_MOUNT}/{work_rel}"
    gate = _prepare(project, label, netlist)
    if reference is None:
        gold_kind = "rtl"
        gold = [f"{settings.PROJECT_MOUNT}/{f}" for f in project.source_files]
    else:
        gold_kind, gold = "netlist", [_prepare(project, f"{label}-reference", reference)]
    includes = sorted({f"{settings.PROJECT_MOUNT}/{Path(f).parent.as_posix()}" for f in project.source_files})
    mounts = [Mount(project.dir, settings.PROJECT_MOUNT, read_only=True), Mount(project.build_dir, settings.BUILD_MOUNT)]
    clock = project.clocks[0].port

    def yosys(name: str, text: str) -> tuple[object, str]:
        (work / name).write_text(text)
        res = runner.run(["sh", "-c", f"zcat {lib} > {w}/cells.lib && yosys -q -l {w}/{name}.log {w}/{name}"], w, mounts,
                         timeout=settings.DEFAULT_TIMEOUT_S)
        log_file = work / f"{name}.log"
        return res, (log_file.read_text(errors="replace") if log_file.is_file() else res.stdout + res.stderr)

    for stale in ("gold.json", "gate.json", "gold.il", "gate.il", "gold_x.il", "gate_x.il", "gold_c.il", "gate_c.il"):
        (work / stale).unlink(missing_ok=True)
    res, log = yosys("prepare.ys", te.prepare_script(project.top, gold_kind, gold, gate, includes, w))
    if res.timed_out:
        return te.Outcome("error", "Yosys timed out")
    if res.returncode != 0 or not (work / "gold.json").is_file() or not (work / "gate.il").is_file():
        errs = [ln for ln in (res.stderr + "\n" + res.stdout + "\n" + log).splitlines() if "ERROR" in ln][:3]
        return te.Outcome("error", f"Yosys stopped (exit {res.returncode})", messages=errs or [f"see {work_rel}/prepare.ys.log"])
    plan = te.plan(project.top, clock, (work / "gold.json").read_text(), (work / "gate.json").read_text())
    if plan.outcome is not None:
        return plan.outcome
    for side, idx in (("gold", 0), ("gate", 1)):
        renamed = te.rename_flops((work / f"{side}.il").read_text(), [p[idx] for p in plan.pairs])
        (work / f"{side}_x.il").write_text(renamed)
        try:
            (work / f"{side}_c.il").write_text(te.cut_flops(renamed))
        except ValueError as e:
            return te.Outcome("error", f"cannot cut the flip-flops of the {side} design: {e}")
    res, log = yosys("equiv.ys", te.equiv_script(w))
    if res.timed_out:
        return te.Outcome("error", "Yosys timed out")
    return te.judge(plan.gold, log, res.returncode)


def check_final(runner, project, synth: Path, final: Path, label: str = "final", rtl: te.Outcome | None = None) -> te.Outcome:
    """The netlist after place and route against the RTL, in two proofs: RTL against the synthesized netlist (flip-flops
    pair by register name) and the synthesized against the final netlist (flip-flops pair by instance name, which place and
    route keeps). `rtl` is the first proof when the caller has it. Equal in both steps means equal end to end."""
    first = rtl if rtl is not None else check_netlist(runner, project, f"{label}-rtl", synth)
    second = check_netlist(runner, project, label, final, reference=synth)
    detail = f"RTL to synthesized netlist: {first.status}; synthesized to final netlist: {second.status}"
    msgs = [f"RTL to synthesized netlist: {m}" for m in first.messages] + [f"synthesized to final netlist: {m}" for m in second.messages]
    for status in ("error", "failed", "unverified"):
        if status in (first.status, second.status):
            bad = first if first.status == status else second
            return te.Outcome(status, f"{detail} ({bad.detail})", bad.points, bad.unproven, msgs)
    return te.Outcome("proved", detail, second.points, 0)


def _outcome(rec: dict) -> te.Outcome:
    return te.Outcome(rec["status"], rec["detail"], rec["points"], rec["unproven"])


def _record(o: te.Outcome) -> dict:
    return {"status": o.status, "passed": o.passed, "detail": o.detail, "points": o.points, "unproven": o.unproven}


def run(ctx) -> StageResult:
    project = ctx.project
    spec = project.formal.equiv
    results: dict[str, dict] = {}
    msgs: list[str] = []
    arts: list[str] = []
    try:
        for label in spec.netlists:
            path = netlist_path(project, label)
            if path is None:
                return StageResult("equiv", ERROR, {"netlists": results}, arts,
                                   [f"equiv: the {label} netlist of the flow is missing (run the stages before this one)"])
            if label == "final":
                synth = netlist_path(project, "synth")
                if synth is None:
                    return StageResult("equiv", ERROR, {"netlists": results}, arts, ["equiv: the synthesized netlist is missing"])
                done = results.get("synth")
                o = check_final(ctx.runner, project, synth, path, rtl=_outcome(done) if done else None)
            else:
                o = check_netlist(ctx.runner, project, label, path)
            results[label] = _record(o)
            arts += [f"{OUT}/{label}/equiv.ys.log", f"{OUT}/{label}/equiv.ys"]
            if o.status != "proved":
                msgs.append(f"equiv {label} netlist: {o.status}: {o.detail}")
                msgs += [f"  {m}" for m in o.messages]
    except ToolUnavailable as e:
        return StageResult("equiv", ERROR, {"netlists": results}, arts, [f"tool container unavailable: {e}"])
    failed = sum(r["status"] == "failed" for r in results.values())
    unver = sum(r["status"] == "unverified" for r in results.values())
    broken = any(r["status"] == "error" for r in results.values())
    metrics = {"netlists": results, "netlists_compared": len(results), "mismatches": failed, "unverified": unver}
    return StageResult("equiv", ERROR if broken else PASS if not (failed or unver) else FAIL, metrics, arts, msgs)


def selftest(runner, project, per_kind: int = 3, seed: int = 1, labels: tuple[str, ...] | None = None) -> dict:
    """Prove the method on this project: the true netlist must be proved and every mutant must fail. Writes
    build/<pdk>/equiv/selftest.json and returns it. `accepted` is true only when both hold for every netlist."""
    report: dict = {"project": project.name, "pdk": project.pdk.name, "seed": seed, "netlists": {}}
    for label in labels or ("synth", "final"):
        path = netlist_path(project, label)
        if path is None:
            continue
        synth = netlist_path(project, "synth")
        rtl = check_netlist(runner, project, "synth-true", synth) if label == "final" and synth else None
        true = check_final(runner, project, synth, path, "final-true", rtl) if label == "final" else \
            check_netlist(runner, project, f"{label}-true", path)
        entry = {"true": _record(true), "mutants": {}}
        for m in mutants.make_mutants(path.read_text(), per_kind, seed):
            mpath = project.build_dir / OUT / "mutants" / label / f"{m.name}.nl.v"
            mpath.parent.mkdir(parents=True, exist_ok=True)
            mpath.write_text(m.text)
            o = (check_final(runner, project, synth, mpath, f"{label}-{m.name}", rtl) if label == "final"
                 else check_netlist(runner, project, f"{label}-{m.name}", mpath))
            entry["mutants"][m.name] = {**_record(o), "kind": m.kind, "what": m.what}
        # caught: the check did not call the mutant equivalent. `differs`: it also found the difference (a complete
        # state correspondence); the others are "not proven", which is FAIL for the stage but not a proof of a difference.
        entry["caught"] = sum(r["status"] in ("failed", "unverified") for r in entry["mutants"].values())
        entry["differs"] = sum(r["status"] == "failed" for r in entry["mutants"].values())
        entry["accepted"] = true.status == "proved" and entry["caught"] == len(entry["mutants"]) > 0
        report["netlists"][label] = entry
    report["accepted"] = bool(report["netlists"]) and all(e["accepted"] for e in report["netlists"].values())
    (project.build_dir / OUT).mkdir(parents=True, exist_ok=True)
    (project.build_dir / OUT / "selftest.json").write_text(json.dumps(report, indent=1, sort_keys=True) + "\n")
    return report
