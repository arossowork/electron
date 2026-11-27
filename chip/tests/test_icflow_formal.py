"""The formal stage: keys, the .sby file, the reading of sby results, the stage with a scripted tool container and the
mapping to requirements. The real tool runs in `test_icflow_formal_slow.py` (marked slow)."""

import pytest
from conftest import edit_yaml

from icflow import settings
from icflow.core.model import active_stages
from icflow.core.specs import FormalTask
from icflow.core.validate import check_project
from icflow.pipeline import engine
from icflow.pipeline.stages import StageContext, check, formal
from icflow.pipeline.trace import trace
from icflow.tools import sby
from icflow.tools.runner import FakeRunner, RunResult

PASS_LOG = "summary: engine_0 (smtbmc yices) returned pass for basecase\nsummary: successful proof by k-induction.\nDONE (PASS, rc=0)\n"
BMC_LOG = "summary: engine_0 (smtbmc yices) returned pass\nDONE (PASS, rc=0)\n"
FAIL_LOG = ("summary: engine_0 (smtbmc yices) returned FAIL for basecase\n"
            "summary: counterexample trace [basecase]: /work/out/engine_0/trace.vcd\n"
            "summary:   failed assertion m._witness_.check_assert_108 at /project/rtl/uart_tx.v:112.30-112.61 step 10\nDONE (FAIL, rc=2)\n")
UNKNOWN_LOG = ("summary: engine_0 (smtbmc yices) returned pass for basecase\nsummary: engine_0 (smtbmc yices) returned FAIL for induction\n"
               "summary:   failed assertion m.check_assert_73 at /project/rtl/uart_tx.v:109.9-109.33\nDONE (UNKNOWN, rc=4)\n")
COVER_FAIL_LOG = ("summary: unreached cover statements:\nsummary:   m._witness_.check_cover_147 at /project/rtl/uart_tx.v:129.27-129.90\n"
                  "DONE (FAIL, rc=2)\n")


def task(mode="prove", **kw):
    return FormalTask("t", mode, kw.pop("depth", 20), **kw)


def test_sby_file_reads_the_sources_with_formal_and_sets_parameters():
    t = task(parameters={"CLKS_PER_BIT": 4, "A": 1}, depth=30)
    text = sby.sby_text(t, "uart_tx", ["/project/rtl/uart_tx.v", "/project/formal/p.sv"], ["/project/rtl", "/project/formal"])
    lines = text.splitlines()
    assert lines[:3] == ["[options]", "mode prove", "depth 30"] and "smtbmc yices" in lines
    assert "read_verilog -formal -sv -I/project/rtl -I/project/formal /project/formal/p.sv" in lines
    assert lines.index("chparam -set A 1 uart_tx") < lines.index("chparam -set CLKS_PER_BIT 4 uart_tx") < lines.index("prep -top uart_tx")
    assert sby.sby_text(task("bmc"), "m", [], []).splitlines()[1] == "mode bmc"


@pytest.mark.parametrize("mode,rc,log,status,passed", [
    ("prove", 0, PASS_LOG, "proved", True),
    ("bmc", 0, BMC_LOG, "bounded", True),
    ("cover", 0, BMC_LOG, "covered", True),
    ("prove", 2, FAIL_LOG, "failed", False),
    ("bmc", 2, FAIL_LOG, "failed", False),
    ("cover", 2, COVER_FAIL_LOG, "failed", False),
    ("prove", 4, UNKNOWN_LOG, "unverified", None),        # bounded to the depth, induction did not converge
    ("prove", 8, "", "unverified", None),
    ("prove", 16, "ERROR: Parser error\n", "error", None),
    ("prove", 3, "", "error", None),
    ("prove", 0, "", "error", None),                       # exit 0 without a PASS line is not believed
    ("prove", 0, BMC_LOG, "error", None),                  # a prove task with no proof line is not believed
])
def test_classify(mode, rc, log, status, passed):
    r = sby.classify(task(mode), rc, log)
    assert (r.status, r.passed) == (status, passed), r


def test_a_timeout_is_unverified_not_failed_or_passed():
    r = sby.classify(task(), 124, "", timed_out=True)
    assert r.status == "unverified" and "timed out" in r.detail


def test_failure_names_the_assertion_and_the_trace():
    r = sby.classify(task(), 2, FAIL_LOG)
    assert "uart_tx.v:112.30-112.61" in r.detail and "step 10" in r.detail
    assert r.messages == ["counterexample: /work/out/engine_0/trace.vcd"]


def test_induction_that_does_not_converge_says_so():
    r = sby.classify(task(depth=12), 4, UNKNOWN_LOG)
    assert "induction did not converge" in r.detail and "not a proof" in r.detail


class SbyTools:
    """Plays sby: writes out/logfile.txt and returns the exit code of the task (by name)."""
    def __init__(self, results):
        self.results, self.calls = results, []

    def run(self, argv, cwd, mounts=(), env=None, timeout=None):
        from pathlib import Path
        self.calls.append((argv, timeout))
        name = Path(argv[-1]).stem
        rc, log = self.results[name]
        out = next(Path(m.host) for m in mounts if m.container == settings.BUILD_MOUNT) / "formal" / name / "out"
        out.mkdir(parents=True, exist_ok=True)
        (out / "logfile.txt").write_text(log)
        return RunResult(rc, "", "")


GOOD = {"uart_frame_prove": (0, PASS_LOG), "uart_frame_bmc": (0, BMC_LOG), "uart_frame_cover": (0, BMC_LOG)}


def run_stage(example, results, name="uart_tx"):
    p = example(name, optional=True)
    ctx = StageContext(p, FakeRunner())
    check.run(ctx)
    ctx.runner = SbyTools(results)
    return formal.run(ctx), ctx


def test_stage_passes_when_every_task_passes(example):
    res, ctx = run_stage(example, GOOD)
    assert res.status == "pass" and res.messages == []
    assert {k: v["status"] for k, v in res.metrics["tasks"].items()} == {
        "uart_frame_prove": "proved", "uart_frame_bmc": "bounded", "uart_frame_cover": "covered"}
    assert res.metrics["tasks_run"] == 3 and res.metrics["tasks_failed"] == res.metrics["tasks_unverified"] == 0
    argv = ctx.runner.calls[0][0]
    assert argv[:3] == ["sby", "-f", "-d"] and argv[-1].endswith("/formal/uart_frame_prove/uart_frame_prove.sby")
    sby_file = (ctx.project.build_dir / "formal/uart_frame_bmc/uart_frame_bmc.sby").read_text()
    assert "mode bmc" in sby_file and "chparam -set CLKS_PER_BIT 5 uart_tx" in sby_file and "depth 90" in sby_file


def test_stage_fails_on_a_counterexample_and_keeps_the_trace_name(example):
    res, _ = run_stage(example, {**GOOD, "uart_frame_bmc": (2, FAIL_LOG)})
    assert res.status == "fail" and res.metrics["tasks_failed"] == 1
    assert "formal task uart_frame_bmc: failed" in res.messages[0]


def test_stage_is_inconclusive_when_induction_does_not_converge(example):
    res, _ = run_stage(example, {**GOOD, "uart_frame_prove": (4, UNKNOWN_LOG)})
    assert res.status == "fail" and res.metrics["tasks_unverified"] == 1 and res.metrics["tasks_failed"] == 0
    assert res.metrics["tasks"]["uart_frame_prove"]["passed"] is None
    ok, reasons = engine.verdict({"formal": {"status": "fail", "metrics": res.metrics}}, {"failing": 0, "unverified_must": 0}, ("formal",))
    assert reasons == ["formal inconclusive"]


def test_stage_error_when_sby_breaks(example):
    res, _ = run_stage(example, {**GOOD, "uart_frame_cover": (16, "ERROR: x\n")})
    assert res.status == "error"


def test_task_timeout_is_passed_to_the_runner(example):
    p = example("uart_tx", optional=True)
    edit_yaml(p / "chip.yaml", lambda d: d["formal"]["tasks"][0].update(timeout_s=77))
    ctx = StageContext(p, FakeRunner())
    check.run(ctx)
    ctx.runner = SbyTools(GOOD)
    formal.run(ctx)
    assert ctx.runner.calls[0][1] == 77 and ctx.runner.calls[1][1] == settings.DEFAULT_TIMEOUT_S


def test_requirement_follows_the_proof(example):
    project, issues = check_project(example("uart_tx", optional=True))
    assert [i for i in issues if i.severity == "error"] == []

    def row(tasks):
        t = trace(project, {"formal": {"tasks": tasks}})
        return next(r for r in t["rows"] if r["id"] == "R22")
    assert row({"uart_frame_prove": {"status": "proved", "passed": True}})["status"] == "pass"
    assert row({"uart_frame_prove": {"status": "failed", "passed": False}})["status"] == "FAIL"
    r = row({"uart_frame_prove": {"status": "unverified", "passed": None}})
    assert r["status"] == "UNVERIFIED" and "uart_frame_prove" in r["reason"]
    assert row({})["status"] == "UNVERIFIED"


def test_task_keys(example):
    p = example("uart_tx", optional=True)
    edit_yaml(p / "chip.yaml", lambda d: d["formal"]["tasks"].append({"name": "x", "mode": "sat"}))
    _, issues = check_project(p)
    assert "formal.tasks[3].mode" in [i.where for i in issues if i.severity == "error"]
    edit_yaml(p / "chip.yaml", lambda d: d["formal"]["tasks"].__setitem__(3, {"name": "uart_frame_bmc", "files": ["nope.sv"]}))
    _, issues = check_project(p)
    codes = {i.code for i in issues if i.severity == "error"}
    assert {"duplicate-id", "missing-file"} <= codes


def test_the_stage_is_on_only_with_tasks(example):
    p = example("uart_tx", optional=True)
    project, _ = check_project(p)
    assert "formal" in active_stages(project)
    edit_yaml(p / "chip.yaml", lambda d: d["formal"].pop("tasks"))
    project, _ = check_project(p)
    assert "formal" not in active_stages(project) and "equiv" in active_stages(project)


def test_properties_file_counts_for_the_project_hash(example):
    from icflow.pipeline.status import project_hash
    p = example("counter8", optional=True)
    project, _ = check_project(p)
    before = project_hash(project)
    f = p / "formal" / "counter8_props.sv"
    f.write_text(f.read_text() + "\n// changed\n")
    assert project_hash(check_project(p)[0]) != before
