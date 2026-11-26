"""Files of sibling project folders (the workspace folder), `include files and `tests[].extra_sources`.
Fast tests: no docker."""

import os

import pytest
from conftest import edit_yaml

from icflow import settings
from icflow.core.paths import container_path, include_dirs, compile_files
from icflow.core.validate import check_project
from icflow.pipeline.stages import StageContext, check, sim
from icflow.pipeline.status import project_hash
from icflow.tools import librelane, simulate
from icflow.tools.mounts import project_mounts
from icflow.tools.runner import FakeRunner, RunResult

PROBE = "module probe (input wire [7:0] a, output wire par);\n  assign par = ^a;\nendmodule\n"


@pytest.fixture
def ws(example, tmp_path):
    """tmp_path as a workspace with two folders: `counter8` (the project) and `shared` (RTL, a bench, a header).
    The project's own rtl and bench are moved to `shared`; chip.yaml points at them."""
    proj = example("counter8")
    shared = tmp_path / "shared"
    (shared / "rtl").mkdir(parents=True)
    (shared / "tb").mkdir()
    (proj / "rtl" / "counter8.v").rename(shared / "rtl" / "counter8.v")
    (proj / "tb" / "tb_counter8.v").rename(shared / "tb" / "tb_counter8.v")
    (shared / "rtl" / "probe.v").write_text(PROBE)
    edit_yaml(proj / "chip.yaml", lambda d: (d.update(sources=["../shared/rtl/counter8.v"]),
                                             d["tests"][0].update(bench="../shared/tb/tb_counter8.v"),
                                             d["tests"][1].update(bench="../shared/tb/tb_counter8.v")))
    return proj


def issues_of(path, pdk=None):
    return [(i.severity, i.code) for i in check_project(path, pdk)[1]]


def test_sources_and_benches_in_a_sibling_folder(ws):
    project, issues = check_project(ws)
    assert issues == []
    assert project.source_files == ("../shared/rtl/counter8.v",)
    assert project.bench_files["counter8_rtl"] == "../shared/tb/tb_counter8.v"


def test_a_glob_reaches_a_sibling_folder_and_dedups_with_the_project(ws):
    edit_yaml(ws / "chip.yaml", lambda d: d.update(sources=["../shared/rtl/c*.v", "../counter8/../shared/rtl/counter8.v"]))
    project, issues = check_project(ws)
    assert issues == [] and project.source_files == ("../shared/rtl/counter8.v",)
    (ws / "rtl" / "extra.v").write_text("module extra; endmodule\n")
    edit_yaml(ws / "chip.yaml", lambda d: d.update(sources=["../counter8/rtl/*.v", "../shared/rtl/counter8.v"]))
    assert check_project(ws)[0].source_files == ("../shared/rtl/counter8.v", "rtl/extra.v")   # own folder: no `..`


@pytest.mark.parametrize("path", ["../../x.v", "../../../etc/hosts", "../shared/../../x.v", "/etc/hosts"])
def test_a_path_that_leaves_the_workspace_is_an_error(ws, path):
    edit_yaml(ws / "chip.yaml", lambda d: d.update(sources=[path]))
    assert ("error", "bad-path") in issues_of(ws)
    edit_yaml(ws / "chip.yaml", lambda d: d["tests"][0].update(data=[path]))
    assert ("error", "bad-path") in issues_of(ws)


def test_a_link_out_of_the_workspace_is_an_error_not_a_crash(ws, tmp_path):
    outside = tmp_path.parent / f"outside_{tmp_path.name}.v"
    outside.write_text("module counter8; endmodule\n")
    os.symlink(outside, tmp_path / "shared" / "rtl" / "link.v")
    edit_yaml(ws / "chip.yaml", lambda d: d.update(sources=["../shared/rtl/link.v"]))
    project, issues = check_project(ws)
    assert [i.code for i in issues if i.severity == "error"][:1] == ["bad-path"]
    assert "workspace folder" in issues[0].message
    outside.unlink()


def test_a_link_to_a_file_in_the_workspace_resolves_to_the_file(ws, tmp_path):
    os.symlink(tmp_path / "shared" / "rtl" / "counter8.v", ws / "alias.v")
    edit_yaml(ws / "chip.yaml", lambda d: d.update(sources=["alias.v"]))
    assert check_project(ws)[0].source_files == ("../shared/rtl/counter8.v",)


def test_sibling_files_get_the_same_checks_as_project_files(ws, tmp_path):
    (tmp_path / "shared" / "rtl" / "counter8.v").write_text("// module counter8 (input clk);\n")
    assert ("error", "top-not-found") in issues_of(ws)
    (tmp_path / "shared" / "rtl" / "counter8.txt").write_text("module counter8 (input clk); endmodule\n")
    edit_yaml(ws / "chip.yaml", lambda d: d.update(sources=["../shared/rtl/counter8.txt"]))
    assert ("warning", "source-suffix") in issues_of(ws)
    edit_yaml(ws / "chip.yaml", lambda d: d.update(sources=["../shared/rtl/none.v"]))
    assert ("error", "missing-file") in issues_of(ws)
    edit_yaml(ws / "chip.yaml", lambda d: (d.update(sources=["../shared/rtl/counter8.txt"]),
                                           d["tests"][0].update(bench="../shared/tb/none.v")))
    assert ("error", "missing-file") in issues_of(ws)
    edit_yaml(ws / "chip.yaml", lambda d: d["tests"][0].update(bench="../../x.v"))
    assert ("error", "bad-path") in issues_of(ws)


def test_the_hash_covers_sibling_sources_benches_and_data(ws, tmp_path):
    (tmp_path / "shared" / "d.hex").write_text("00\n")
    edit_yaml(ws / "chip.yaml", lambda d: d["tests"][0].update(data=["../shared/d.hex"]))
    project, issues = check_project(ws)
    assert issues == [] and project.data_files == ("../shared/d.hex",)
    seen = {project_hash(project)}
    for f in ("rtl/counter8.v", "tb/tb_counter8.v", "d.hex"):
        p = tmp_path / "shared" / f
        p.write_text(p.read_text() + "\n// changed\n")
        seen.add(project_hash(check_project(ws)[0]))
    assert len(seen) == 4


def test_mounts_name_the_workspace_only_when_a_sibling_file_is_used(ws, example, tmp_path):
    project, _ = check_project(ws)
    ms = project_mounts(project)
    assert [(m.container, m.read_only) for m in ms] == [(settings.PROJECT_MOUNT, True), (settings.BUILD_MOUNT, False),
                                                        (settings.WORKSPACE_MOUNT, True)]
    assert ms[2].host == tmp_path.resolve()
    own = example("uart_tx")
    assert [m.container for m in project_mounts(check_project(own)[0])] == [settings.PROJECT_MOUNT, settings.BUILD_MOUNT]


def test_container_paths():
    assert container_path("rtl/a.v") == "/project/rtl/a.v"
    assert container_path("../shared/rtl/a.v") == "/workspace/shared/rtl/a.v"
    assert container_path("../b.v") == "/workspace/b.v"
    assert container_path(".") == "/project" and container_path("./rtl/../rtl") == "/project/rtl"


def test_the_simulator_and_librelane_get_container_paths(ws):
    project, _ = check_project(ws)
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    ctx = StageContext(ws, fr)
    check.run(ctx)
    assert sim.run(ctx).status == "pass"
    comp = list(fr.calls[0].argv)
    assert comp[-2:] == ["/workspace/shared/tb/tb_counter8.v", "/workspace/shared/rtl/counter8.v"]
    assert "-I/workspace/shared/tb" in comp and "-I/project" in comp and "-I/workspace/shared/rtl" in comp
    assert any(m.container == "/workspace" and m.read_only for m in fr.calls[0].mounts)
    assert librelane.make_config(project)["VERILOG_FILES"] == ["/workspace/shared/rtl/counter8.v"]


def test_plusarg_workspace_placeholder(ws):
    edit_yaml(ws / "chip.yaml", lambda d: d["tests"][0].update(plusargs=["d={workspace}/shared", "p={project}/fw"]))
    project, _ = check_project(ws)
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    simulate.run_test(fr, project, project.tests[0], [], ())
    assert list(fr.calls[-1].argv)[3:] == ["+d=/workspace/shared", "+p=/project/fw"]


# ---- `include -------------------------------------------------------------------------------------------------------

def test_include_files_are_found_and_hashed(ws, tmp_path):
    shared = tmp_path / "shared"
    (shared / "rtl" / "w.vh").write_text("`define CW 8\n")
    (shared / "rtl" / "counter8.v").write_text('`include "w.vh"\n// `include "ignored.vh"\nmodule counter8 (input clk); endmodule\n')
    (ws / "tb").mkdir(exist_ok=True)
    (ws / "tb" / "tbd.vh").write_text('`include "deep.vh"\n')
    (ws / "deep.vh").write_text("// in the project folder\n")                 # found through the project folder
    (shared / "tb" / "tb_counter8.v").write_text('`include "../../counter8/tb/tbd.vh"\nmodule tb; endmodule\n')
    project, issues = check_project(ws)
    assert issues == []
    assert project.include_files == ("../shared/rtl/w.vh", "deep.vh", "tb/tbd.vh")
    before = project_hash(project)
    (shared / "rtl" / "w.vh").write_text("`define CW 9\n")
    assert project_hash(check_project(ws)[0]) != before
    (ws / "deep.vh").write_text("// changed\n")
    assert project_hash(check_project(ws)[0]) != before


def test_a_missing_include_is_a_warning_naming_the_file(ws, tmp_path):
    (tmp_path / "shared" / "rtl" / "counter8.v").write_text('`include "nope.vh"\nmodule counter8 (input clk); endmodule\n')
    _, issues = check_project(ws)
    (w,) = [i for i in issues if i.code == "include-not-found"]
    assert w.severity == "warning" and "nope.vh" in w.message and "counter8.v" in w.message
    assert not [i for i in issues if i.severity == "error"]


def test_include_dirs_and_librelane_variable(ws, tmp_path):
    project, _ = check_project(ws)
    assert include_dirs(project, project.tests[0]) == ["../shared/tb", ".", "../shared/rtl"]
    assert "VERILOG_INCLUDE_DIRS" not in librelane.make_config(project)         # no include in the sources: unchanged
    (tmp_path / "shared" / "rtl" / "counter8.v").write_text('`include "w.vh"\nmodule counter8 (input clk); endmodule\n')
    (tmp_path / "shared" / "rtl" / "w.vh").write_text("\n")
    project, _ = check_project(ws)
    assert librelane.make_config(project)["VERILOG_INCLUDE_DIRS"] == ["/project", "/workspace/shared/rtl"]


# ---- tests[].extra_sources --------------------------------------------------------------------------------------------

def add_system_test(ws, **fields):
    t = {"name": "sys", "bench": "../shared/tb/tb_counter8.v", "extra_sources": ["../shared/rtl/probe.v"], **fields}
    edit_yaml(ws / "chip.yaml", lambda d: d["tests"].append(t))


def test_extra_sources_are_compiled_with_the_sources_and_the_bench(ws):
    add_system_test(ws)
    project, issues = check_project(ws)
    assert issues == [] and project.extra_files == {"sys": ("../shared/rtl/probe.v",)}
    sys_test = project.tests[-1]
    assert compile_files(project, sys_test) == ["../shared/rtl/counter8.v", "../shared/rtl/probe.v"]
    assert compile_files(project, project.tests[0]) == ["../shared/rtl/counter8.v"]        # other tests unchanged
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    ctx = StageContext(ws, fr)
    check.run(ctx)
    assert sim.run(ctx).metrics["tests_run"] == 2
    comp = [list(c.argv) for c in fr.calls if c.argv[0] == "iverilog" and "/work/sim/sys/tb.vvp" in c.argv][0]
    assert comp[-3:] == ["/workspace/shared/tb/tb_counter8.v", "/workspace/shared/rtl/counter8.v",
                         "/workspace/shared/rtl/probe.v"]


def test_extra_sources_in_the_project_folder_and_a_file_already_among_the_sources(ws):
    (ws / "rtl" / "own.v").write_text("module own; endmodule\n")
    add_system_test(ws, extra_sources=["rtl/*.v", "../shared/rtl/counter8.v", "../shared/rtl/probe.v"])
    project, issues = check_project(ws)
    assert issues == []
    assert compile_files(project, project.tests[-1]) == ["../shared/rtl/counter8.v", "../shared/rtl/probe.v", "rtl/own.v"]


def test_extra_sources_with_level_gate_is_an_error(ws):
    add_system_test(ws, level="gate")
    _, issues = check_project(ws)
    (e,) = [i for i in issues if i.code == "extra-sources-level"]
    assert e.severity == "error" and e.where == "tests[2].extra_sources" and "netlist" in e.message


@pytest.mark.parametrize("value,code", [(["../shared/rtl/none.v"], "missing-file"), (["../../x.v"], "bad-path"),
                                        (["/etc/hosts"], "bad-path")])
def test_extra_sources_errors(ws, value, code):
    add_system_test(ws, extra_sources=value)
    assert ("error", code) in issues_of(ws)


def test_extra_sources_suffix_warning_and_hash(ws, tmp_path):
    (tmp_path / "shared" / "rtl" / "probe.txt").write_text(PROBE)
    add_system_test(ws, extra_sources=["../shared/rtl/probe.txt"])
    assert ("warning", "source-suffix") in issues_of(ws)
    edit_yaml(ws / "chip.yaml", lambda d: d["tests"][-1].update(extra_sources=["../shared/rtl/probe.v"]))
    before = project_hash(check_project(ws)[0])
    p = tmp_path / "shared" / "rtl" / "probe.v"
    p.write_text(p.read_text() + "// changed\n")
    assert project_hash(check_project(ws)[0]) != before


def test_extra_sources_includes_count(ws, tmp_path):
    (tmp_path / "shared" / "rtl" / "probe.v").write_text('`include "p.vh"\n' + PROBE)
    (tmp_path / "shared" / "rtl" / "p.vh").write_text("\n")
    add_system_test(ws)
    project, _ = check_project(ws)
    assert "../shared/rtl/p.vh" in project.include_files
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    simulate.run_test(fr, project, project.tests[-1], [], ())
    assert "-I/workspace/shared/rtl" in fr.calls[0].argv


def test_extra_sources_in_the_project_folder_need_no_workspace_mount(example):
    p = example()
    (p / "rtl" / "probe.v").write_text(PROBE)
    edit_yaml(p / "chip.yaml", lambda d: d["tests"].append(
        {"name": "sys", "bench": "tb/tb_counter8.v", "extra_sources": ["rtl/probe.v"]}))
    project, issues = check_project(p)
    assert issues == []
    assert [m.container for m in project_mounts(project)] == [settings.PROJECT_MOUNT, settings.BUILD_MOUNT]


def test_a_nested_include_in_another_folder_is_not_found_like_icarus_does_not_find_it(ws, tmp_path):
    """Icarus does not search next to an included file: `deep.vh` beside `mid.vh` in a folder that is not one of the
    -I folders is reported."""
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "mid.vh").write_text('`include "deep.vh"\n')
    (tmp_path / "other" / "deep.vh").write_text("\n")
    (tmp_path / "shared" / "rtl" / "counter8.v").write_text(
        '`include "../../other/mid.vh"\nmodule counter8 (input clk); endmodule\n')
    project, issues = check_project(ws)
    assert project.include_files == ("../other/mid.vh",)
    assert [(i.code, i.where) for i in issues] == [("include-not-found", "../other/mid.vh")]
