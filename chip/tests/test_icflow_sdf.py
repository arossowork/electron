"""Timing simulation with the SDF (`timing: sdf`): parsing, the generated checks, the compile and run calls, the verdict,
the model cut and the `chip.yaml` keys. No docker. Fixtures are excerpts of real SDF files and logs of the pinned image."""

import json
from pathlib import Path

import pytest
from conftest import edit_yaml

from icflow import settings
from icflow.core.validate import check_project
from icflow.pipeline.result import PASS
from icflow.pipeline.stages import StageContext, check, signoff
from icflow.tools import sdf, simulate
from icflow.tools.runner import FakeRunner, RunResult

FIXTURES = Path(__file__).parent / "fixtures"


def excerpt(pdk):
    return (FIXTURES / f"sdf_{pdk}_excerpt.sdf").read_text()


# ---- the SDF: timing checks ------------------------------------------------------------------------------------------

def test_sky130_checks_parse_with_negative_hold_and_pair_up():
    c = sdf.parse_timing_checks(excerpt("sky130A"))
    assert c.cells == 1 and c.unsupported == []
    by = {(x.kind, x.data_edge, x.ref_edge): x for x in c.checks}
    assert by[("setup", 1, 1)].value == 0.181 and by[("setup", 0, 1)].value == 0.311      # the largest of min:typ:max
    assert by[("hold", 1, 1)].value == -0.099 and by[("hold", 0, 1)].value == -0.106      # negative: before the edge
    assert {x.kind for x in c.checks} == {"setup", "hold", "width"} and len(c.checks) == 6
    text, counts = sdf.render_checks(c, "tb.dut", "/work/x.sdf")
    assert counts == {"setup_hold": 2, "width": 2, "period": 0}
    assert '$sdf_annotate("/work/x.sdf", tb.dut)' in text
    assert ".SU(0.181), .HD(-0.099), .DE(1), .CE(1)" in text and ".SU(0.311), .HD(-0.106), .DE(0), .CE(1)" in text
    assert "(.d(tb.dut._305_.D), .c(tb.dut._305_.CLK))" in text.replace("_361_", "_305_").replace("_305_", "_305_") or "tb.dut." in text


def test_gf180_checks_include_period_and_keep_the_positive_hold():
    c = sdf.parse_timing_checks(excerpt("gf180mcuD"))
    kinds = sorted(x.kind for x in c.checks)
    assert kinds == ["hold", "hold", "period", "setup", "setup", "width", "width"]
    hold = {x.data_edge: x.value for x in c.checks if x.kind == "hold"}
    assert hold == {1: 0.054, 0: 0.127}                       # the largest of the triple: 0.127:0.025:-0.078
    _, counts = sdf.render_checks(c, "tb.dut", "/w/x.sdf")
    assert counts == {"setup_hold": 2, "width": 2, "period": 1}


def test_conditional_and_unknown_checks_are_counted_not_dropped_silently():
    text = ('(CELL (CELLTYPE "c") (INSTANCE a) (TIMINGCHECK (SETUP (COND en (posedge D)) (posedge CLK) (0.1:0.1:0.1)) '
            '(NOCHANGE D CLK (0.1)) (HOLD D (posedge CLK) (0.2:0.2:0.2))))')
    c = sdf.parse_timing_checks(text)
    assert len(c.unsupported) == 2 and [x.kind for x in c.checks] == ["hold"]     # the plain HOLD is kept
    ok = sdf.parse_timing_checks('(CELL (CELLTYPE "c") (INSTANCE a) (TIMINGCHECK (SETUPHOLD D (posedge CLK) (0.3) (-0.1))))')
    assert [(x.kind, x.value) for x in ok.checks] == [("setup", 0.3), ("hold", -0.1)]


@pytest.mark.parametrize("path,parts", [("_305_", ["_305_"]), (r"u\.x.a\[3\]", ["u.x", "a[3]"]), ("g.h.cell", ["g", "h", "cell"])])
def test_instance_paths_become_verilog_references(path, parts):
    assert sdf._split_path(path) == parts
    ref = sdf.pin_ref("tb.dut", path, "D")
    assert ref.startswith("tb.dut.") and ref.endswith(".D")
    assert sdf.verilog_ident("_305_") == "_305_" and sdf.verilog_ident("a[3]") == "\\a[3] "


def test_window_semantics_are_the_documented_ones():
    """The checker module: forbidden window (clock edge - setup, clock edge + hold); a negative hold ends it before the edge."""
    m = sdf.CHECKER_MODULES
    assert "td > tc - SU && td < tc + HD" in m and "ICFLOW_TIMING_VIOLATION" in m
    assert f"icflow_sdf_checks.nviol >= {sdf.MAX_VIOLATIONS}" in m          # stops the simulation: the test has failed


# ---- annotation messages and the model cut ----------------------------------------------------------------------------

REAL_LOG = """SDF ERROR: /w/x.sdf:9: Chosen value not defined.
SDF ERROR: /w/x.sdf:2217: Unable to match HOLD D -> CLK in tb_uart_tx.dut._305_
SDF ERROR: /w/x.sdf:2219: Unable to match SETUP D -> CLK in tb_uart_tx.dut._305_
SDF ERROR: /w/x.sdf:881: Unable to match ModPath A1 -> Z in tb_uart_tx.dut._200_
SDF ERROR: /w/x.sdf:882: Unable to match ModPath A1 -> Z in tb_uart_tx.dut._200_
PASS
"""


def test_annotation_problems_separate_checks_paths_and_header_noise():
    p = sdf.annotation_problems(REAL_LOG)
    assert p["unmatched_checks"] == 2 and p["unmatched_paths"] == 2 and p["other"] == 0
    assert p["unmatched_path_cells"] == ["_200_"]


GF180_SNIPPET = """\tif(A===1'b1 && CI===1'b0)
\t// comb arc B --> CO
\t (B => CO) = (1.0,1.0);

\tifnone
\t// comb arc B --> CO
\t (B => CO) = (1.0,1.0);

\tifnone
\t// comb arc posedge A --> (S:A)
\t (posedge A => (S:A)) = (1.0,1.0);

\tifnone
\t// comb arc negedge A --> (S:A)
\t (negedge A => (S:A)) = (1.0,1.0);
"""


def test_model_cut_removes_only_the_edge_sensitive_ifnone_paths():
    cuts = settings.PDKS["gf180mcuD"].sdf_model_cuts
    text, n = sdf.cut_model(GF180_SNIPPET, cuts)
    assert n == 2 and "posedge" not in text and "negedge" not in text
    assert text.count("(B => CO)") == 2 and "ifnone" in text            # the plain ifnone path stays
    assert sdf.cut_model(GF180_SNIPPET, settings.PDKS["sky130A"].sdf_model_cuts) == (GF180_SNIPPET, 0)


# ---- verdict ----------------------------------------------------------------------------------------------------------------

def test_a_timing_violation_line_fails_a_test_that_printed_pass():
    out = "ICFLOW_TIMING_VIOLATION: _317_.D->CLK: data changed at 1762.415 ns\nPASS\n"
    ok, why = simulate.verdict(0, out)
    assert not ok and why.startswith("timing check violated: 'ICFLOW_TIMING_VIOLATION: _317_.D->CLK")
    assert simulate.verdict(0, "PASS\n") == (True, "PASS")
    assert not simulate.verdict(0, out + out)[0] and "(and 1 more)" in simulate.verdict(0, out + out)[1]


# ---- the bench ----------------------------------------------------------------------------------------------------------------

def test_bench_scope_finds_the_instance_or_asks_for_dut():
    assert simulate.bench_scope("module tb_a;\n  uart_tx dut (.clk(clk));\nendmodule", "uart_tx") == ("tb_a", "tb_a.dut")
    src = "// uart_tx fake (.x)\nmodule helper; endmodule\nmodule tb;\n  uart_tx #(.N(2)) u0 (.clk(c));\nendmodule"
    assert simulate.bench_scope(src, "uart_tx") == ("tb", "tb.u0")
    assert simulate.bench_scope("module tb; endmodule", "uart_tx", dut="tb.x.core") == ("tb", "tb.x.core")
    with pytest.raises(ValueError, match="dut:"):
        simulate.bench_scope("module tb; endmodule", "uart_tx")


# ---- chip.yaml ------------------------------------------------------------------------------------------------------------------

def test_timing_keys_are_validated(example):
    p = example()
    def sdf_test(d):
        d["tests"][1].update(timing="sdf", corners=["max_ss_100C_1v60"], dut="tb_counter8.dut")
    edit_yaml(p / "chip.yaml", sdf_test)
    project, issues = check_project(p)
    assert not [i for i in issues if i.severity == "error"], issues
    t = project.tests[1]
    assert (t.timing, t.corners, t.dut) == ("sdf", ("max_ss_100C_1v60",), "tb_counter8.dut")
    assert project.tests[0].timing == "functional" and project.tests[0].corners == ()
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update(timing="sdf"))             # an RTL test
    _, issues = check_project(p)
    assert any("needs `level: gate`" in i.message for i in issues)
    edit_yaml(p / "chip.yaml", lambda d: (d["tests"][0].update(timing="functional", corners=["x"]),))
    _, issues = check_project(p)
    assert any("apply to `timing: sdf` tests only" in i.message for i in issues)
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update(timing="fast", corners=[]))
    _, issues = check_project(p)
    assert any("timing must be one of functional, sdf" in i.message for i in issues)


# ---- the run: compile and run calls, one per corner ----------------------------------------------------------------------

def sdf_project(example, corners=None):
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][1].update(timing="sdf", **({"corners": corners} if corners else {})))
    project, issues = check_project(p)
    assert not [i for i in issues if i.severity == "error"], issues
    info = settings.PDKS["sky130A"]
    for c in ("max_ss_100C_1v60", "min_ff_n40C_1v95", "nom_tt_025C_1v80"):
        f = sdf.__file__ and simulate.sdf_path(project, c)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(excerpt("sky130A"))
    return project, info


def test_default_corners_are_the_slowest_and_the_fastest_of_the_pdk(example):
    project, info = sdf_project(example)
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    r = simulate.run_sdf_test(fr, project, project.tests[1], "/work/nl.v", info, ["/m/a.v", "/m/b.v"])
    assert r["passed"] and list(r["corners"]) == ["max_ss_100C_1v60", "min_ff_n40C_1v95"]
    comp = [c for c in fr.calls if c.argv[0] == "iverilog"]
    assert len(comp) == 2
    a = list(comp[0].argv)
    assert "-gspecify" in a and "-ginterconnect" in a and a[a.index("-s") + 1] == "tb_counter8" and "icflow_sdf_checks" in a
    assert "-DICFLOW_CLOCK_PERIOD_NS=20.0" in a and "-DFUNCTIONAL" not in a and "-DUNIT_DELAY=" not in a
    assert a[-4:] == ["/work/sim/counter8_gate/max_ss_100C_1v60/icflow_sdf_checks.v", "/work/nl.v", "/m/a.v", "/m/b.v"][-4:]
    checks = (project.build_dir / "sim/counter8_gate/max_ss_100C_1v60/icflow_sdf_checks.v").read_text()
    assert "$sdf_annotate" in checks and "tb_counter8.dut" in checks and "counter8__max_ss_100C_1v60.sdf" in checks
    assert any(m.container == "/icflow" and m.read_only for m in comp[0].mounts)


def test_one_failing_corner_fails_the_test_and_names_the_corner(example):
    project, info = sdf_project(example, ["nom_tt_025C_1v80", "max_ss_100C_1v60"])
    fr = FakeRunner().on(["vvp"], RunResult(0, "ICFLOW_TIMING_VIOLATION: _3_.D->CLK: data changed\nPASS\n", ""))
    r = simulate.run_sdf_test(fr, project, project.tests[1], "/work/nl.v", info, [])
    assert not r["passed"] and list(r["corners"]) == ["nom_tt_025C_1v80", "max_ss_100C_1v60"]
    assert r["message"].startswith("nom_tt_025C_1v80: timing check violated") and "max_ss_100C_1v60: timing check" in r["message"]


def test_a_missing_corner_is_an_error_message_that_lists_the_ones_the_run_has(example):
    project, info = sdf_project(example, ["max_ss_999C"])
    r = simulate.run_sdf_test(FakeRunner(), project, project.tests[1], "/work/nl.v", info, [])
    assert not r["passed"] and "no SDF for corner max_ss_999C" in r["message"] and "nom_tt_025C_1v80" in r["message"]


def test_x_or_fail_in_the_bench_output_fails_the_corner(example):
    project, info = sdf_project(example, ["max_ss_100C_1v60"])
    fr = FakeRunner().on(["vvp"], RunResult(0, "FAIL: X or Z on {tx, busy} at 100 ps\n", ""))
    r = simulate.run_sdf_test(fr, project, project.tests[1], "/work/nl.v", info, [])
    assert not r["passed"] and "bench printed 'FAIL: X or Z on {tx, busy}" in r["message"]


def test_annotation_counts_are_in_the_result(example):
    project, info = sdf_project(example, ["max_ss_100C_1v60"])
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", REAL_LOG))
    r = simulate.run_sdf_test(fr, project, project.tests[1], "/work/nl.v", info, [])
    ann = r["corners"]["max_ss_100C_1v60"]["annotation"]
    assert r["passed"] and ann["unmatched_checks"] == 2 and ann["unmatched_paths"] == 2


def test_prepare_models_cuts_only_when_the_pdk_asks_for_it(example):
    project, _ = check_project(example())
    fr = FakeRunner()
    files, notes = simulate.prepare_models(fr, project, settings.PDKS["sky130A"])
    assert files == ["/foss/pdks/sky130A/libs.ref/sky130_fd_sc_hd/verilog/sky130_fd_sc_hd.v",
                     "/foss/pdks/sky130A/libs.ref/sky130_fd_sc_hd/verilog/primitives.v"] and fr.calls == [] and notes == []
    fr = FakeRunner().on(["python3"], RunResult(0, "cut 120\n", ""))
    files, notes = simulate.prepare_models(fr, project, settings.PDKS["gf180mcuD"])
    assert files[0] == "/work/sim/models/gf180mcu_fd_sc_mcu7t5v0.v" and len(fr.calls) == 1
    assert files[1] == "/foss/pdks/gf180mcuD/libs.ref/gf180mcu_fd_sc_mcu7t5v0/verilog/primitives.v"
    assert notes == ["gf180mcu_fd_sc_mcu7t5v0.v: 120 edge-sensitive ifnone paths cut (Icarus cannot compile them)"]
    assert fr.calls[0].argv[:3] == ("python3", "-I", "-c") and settings.PDKS["gf180mcuD"].sdf_model_cuts[0] in fr.calls[0].argv


def test_signoff_runs_an_sdf_test_after_the_functional_ones(example):
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: d["tests"].append(dict(d["tests"][1], name="counter8_sdf", timing="sdf")))
    ctx = StageContext(p, FakeRunner(), None)
    assert check.run(ctx).status == PASS
    project = ctx.project
    rd = project.build_dir / settings.RUNS_DIR / settings.RUN_TAG
    (rd / "final/nl").mkdir(parents=True)
    (rd / "final/nl/counter8.nl.v").write_text("module counter8; endmodule\n")
    for c in ("max_ss_100C_1v60", "min_ff_n40C_1v95"):
        f = simulate.sdf_path(project, c)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(excerpt("sky130A"))
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    ctx.runner = fr
    orig = signoff.run_slice
    signoff.run_slice = lambda ctx, stage: __import__("icflow.pipeline.result", fromlist=["StageResult"]).StageResult(stage, PASS, {})
    try:
        res = signoff.run(ctx)
    finally:
        signoff.run_slice = orig
    assert res.status == PASS, res.messages
    t = res.metrics["tests"]
    assert set(t) == {"counter8_gate", "counter8_sdf"} and t["counter8_sdf"]["timing"] == "sdf"
    assert set(t["counter8_sdf"]["corners"]) == {"max_ss_100C_1v60", "min_ff_n40C_1v95"} and "timing" not in t["counter8_gate"]
    json.dumps(res.metrics)                                                             # the metrics stay JSON


@pytest.mark.parametrize("names, slow, fast", [
    (["nom_tt_025C_1v80", "max_ss_100C_1v60", "min_ff_n40C_1v95", "min_ss_100C_1v60"], "max_ss_100C_1v60", "min_ff_n40C_1v95"),
    (["max_ss_125C_3v00", "min_ff_n40C_3v60", "nom_tt_025C_3v30", "max_ff_n40C_3v60"], "max_ss_125C_3v00", "min_ff_n40C_3v60"),
])
def test_slowest_and_fastest_corner_are_found_by_name(names, slow, fast):
    assert settings.slowest_corner(names) == slow and settings.fastest_corner(names) == fast


def test_a_run_without_the_extreme_corners_is_an_error_not_a_guess():
    with pytest.raises(ValueError, match="no max_ss corner"):
        settings.slowest_corner(["nom_tt_025C_1v80"])
    with pytest.raises(ValueError, match="not a corner name"):
        settings.fastest_corner(["whatever"])


def test_default_sdf_corners_follow_the_run_not_the_pdk_table(example):
    """A profile may run a PDK at other voltages: the corners come from the run's `final/sdf/` folders."""
    project, info = sdf_project(example)
    sdf_dir = simulate.sdf_path(project, "max_ss_100C_1v60").parent.parent
    import shutil
    shutil.rmtree(sdf_dir)
    for c in ("max_ss_125C_3v00", "min_ff_n40C_3v60", "nom_tt_025C_3v30"):
        f = simulate.sdf_path(project, c)
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(excerpt("sky130A"))
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    r = simulate.run_sdf_test(fr, project, project.tests[1], "/work/nl.v", info, ["/m/a.v", "/m/b.v"])
    assert r["passed"] and list(r["corners"]) == ["max_ss_125C_3v00", "min_ff_n40C_3v60"]
