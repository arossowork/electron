"""Verilator backend: the key, the bench top, the command line, the verdict, and that it never falls back."""

import pytest
from conftest import edit_yaml

from icflow.core.validate import check_project
from icflow.tools import simulate, verilator
from icflow.tools.runner import FakeRunner, RunResult

FILES = ["/project/rtl/counter8.v"]


def with_verilator(example, **extra):
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update({"simulator": "verilator", **extra}))
    project, issues = check_project(p)
    return project, issues


def test_default_simulator_is_icarus_and_the_key_is_read(example):
    project, issues = with_verilator(example, simulator_args=["-Wno-WIDTH"])
    assert issues == [] and project.tests[0].simulator == "verilator"
    assert project.tests[0].simulator_args == ("-Wno-WIDTH",)
    assert project.tests[1].simulator == "iverilog" and project.tests[1].simulator_args == ()    # the default


def test_bad_simulator_and_args_without_verilator_are_errors(example):
    project, issues = with_verilator(example, simulator="ngspice")
    assert any(i.code == "bad-value" and i.where == "tests[0].simulator" for i in issues)
    p = example("uart_tx")
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update(simulator_args=["-Wno-WIDTH"]))
    _, issues = check_project(p)
    assert any(i.where == "tests[0].simulator_args" for i in issues if i.severity == "error")


def test_simulator_changes_the_project_hash(example):
    from icflow.pipeline.status import project_hash
    p = example()
    before = project_hash(check_project(p)[0])
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update(simulator="verilator"))
    assert project_hash(check_project(p)[0]) != before


def test_bench_top_is_the_module_nobody_instantiates():
    text = "module helper(input a); endmodule\n// module fake\nmodule tb; helper h (.a(1'b0)); endmodule\n"
    assert verilator.bench_top(text) == "tb"
    assert verilator.bench_top("module a; endmodule\nmodule b; endmodule\n") is None      # not unique: Verilator decides
    assert verilator.bench_top("module t #(parameter X=1) (); sub #(.P(2)) u (); endmodule\nmodule sub; endmodule") == "t"


@pytest.mark.parametrize("text,flag", [("assign y = a === 1'bx;", True), ("if (v == 8'hzz)", True), ("a = 4'b10?0;", True),
                                      ("a = 8'hff; b = 3'd5; // 1'bx in a comment", False), ("/* 1'bz */ a = 1;", False)])
def test_four_state_literals_are_found_outside_comments(text, flag):
    assert verilator.uses_four_state(text) is flag


def test_check_warns_about_four_state_bench_under_verilator(example):
    p = example()
    (p / "tb/tb_counter8.v").write_text((p / "tb/tb_counter8.v").read_text().replace("module tb_counter8;", "module tb_counter8;\n    reg zz = 1'bx;", 1))
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update(simulator="verilator"))
    _, issues = check_project(p)
    assert [i.code for i in issues if i.severity == "warning"] == ["two-state"]


def test_compile_command_line():
    argv = verilator.compile_argv("tb", ["/project/tb/tb.v", "/project/rtl/a.v"], ["/project/rtl"], ("FUNCTIONAL",),
                                  ("-Wno-WIDTH",), "/work/sim/t")
    assert argv[:3] == ["verilator", "--binary", "--timing"]
    assert argv[argv.index("--top-module") + 1] == "tb" and "-DFUNCTIONAL" in argv and "-I/project/rtl" in argv
    assert "-Wno-WIDTH" in argv and argv[-2:] == ["/project/tb/tb.v", "/project/rtl/a.v"]
    assert argv[argv.index("-Mdir") + 1] == "/work/sim/t/obj"


def test_run_test_pass_runs_the_binary_with_plusargs_and_logs_timing(example):
    project, _ = with_verilator(example, plusargs=["hexdir={project}/fw"], timeout_s=99)
    fr = FakeRunner().on(["/work/sim/counter8_rtl/obj/simv"], RunResult(0, "PASS\n- Verilog $finish\n", ""))
    r = simulate.run_test(fr, project, project.tests[0], FILES, ())
    assert r == {"passed": True, "level": "rtl", "log": "sim/counter8_rtl/run.log", "simulator": "verilator", "message": "PASS"}
    assert fr.calls[0].argv[0] == "verilator" and fr.calls[1].argv == ("/work/sim/counter8_rtl/obj/simv", "+hexdir=/project/fw")
    assert fr.calls[1].timeout == 99
    assert (project.build_dir / "sim/counter8_rtl/timing.json").is_file()
    assert all(c.argv[0] not in ("iverilog", "vvp") for c in fr.calls)


def test_a_test_verilator_cannot_build_fails_with_its_message_and_does_not_fall_back(example):
    project, _ = with_verilator(example)
    err = "%Warning-WIDTHTRUNC: /project/tb/tb_counter8.v:9:3: Operator ASSIGN expects 4 bits\n%Error: Exiting due to 1 warning(s)\n"
    fr = FakeRunner().on(["verilator"], RunResult(1, "", err))
    r = simulate.run_test(fr, project, project.tests[0], FILES, ())
    assert not r["passed"] and r["simulator"] == "verilator"
    assert r["message"].startswith("verilator cannot build this test:") and "WIDTHTRUNC" in r["message"]
    assert "simulator_args" in r["message"] and r["log"].endswith("compile.log")
    assert [c.argv[0] for c in fr.calls] == ["verilator"]                      # neither a run nor an Icarus fallback


def test_failures_and_timeouts_of_the_run(example):
    project, _ = with_verilator(example)
    t = project.tests[0]
    for out, rc, timed, expect in [("FAIL\n", 0, False, "bench printed"), ("PASS\n", 1, False, "exit code 1"),
                                   ("", 0, False, "no PASS line"), ("x", 124, True, "timeout after")]:
        fr = FakeRunner().on(["/work/sim/counter8_rtl/obj/simv"], RunResult(rc, out, "", timed))
        r = simulate.run_test(fr, project, t, FILES, ())
        assert not r["passed"] and expect in r["message"], r


def test_pdk_model_files_are_waived_from_lint_but_project_files_are_not():
    files = ["/work/runs/x/final/nl/top.nl.v", "/project/rtl/a.v", "/foss/pdks/p/cells.v"]
    text = verilator.waiver_text(files)
    assert text.startswith("`verilator_config\n")
    assert '"/foss/pdks/p/cells.v"' in text and "/project/" not in text and "/work/" not in text
    assert verilator.waiver_text(files[:2]) == ""
