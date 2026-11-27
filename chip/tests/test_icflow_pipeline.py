"""Stage framework, limits, verdict, trace, report and the CLI, with the FakeRunner and no docker."""

import json
import shutil

import pytest
from conftest import edit_yaml

from icflow.cli import main
from icflow.core.model import ALL_STAGE_NAMES, STAGE_NAMES, Limit
from icflow.core.validate import check_project
from icflow.pipeline import engine
from icflow.pipeline.limits import evaluate_limits, lookup
from icflow.pipeline.report import render
from icflow.pipeline.result import ERROR, FAIL, PASS, StageResult
from icflow.pipeline.stages import Stage, default_stages
from icflow.pipeline.trace import trace
from icflow.tools.runner import DockerRunner, FakeRunner, Mount, RunResult

GOOD = {"sim": {"tests": {"counter8_rtl": {"passed": True}}},
        "sta": {"setup_slack_ns": 1.5, "hold_slack_ns": 0.2, "max_slew_violations": 0, "max_cap_violations": 0},
        "signoff": {"drc_violations": 0, "lvs_mismatches": 0, "tests": {"counter8_gate": {"passed": True}}}}


def passing_stages():
    """Every tool stage passes with metrics that satisfy the counter8 requirements."""
    def mk(name):
        return Stage(name, lambda ctx, n=name: StageResult(n, PASS, metrics=GOOD.get(n, {})))
    return tuple(s if s.name == "check" else mk(s.name) for s in default_stages())


def run(path, until="gds", stages=None, runner=None, pdk=None):
    return engine.run_pipeline(path, runner or FakeRunner(), until, pdk, stages)


def test_default_stages_in_order():
    assert [n for n in STAGE_NAMES] == ["check", "sim", "synth", "pnr", "sta", "signoff", "gds"]
    assert [s.name for s in default_stages()] == list(ALL_STAGE_NAMES) == \
        ["check", "sim", "formal", "fpga", "synth", "pnr", "sta", "thermal", "spice", "signoff", "equiv", "gds"]


def test_build_stops_at_the_first_failed_stage(example):
    p = example()
    st = run(p)                           # the fake runner prints no PASS line: the sim stage fails
    by = {s["stage"]: s for s in st["stages"]}
    assert by["check"]["status"] == PASS and by["sim"]["status"] == FAIL
    assert "no PASS line" in by["sim"]["messages"][0] and "wall_s" in by["sim"]
    assert all(by[n]["status"] == "skipped" and "wall_s" not in by[n] for n in STAGE_NAMES[2:])
    assert not st["verdict"]["ok"] and "sim failed" in st["verdict"]["reasons"]
    assert (p / "build/sky130A/status.json").is_file() and (p / "build/sky130A/REPORT.md").is_file()


def test_until_and_stop_on_fail(example):
    p = example()
    calls = []
    def rec(name, status):
        return Stage(name, lambda ctx: (calls.append(name), StageResult(name, status))[1])
    base = default_stages()[:1]
    stages = base + (rec("sim", PASS), rec("synth", FAIL), rec("pnr", PASS))
    st = run(p, "pnr", stages)
    assert calls == ["sim", "synth"]
    assert [s["status"] for s in st["stages"][:4]] == [PASS, PASS, FAIL, "skipped"]
    calls.clear()
    run(p, "sim", stages)
    assert calls == ["sim"]
    with pytest.raises(ValueError):
        run(p, "nope")


def test_crashing_stage_is_an_error_result(example):
    def boom(ctx):
        raise RuntimeError("tool exploded")
    st = run(example(), "sim", default_stages()[:1] + (Stage("sim", boom),))
    assert st["stages"][1]["status"] == ERROR and "tool exploded" in st["stages"][1]["messages"][0]


def test_invalid_project_stops_at_check_and_still_writes_status(example):
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: d.update(top="nope"))
    st = run(p, "gds", pdk="gf180mcuD")
    assert st["stages"][0]["status"] == FAIL and st["stages"][1]["status"] == "skipped"
    assert (p / "build/gf180mcuD/REPORT.md").is_file()
    (p / "chip.yaml").write_text("name: [")
    run(p)
    assert (p / "build/_unresolved/status.json").is_file()


def test_pdk_override_builds_into_its_own_directory(example):
    p = example()
    run(p, "check", pdk="gf180mcuD")
    run(p, "check")
    assert (p / "build/gf180mcuD/status.json").is_file() and (p / "build/sky130A/status.json").is_file()
    assert json.loads((p / "build/gf180mcuD/status.json").read_text())["pdk"] == "gf180mcuD"


def test_pass_needs_every_stage_and_every_must(example):
    p = example()
    st = run(p, stages=passing_stages())
    assert st["verdict"] == {"ok": True, "reasons": []}
    assert st["requirements"]["covered"] == 7
    shutil.rmtree(p / "build")                                   # no earlier build to keep results from
    partial = run(p, "sta", stages=passing_stages())            # all green, but later stages did not run
    assert not partial["verdict"]["ok"] and "stages not run: signoff, gds" in partial["verdict"]["reasons"][0]


# ---- --until keeps the later results only while their inputs are unchanged -----------------------------------------

def counting_stages(counts, sta_slack=1.5):
    """passing_stages that count their runs and let a test change the sta result."""
    def mk(name):
        def fn(ctx, n=name):
            counts[n] = counts.get(n, 0) + 1
            m = dict(GOOD.get(n, {}))
            if n == "sta":
                m["setup_slack_ns"] = sta_slack
            return StageResult(n, PASS, metrics=m)
        return Stage(name, fn)
    return tuple(s if s.name == "check" else mk(s.name) for s in default_stages())


def test_until_keeps_later_results_when_project_and_earlier_results_are_unchanged(example):
    p = example()
    counts: dict = {}
    full = run(p, stages=counting_stages(counts))
    assert full["verdict"]["ok"]
    part = run(p, "sta", stages=counting_stages(counts))
    by = {s["stage"]: s for s in part["stages"]}
    assert counts == {"sim": 2, "synth": 2, "pnr": 2, "sta": 2, "signoff": 1, "gds": 1}       # signoff and gds did not run
    assert part["verdict"]["ok"] and part["until"] == "sta"
    assert by["signoff"]["carried"] and by["gds"]["carried"] and "carried" not in by["sta"]
    assert "carried over" in by["signoff"]["messages"][0]
    assert "[carried over from the previous build]" in render(None, part)
    assert by["signoff"]["metrics"] == full["stages"][5]["metrics"]


def test_until_drops_later_results_when_an_earlier_result_changed(example):
    p = example()
    run(p, stages=counting_stages({}))
    part = run(p, "sta", stages=counting_stages({}, sta_slack=0.7))      # the sta result differs from the stored one
    by = {s["stage"]: s for s in part["stages"]}
    assert by["signoff"]["status"] == "skipped" and by["gds"]["status"] == "skipped" and "carried" not in by["gds"]
    assert not part["verdict"]["ok"] and "stages not run: signoff, gds" in part["verdict"]["reasons"][0]


def test_until_drops_later_results_when_the_project_changed(example):
    p = example()
    run(p, stages=counting_stages({}))
    edit_yaml(p / "chip.yaml", lambda d: d["clocks"][0].update(period_ns=15))
    part = run(p, "sta", stages=counting_stages({}))
    assert {s["stage"]: s["status"] for s in part["stages"]}["signoff"] == "skipped"
    (p / "rtl/counter8.v").write_text((p / "rtl/counter8.v").read_text() + "\n// changed\n")
    run(p, stages=counting_stages({}))
    (p / "rtl/counter8.v").write_text((p / "rtl/counter8.v").read_text() + "\n// changed again\n")
    assert {s["stage"]: s["status"] for s in run(p, "synth", stages=counting_stages({}))["stages"]}["gds"] == "skipped"


def test_until_never_carries_a_stage_that_was_not_run_before(example):
    p = example()
    run(p, "pnr", stages=counting_stages({}))                           # first build stops at pnr
    part = run(p, "synth", stages=counting_stages({}))
    by = {s["stage"]: s for s in part["stages"]}
    assert by["pnr"]["carried"] and by["sta"]["status"] == "skipped" and not part["verdict"]["ok"]


def test_failing_limit_fails_the_requirement_and_the_verdict(example):
    p = example()
    bad = dict(GOOD, sta={"setup_slack_ns": -0.3, "hold_slack_ns": 0.2})
    stages = tuple(Stage(s.name, (lambda ctx, n=s.name: StageResult(n, PASS, metrics=bad.get(n, {})))) if s.name != "check" else s
                   for s in default_stages())
    st = run(p, stages=stages)
    assert st["requirements"]["failing"] == 1 and not st["verdict"]["ok"]
    assert "requirements not all verified" in st["verdict"]["reasons"]


def test_unverified_should_does_not_fail_the_verdict(example):
    p = example()
    good = {k: v for k, v in GOOD.items()}
    good["signoff"] = {"drc_violations": 0, "lvs_mismatches": 0}     # gate test (R6, should) has no result
    stages = tuple(Stage(s.name, (lambda ctx, n=s.name: StageResult(n, PASS, metrics=good.get(n, {})))) if s.name != "check" else s
                   for s in default_stages())
    st = run(p, stages=stages)
    assert st["requirements"]["unverified"] == 1 and st["verdict"]["ok"]


def test_limits_and_lookup():
    res = {"sta": {"setup_slack_ns": 0.0, "a": {"b": 3}}, "signoff": {"flag": True}}
    assert lookup(res, "sta.setup_slack_ns") == 0.0 and lookup(res, "sta.a.b") == 3
    assert lookup(res, "sta.missing") is None and lookup(res, "pnr.x") is None
    assert lookup(res, "signoff.flag") is None           # a bool is not a number
    rows = evaluate_limits([Limit("s", "sta.setup_slack_ns", min=0), Limit("t", "sta.a.b", max=2),
                            Limit("u", "pnr.area", max=1)], res)
    assert [r["ok"] for r in rows] == [True, False, None]
    assert Limit("x", "sta.k", min=1, max=2).bound_text() == ">= 1 and <= 2"


def test_trace_matrix_and_manual_evidence(example):
    p = example()
    edit_yaml(p / "requirements.yaml", lambda d: d["requirements"].append(
        {"id": "R10", "priority": "must", "verification": "inspection", "text": "pinout reviewed",
         "evidence": {"status": "pass", "artifact": "notes/review.md"}}))
    project, _ = check_project(p)
    t = trace(project, {n: m for n, m in GOOD.items()})
    status = {r["id"]: r["status"] for r in t["rows"]}
    assert status["R1"] == status["R3"] == "pass" and status["R10"] == "UNVERIFIED"
    assert [r["id"] for r in t["rows"]][-1] == "R10"                   # natural order: R10 after R6
    (p / "notes").mkdir()
    (p / "notes/review.md").write_text("reviewed\n")
    assert {r["id"]: r["status"] for r in trace(project, GOOD)["rows"]}["R10"] == "inspection"
    assert trace(project, {})["covered"] == 1                           # nothing built: only the record counts


def test_report_is_deterministic(example):
    p = example()
    run(p, stages=passing_stages())
    a = (p / "build/sky130A/REPORT.md").read_bytes(), (p / "build/sky130A/status.json").read_bytes()
    run(p, stages=passing_stages())
    assert a == ((p / "build/sky130A/REPORT.md").read_bytes(), (p / "build/sky130A/status.json").read_bytes())
    text = a[0].decode()
    assert "Verdict: PASS" in text and "setup_slack: sta.setup_slack_ns = 1.5, need >= 0: ok" in text
    project, _ = check_project(p)
    assert render(project, json.loads(a[1])) == text


def test_fake_runner_scripting_and_docker_command(tmp_path):
    fr = FakeRunner(default=RunResult(0, "ok", "")).on(["yosys"], RunResult(3, "", "bad")).on(["yosys", "-V"], RunResult(0, "v", ""))
    assert fr.run(["yosys", "-V"], "/w").stdout == "v"
    assert fr.run(["yosys", "x"], "/w", env={"B": "1", "A": "2"}).returncode == 3
    assert fr.run(["other"], "/w").stdout == "ok"
    assert [c.argv[0] for c in fr.calls] == ["yosys", "yosys", "other"] and fr.calls[1].env == (("A", "2"), ("B", "1"))
    cmd = DockerRunner().command(["ls"], "/w", [Mount(tmp_path, "/d", True)], {"K": "v"})
    assert cmd[:3] == ["docker", "run", "--rm"] and f"{tmp_path}:/d:ro" in cmd and cmd[-1] == "ls" and "K=v" in cmd


def test_cli(example, capsys):
    p = example("uart_tx")
    assert main(["check", str(p)]) == 0
    assert main(["build", str(p), "--until", "check"]) == 1       # only check ran: not a PASS
    assert main(["build", str(p)], runner=FakeRunner()) == 1
    out = capsys.readouterr().out
    assert "[sim] FAIL: test uart_tx_rtl failed: no PASS line in the output" in out and "Verdict: FAIL" in out
    assert main(["trace", str(p)]) == 0
    assert "coverage 0/8 verified" in capsys.readouterr().out
    (p / "build/sky130A/REPORT.md").unlink()
    assert main(["report", str(p)]) == 0 and (p / "build/sky130A/REPORT.md").is_file()
    assert main(["trace", str(p), "--pdk", "gf180mcuD"]) == 0
    assert "no build results yet" in capsys.readouterr().out
    edit_yaml(p / "chip.yaml", lambda d: d.update(top="nope"))
    assert main(["check", str(p)]) == 1
    assert main(["trace", str(p)]) == 1 and main(["report", str(p)]) == 1


def test_stale_results_are_ignored(example, capsys):
    p = example()
    run(p, stages=passing_stages())
    (p / "rtl/counter8.v").write_text((p / "rtl/counter8.v").read_text() + "\n// edited\n")
    assert main(["trace", str(p)]) == 0
    out = capsys.readouterr().out
    assert "stale" in out and "coverage 0/7" in out


def test_hwflow_never_imports_icflow():
    from pathlib import Path
    root = Path(__file__).resolve().parents[2] / "src" / "hwflow"
    import re
    pat = re.compile(r"^\s*(from|import)\s+icflow\b", re.M)
    assert not [f for f in root.rglob("*.py") if pat.search(f.read_text())]
