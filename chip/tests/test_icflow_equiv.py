"""The equivalence check: netlist mutants, the RTLIL editing, the verdict from Yosys logs, the stage with a scripted tool
container, and the way a result maps to requirements. The real tools run in `test_icflow_equiv_slow.py` (marked slow)."""

import json

import pytest
from conftest import edit_yaml

from icflow import settings
from icflow.core.model import active_stages
from icflow.core.validate import check_project
from icflow.pipeline import engine
from icflow.pipeline.stages import StageContext, check, equiv
from icflow.pipeline.trace import trace
from icflow.tools import equiv as te
from icflow.tools import mutants
from icflow.tools.runner import FakeRunner, RunResult

NETLIST = r"""module top (clk, a, b, y);
  input clk;
  input a;
  input b;
  output y;
  wire n1;
  wire \q[0] ;
  wire q1;
  wire clknet_0_clk;
  sky130_fd_sc_hd__nand2_1 _10_ (
    .A(a),
    .B(b),
    .Y(n1)
  );
  sky130_fd_sc_hd__inv_1 _11_ (
    .A(q1),
    .Y(y)
  );
  sky130_fd_sc_hd__clkbuf_4 _12_ (
    .A(clk),
    .X(clknet_0_clk)
  );
  sky130_fd_sc_hd__dfxtp_1 _20_ (
    .CLK(clknet_0_clk),
    .D(n1),
    .Q(\q[0] )
  );
  sky130_fd_sc_hd__dfxtp_1 _21_ (
    .CLK(clknet_0_clk),
    .D(a),
    .Q(q1)
  );
  sky130_fd_sc_hd__tapvpwrvgnd_1 TAP_0 ();
endmodule
"""

GOLD_IL = r"""module \top
  wire input 1 \clk
  wire input 2 \d
  wire output 3 \y
  wire $pub@7  # \mid
  attribute \src "x.v:3"
  cell $_DFF_P_ $priv@5  # $auto$ff.cc:1:slice$9
    connect \C \clk
    connect \D \d
    connect \Q \y
  end
  cell $_NOT_ $priv@6  # $auto$o
    connect \A \d
    connect \Y $pub@7
  end
end
"""


def test_parser_finds_cells_pins_and_flops():
    cells = {c.name: c for c in mutants.parse_cells(NETLIST)}
    assert set(cells) == {"_10_", "_11_", "_12_", "_20_", "_21_", "TAP_0"}
    assert cells["_10_"].pin("B") == "b" and cells["_20_"].pin("Q") == r"\q[0]"
    assert cells["_20_"].is_flop and not cells["_10_"].is_flop
    names = [c.name for c in mutants._logic_gates(list(cells.values()))]
    assert names == ["_10_", "_11_"]                # no flop, no clock buffer, no tap cell


def test_mutants_are_deterministic_and_change_exactly_one_thing():
    a, b = mutants.make_mutants(NETLIST, 2, 1), mutants.make_mutants(NETLIST, 2, 1)
    assert [m.name for m in a] == [m.name for m in b] and a
    assert {m.kind for m in a} == {"inverted", "stuck", "swapped"}
    inv = next(m for m in a if m.kind == "inverted")
    assert "assign " in inv.text and "~mut_inv_" in inv.text and inv.text != NETLIST
    swap = next(m for m in a if m.kind == "swapped")
    assert ".D(a)" in swap.text and ".D(n1)" in swap.text
    assert swap.text.index("_20_") < swap.text.index(".D(a)") < swap.text.index("_21_")     # _20_ now takes a
    assert all("clknet" not in m.what and "TAP" not in m.what for m in a)


def test_mutants_cover_both_stuck_values_and_escaped_names():
    kinds = {m.name.split("_")[0] for m in mutants.make_mutants(NETLIST, 3, 1) if m.kind == "stuck"}
    assert kinds == {"stuck0", "stuck1"}
    esc = NETLIST.replace(".Y(n1)", r".Y(\n1[0] )")
    inv = [m for m in mutants.make_mutants(esc, 3, 1) if m.kind == "inverted" and "_10_" in m.name]
    assert inv and r"assign \n1[0] = ~mut_inv__10_;" in inv[0].text


def test_strip_unconnected_drops_physical_cells():
    clean, removed = te.strip_unconnected(NETLIST)
    assert "TAP_0" not in clean and "_20_" in clean and removed == 1


def test_rename_flops_uses_the_real_name_in_the_comment():
    out = te.rename_flops(GOLD_IL, ["$auto$ff.cc:1:slice$9"])
    assert "cell $_DFF_P_ \\flop_0" in out and "cell $_NOT_ $priv@6" in out


def test_cut_flops_makes_the_flop_ports_and_leaves_the_logic():
    renamed = te.rename_flops(GOLD_IL, ["$auto$ff.cc:1:slice$9"])
    cut = te.cut_flops(renamed)
    assert "$_DFF_P_" not in cut and "$_NOT_" in cut
    assert "wire input 100002 \\flopin_0" in cut and "wire output 100003 \\flopout_0" in cut
    assert "connect \\y \\flopin_0" in cut and "connect \\flopout_0 \\d" in cut
    assert 'attribute \\src "x.v:3"' not in cut or cut.count("attribute") == 0      # the flop's attribute went with it
    assert cut.rstrip().endswith("end")


def test_cut_flops_rejects_a_flop_without_q_or_d():
    bad = "module \\top\n  cell $_DFF_P_ \\flop_0\n    connect \\C \\clk\n  end\nend\n"
    with pytest.raises(ValueError):
        te.cut_flops(bad)


def _design(top="top", cells=None, nets=None, ports=None):
    return json.dumps({"modules": {top: {
        "ports": ports or {"clk": {"direction": "input", "bits": [2]}, "d": {"direction": "input", "bits": [3]},
                           "y": {"direction": "output", "bits": [4]}},
        "cells": cells or {"ff": {"type": "$_DFF_P_", "connections": {"C": [2], "D": [3], "Q": [4]}}},
        "netnames": nets or {"y": {"bits": [4]}}}}})


def test_plan_pairs_flops_by_net_name_and_checks_ports_and_clock():
    gold = _design()
    gate = _design(cells={"_1_": {"type": "$_DFF_P_", "connections": {"C": [2], "D": [3], "Q": [4]}}})
    plan = te.plan("top", "clk", gold, gate)
    assert plan.pairs == [("ff", "_1_")] and plan.outcome is None
    other = _design(ports={"clk": {"direction": "input", "bits": [2]}, "y": {"direction": "output", "bits": [4]}})
    assert te.plan("top", "clk", gold, other).outcome.status == "failed"          # a port is missing
    gated = _design(cells={"_1_": {"type": "$_DFF_P_", "connections": {"C": [9], "D": [3], "Q": [4]}}})
    assert "not clocked directly" in te.plan("top", "clk", gold, gated).outcome.messages[0]
    renamed = _design(cells={"_1_": {"type": "$_DFF_P_", "connections": {"C": [2], "D": [3], "Q": [4]}}},
                      nets={"zz": {"bits": [4]}})
    assert te.plan("top", "clk", gold, renamed).outcome.status == "unverified"    # no shared name: no verdict, no guess


PROVEN = "Found 61 $equiv cells in equiv:\n  Of those cells 61 are proven and 0 are unproven.\n"
UNPROVEN = ("Found 61 $equiv cells in equiv:\n  Of those cells 60 are proven and 1 are unproven.\n"
            "  Unproven $equiv cell $equiv$x: state[0] $auto$y\n")
SAT_OK = "SAT proof finished - no model found: SUCCESS!\n"
SAT_BAD = "SAT proof finished - model found: FAIL!\n"


def _gold(outputs=1):
    return te.load_design(_design(ports={"clk": {"direction": "input", "bits": [2]},
                                         "y": {"direction": "output", "bits": list(range(4, 4 + outputs))}}), "top")


@pytest.mark.parametrize("log,rc,status", [
    (PROVEN + SAT_OK, 0, "proved"),
    (UNPROVEN + SAT_BAD, 0, "failed"),                  # the cut miter found a difference
    (PROVEN + SAT_BAD, 0, "failed"),                    # method A alone is not trusted to say equal
    (UNPROVEN + SAT_OK, 0, "unverified"),               # the two methods disagree
    (PROVEN, 0, "unverified"),                          # the SAT run did not finish
    (PROVEN + "ERROR: No matching port in gold module was found for x\n", 1, "unverified"),
    ("", 0, "error"),
    (PROVEN + SAT_OK, 1, "error"),
])
def test_judge_never_calls_a_netlist_equal_unless_both_methods_say_so(log, rc, status):
    assert te.judge(_gold(), log, rc).status == status


def test_judge_needs_a_comparison_point_for_every_output_bit():
    few = "Found 1 $equiv cells in equiv:\n  Of those cells 1 are proven and 0 are unproven.\n"
    assert te.judge(_gold(outputs=4), few + SAT_OK).status == "unverified"


def test_a_constant_hole_in_method_a_is_not_a_pass():
    # method A proved every pair, but the cut miter found a difference (a stuck-at fault drops a pair in `equiv_make`)
    assert te.judge(_gold(), PROVEN + SAT_BAD).status == "failed"


class EquivTools:
    """Plays yosys: phase 1 writes the JSON and RTLIL files, phase 2 writes a log. `proof` is the phase 2 log."""

    def __init__(self, proof=PROVEN + SAT_OK, gate_net=4):
        self.proof, self.gate_net, self.calls = proof, gate_net, []

    def run(self, argv, cwd, mounts=(), env=None, timeout=None):
        self.calls.append(argv)
        script = argv[-1]
        work = __import__("pathlib").Path(next(m.host for m in mounts if m.container == settings.BUILD_MOUNT)) / "/".join(
            cwd.split("/")[len(settings.BUILD_MOUNT.split("/")):])
        work.mkdir(parents=True, exist_ok=True)
        if script.endswith("prepare.ys"):
            ports = {"clk": {"direction": "input", "bits": [2]}, "start": {"direction": "input", "bits": [3]},
                     "tx": {"direction": "output", "bits": [self.gate_net]}}
            (work / "gold.json").write_text(_design("uart_tx", ports=ports))
            (work / "gate.json").write_text(_design("uart_tx", ports=ports, cells={
                "_9_": {"type": "$_DFF_P_", "connections": {"C": [2], "D": [3], "Q": [4]}}}))
            (work / "gold.il").write_text(GOLD_IL.replace("$auto$ff.cc:1:slice$9", "ff"))
            (work / "gate.il").write_text(GOLD_IL.replace("$auto$ff.cc:1:slice$9", "_9_"))
        else:
            (work / "equiv.ys.log").write_text(self.proof)
        return RunResult(0, "", "")


def _with_netlists(p):
    run = p / "build" / "sky130A" / settings.RUNS_DIR / settings.RUN_TAG
    (run / "final" / "nl").mkdir(parents=True)
    (run / "05-yosys-synthesis").mkdir(parents=True)
    (run / "final" / "nl" / "uart_tx.nl.v").write_text(NETLIST)
    (run / "05-yosys-synthesis" / "uart_tx.nl.v").write_text(NETLIST)


def run_stage(example, tools=None, **opts):
    p = example("uart_tx", optional=True)
    _with_netlists(p)
    ctx = StageContext(p, FakeRunner())
    check.run(ctx)
    ctx.runner = tools or EquivTools(**opts)
    return equiv.run(ctx), ctx


def test_stage_proves_both_netlists(example):
    res, ctx = run_stage(example)
    assert res.status == "pass", res.messages
    assert res.metrics["netlists_compared"] == 2 and res.metrics["mismatches"] == 0
    assert res.metrics["netlists"]["final"]["status"] == "proved"
    assert any("prepare.ys" in c[-1] for c in ctx.runner.calls)


def test_stage_fails_on_a_difference_and_names_the_netlist(example):
    res, _ = run_stage(example, proof=UNPROVEN + SAT_BAD)
    assert res.status == "fail" and res.metrics["mismatches"] == 2
    assert "equiv synth netlist: failed" in res.messages[0]


def test_stage_is_inconclusive_not_passed_when_the_sat_run_does_not_finish(example):
    res, _ = run_stage(example, proof=PROVEN)
    assert res.status == "fail" and res.metrics["unverified"] == 2 and res.metrics["mismatches"] == 0
    assert res.metrics["netlists"]["synth"]["passed"] is None


def test_stage_errors_when_a_netlist_is_missing(example):
    p = example("uart_tx", optional=True)
    ctx = StageContext(p, FakeRunner())
    check.run(ctx)
    res = equiv.run(ctx)
    assert res.status == "error" and "missing" in res.messages[0]


def test_stage_reports_a_port_difference_without_running_the_proof(example):
    class Tools(EquivTools):
        def run(self, argv, cwd, mounts=(), env=None, timeout=None):
            r = super().run(argv, cwd, mounts, env, timeout)
            return r
    tools = Tools()
    p = example("uart_tx", optional=True)
    _with_netlists(p)
    ctx = StageContext(p, FakeRunner())
    check.run(ctx)
    ctx.runner = tools
    # the scripted gate side has the same ports, so make the reference different: rename an output on the gold side
    orig = tools.run

    def run(argv, cwd, mounts=(), env=None, timeout=None):
        r = orig(argv, cwd, mounts, env, timeout)
        if argv[-1].endswith("prepare.ys"):
            work = p / "build" / "sky130A" / "equiv"
            for d in work.iterdir():
                g = d / "gold.json"
                if g.is_file():
                    g.write_text(g.read_text().replace('"tx"', '"txx"'))
        return r
    tools.run = run
    res = equiv.run(ctx)
    assert res.status == "fail" and res.metrics["mismatches"] == 2
    assert not any(c[-1].endswith("equiv.ys") for c in tools.calls)


def test_requirement_is_verified_only_by_a_proof(example):
    p = example("uart_tx", optional=True)
    project, issues = check_project(p)
    assert [i for i in issues if i.severity == "error"] == []
    def row(netlists):
        t = trace(project, {"equiv": {"netlists": netlists}})
        return next(r for r in t["rows"] if r["id"] == "R21")
    proved = {"status": "proved", "passed": True}
    assert row({"synth": proved, "final": proved})["status"] == "pass"
    assert row({"synth": proved, "final": proved})["method"] == "formal"
    assert row({"synth": proved, "final": {"status": "failed", "passed": False}})["status"] == "FAIL"
    inconclusive = row({"synth": proved, "final": {"status": "unverified", "passed": None}})
    assert inconclusive["status"] == "UNVERIFIED" and "final: unverified" in inconclusive["reason"]
    assert row({})["status"] == "UNVERIFIED"                      # no result yet


def test_verdict_says_inconclusive_for_a_proof_that_did_not_finish():
    stages = {"equiv": {"status": "fail", "metrics": {"mismatches": 0, "unverified": 1}}}
    ok, reasons = engine.verdict(stages, {"failing": 0, "unverified_must": 0}, ("equiv",))
    assert not ok and reasons == ["equiv inconclusive"]
    stages["equiv"]["metrics"] = {"mismatches": 1, "unverified": 1}
    assert engine.verdict(stages, {"failing": 0, "unverified_must": 0}, ("equiv",))[1] == ["equiv failed"]


def test_formal_equiv_keys(example):
    p = example("uart_tx", optional=True)
    edit_yaml(p / "chip.yaml", lambda d: d["formal"]["equiv"].update(netlists=["synth", "gds"]))
    _, issues = check_project(p)
    assert "formal.equiv.netlists" in [i.where for i in issues if i.severity == "error"]
    edit_yaml(p / "chip.yaml", lambda d: d["formal"]["equiv"].update(netlists=["synth"], verifies=["R99"]))
    _, issues = check_project(p)
    assert any(i.severity == "error" for i in issues)


def test_a_project_without_formal_has_no_equiv_stage(example):
    project, _ = check_project(example("uart_tx"))
    assert "equiv" not in active_stages(project)
    asked, _ = check_project(example("counter8", optional=True))
    assert "equiv" in active_stages(asked) and "formal" not in active_stages(asked)
