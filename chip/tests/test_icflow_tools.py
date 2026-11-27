"""Tool-backed stages without docker: config generation, slice command lines, metric normalization, gates, sim output
parsing, fail-versus-error classification, the manifest and doctor. Recorded metrics are cut from real runs."""

import json
import re
from pathlib import Path

import pytest
from conftest import edit_yaml

from icflow import settings
from icflow.cli import main
from icflow.core.validate import check_project
from icflow.pipeline import engine
from icflow.pipeline.report import render
from icflow.pipeline.result import ERROR, FAIL, PASS
from icflow.pipeline.stages import StageContext, gds, pnr, signoff, sim, sta, synth
from icflow.pipeline.stages._flow import failed_step
from icflow.tools import doctor, irdrop, librelane, simulate, versions
from icflow.tools.metrics import GATES, METRICS, gate_violations, normalize
from icflow.tools.runner import DockerRunner, FakeRunner, Mount, RunResult

FIXTURES = Path(__file__).parent / "fixtures"
PDKS = ["sky130A", "gf180mcuD"]
VERSION_OUT = "yosys=Yosys 0.71\nlibrelane=LibreLane v3.1.0.dev6\nnoise\niverilog=Icarus Verilog version 14.0\n"


def recorded(pdk):
    return json.loads((FIXTURES / f"metrics_{pdk}.json").read_text())


def flat(pdk, stage_upto=("synth", "pnr", "sta", "signoff")):
    out = {}
    for st in stage_upto:
        out.update(recorded(pdk)[st])
    return out


# ---- config and command lines ---------------------------------------------------------------------------------------

def test_make_config_relative_and_absolute(example):
    p = example()
    project, _ = check_project(p)
    assert librelane.make_config(project) == {
        "DESIGN_NAME": "counter8", "VERILOG_FILES": ["/project/rtl/counter8.v"], "CLOCK_PORT": "clk",
        "CLOCK_PERIOD": 20.0, "FP_SIZING": "relative", "FP_CORE_UTIL": 50.0, **librelane.CHECKER_CORNERS,
        **librelane.repair_config(project)}
    edit_yaml(p / "chip.yaml", lambda d: d.update(die={"width_um": 60, "height_um": 70}))
    project, _ = check_project(p)
    cfg = librelane.make_config(project)
    assert cfg["FP_SIZING"] == "absolute" and cfg["DIE_AREA"] == [0, 0, 60.0, 70.0] and "FP_CORE_UTIL" not in cfg
    assert librelane.config_text(project) == librelane.config_text(project)       # deterministic bytes


def test_make_config_antenna_repair_iterations(example):
    p = example()
    project, _ = check_project(p)
    assert "GRT_ANTENNA_REPAIR_ITERS" not in librelane.make_config(project)
    edit_yaml(p / "chip.yaml", lambda d: d.update(pnr={"antenna_repair_iterations": 6, "antenna_repair_margin_pct": 50}))
    project, _ = check_project(p)
    cfg = librelane.make_config(project)
    assert cfg["GRT_ANTENNA_REPAIR_ITERS"] == 6 and cfg["GRT_ANTENNA_REPAIR_MARGIN"] == 50


def test_slice_command_lines(example):
    project, _ = check_project(example(), "gf180mcuD")
    by = {s.stage: s for s in settings.SLICES}
    base = ["librelane", "-p", "gf180mcuD", "-s", "gf180mcu_fd_sc_mcu7t5v0", "--run-tag", "icflow", "--hide-progress-bar"]
    assert librelane.slice_argv(project, by["synth"], first=True) == \
        [*base, "--overwrite", "-T", "Checker.NetlistAssignStatements", "config.json"]
    assert librelane.slice_argv(project, by["pnr"], first=False) == \
        [*base, "-F", "OpenROAD.CheckSDCFiles", "-T", "OpenROAD.RCX", "config.json"]
    assert librelane.slice_argv(project, by["sta"], first=False)[-5:] == \
        ["-F", "OpenROAD.STAPostPNR", "-T", "OpenROAD.IRDropReport", "config.json"][-5:]
    assert librelane.slice_argv(project, by["signoff"], first=False) == [*base, "-F", "Magic.StreamOut", "config.json"]


def test_slice_table_is_ordered_and_covers_the_tool_stages():
    assert [s.stage for s in settings.SLICES] == ["synth", "pnr", "sta", "signoff"]
    assert settings.SLICES[0].first is None and settings.SLICES[-1].last is None
    assert all(s.first or s.last for s in settings.SLICES)
    assert settings.TOOL_IMAGE_DIGEST.startswith("sha256:") and len(settings.TOOL_IMAGE_DIGEST) == 71


def test_docker_command_is_the_verified_invocation(tmp_path):
    cmd = DockerRunner().command(["ls"], "/w", [Mount(tmp_path, "/d", True)], {"K": "v"})
    img = settings.image_ref()
    i = cmd.index(img)
    assert cmd[i + 1] == "--skip" and cmd[i + 2:] == ["ls"]                     # --skip first after the image
    assert cmd[:3] == ["docker", "run", "--rm"] and "IIC_OSIC_TOOLS_QUIET=1" in cmd and "--entrypoint" not in cmd
    assert f"{tmp_path}:/d:ro" in cmd and "K=v" in cmd and "--user" in cmd
    assert "@sha256:" in img and "allow_unpinned" not in DockerRunner.__init__.__code__.co_varnames


# ---- metrics ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("pdk", PDKS)
def test_normalization_on_recorded_metrics(pdk):
    rec = recorded(pdk)
    for stage, ms in METRICS.items():
        got, missing = normalize(stage, rec[stage])
        extra = {"corners", "setup_slack_corner", "hold_slack_corner", "max_slew_corner", "max_cap_corner",
                 "max_fanout_corner"} if stage == "sta" else set()
        assert missing == [] and set(got) == {m.name for m in ms} | extra
    s = normalize("sta", rec["sta"])[0]
    assert s["setup_slack_ns"] == rec["sta"]["timing__setup__ws"] and s["hold_slack_ns"] > 0
    so = normalize("signoff", rec["signoff"])[0]
    assert so["drc_violations"] == so["magic_drc_violations"] + so["klayout_drc_violations"] == 0
    assert isinstance(normalize("synth", rec["synth"])[0]["cell_count"], int)
    p = normalize("pnr", rec["pnr"])[0]
    assert p["die_area_um2"] > 0 and 0 < p["utilization"] <= 1 and p["route_drc_errors"] == 0


def test_normalization_reports_missing_keys_and_sums_drc():
    got, missing = normalize("signoff", {"magic__drc_error__count": 2, "klayout__drc_error__count": 3})
    assert got["drc_violations"] == 5 and got["magic_drc_violations"] == 2
    assert any("signoff.lvs_mismatches" in m and "design__lvs_error__count" in m for m in missing)
    assert normalize("sta", {"timing__setup__ws": "n/a"})[0] == {}              # not a number is missing, not a value


def test_gates_are_independent_of_limits():
    good = normalize("signoff", recorded("sky130A")["signoff"])[0]
    assert gate_violations("signoff", good) == [] and gate_violations("sta", {"setup_slack_ns": 0.0, "hold_slack_ns": 0.0}) == []
    assert gate_violations("sta", {"setup_slack_ns": -0.1, "hold_slack_ns": 0.3}) == \
        ["negative setup slack: sta.setup_slack_ns = -0.1"]
    bad = dict(good, magic_drc_violations=2, lvs_mismatches=1, xor_differences=4, antenna_violations=1)
    msgs = gate_violations("signoff", bad)
    assert len(msgs) == 4 and any(m.startswith("2 Magic DRC") for m in msgs) and any(m.startswith("1 LVS") for m in msgs)
    assert set(GATES) == {"pnr", "sta", "signoff"}


# ---- sim output ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("rc,out,timeout,ok,why", [
    (0, "noise\nPASS\n/tb.v:9: $finish called at 5 (1ps)\n", False, True, "PASS"),
    (0, "FAIL\n", False, False, "bench printed 'FAIL'"),
    (0, "PASS\nFAIL: count mismatch\n", False, False, "bench printed 'FAIL: count mismatch'"),
    (0, "all good\n", False, False, "no PASS line in the output"),
    (0, "PASSED\nPASS this\n", False, False, "no PASS line in the output"),       # exactly PASS, not a prefix
    (1, "PASS\n", False, False, "exit code 1"),
    (0, "PASS\n", True, False, "timeout"),
])
def test_sim_verdict(rc, out, timeout, ok, why):
    assert simulate.verdict(rc, out, timeout) == (ok, why)


def test_run_test_plusargs_and_timeout(example):
    p = example()
    plain, _ = check_project(p)                                                 # no field: the flow default
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update(plusargs=["hexdir={project}/fw", "modes=3"], timeout_s=1500))
    project, issues = check_project(p)
    assert issues == [] and project.tests[0].plusargs == ("hexdir={project}/fw", "modes=3")
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    assert simulate.run_test(fr, project, project.tests[0], ["/project/rtl/counter8.v"], ())["passed"]
    run = fr.calls[-1]
    assert list(run.argv)[3:] == ["+hexdir=/project/fw", "+modes=3"] and run.timeout == 1500
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    simulate.run_test(fr, plain, plain.tests[0], ["/project/rtl/counter8.v"], ())
    assert list(fr.calls[-1].argv)[3:] == [] and fr.calls[-1].timeout == simulate.settings.SIM_RUN_TIMEOUT_S


def test_run_test_compile_error_timeout_and_pass(example):
    project, _ = check_project(example())
    test = project.tests[0]
    files = ["/project/rtl/counter8.v"]
    fr = FakeRunner().on(["iverilog"], RunResult(2, "", "/project/rtl/counter8.v:12: syntax error\n"))
    r = simulate.run_test(fr, project, test, files, ())
    assert not r["passed"] and r["message"].startswith("compile error") and "syntax error" in r["message"]
    assert [c.argv[0] for c in fr.calls] == ["iverilog"]                        # no run after a failed compile
    fr = FakeRunner().on(["vvp"], RunResult(124, "partial", "", True))
    r = simulate.run_test(fr, project, test, files, ())
    assert not r["passed"] and r["message"].startswith("timeout")
    fr = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", ""))
    r = simulate.run_test(fr, project, test, files, ("FUNCTIONAL",))
    assert r["passed"]
    comp = list(fr.calls[0].argv)
    assert comp[:2] == ["iverilog", "-g2012"] and "-DFUNCTIONAL" in comp and comp[-2:] == ["/project/tb/tb_counter8.v", files[0]]
    assert (project.build_dir / "sim/counter8_rtl/run.log").read_text() == "PASS\n"
    assert any(m.read_only and m.container == "/project" for m in fr.calls[0].mounts)
    # a bench can include a helper file that sits next to it, or next to the sources
    assert "-I/project/tb" in comp and "-I/project/rtl" in comp


def test_sim_stage_runs_only_rtl_tests_and_reports_failures(example):
    p = example()
    ctx = StageContext(p, FakeRunner().on(["vvp"], RunResult(0, "FAIL\n", "")))
    from icflow.pipeline.stages import check
    check.run(ctx)
    res = sim.run(ctx)
    assert res.status == FAIL and res.metrics["tests"]["counter8_rtl"]["passed"] is False
    assert "counter8_gate" not in res.metrics["tests"] and res.metrics["tests_failed"] == 1
    assert "counter8_rtl" in res.messages[0]
    ctx = StageContext(p, FakeRunner().on(["vvp"], RunResult(0, "PASS\n", "")))
    check.run(ctx)
    assert sim.run(ctx).status == PASS


# ---- LibreLane stages: fail versus error ---------------------------------------------------------------------------

class FlowRunner:
    """Answers `librelane` calls like the tool would: writes step directories with a state into the mounted build
    directory (cumulative metrics, as the real run directory has them) and returns a scripted result."""

    def __init__(self, pdk="sky130A", metrics=None, rc=0, out="", timed_out=False, steps=3, irdrop=True):
        self.pdk, self.rc, self.out, self.timed_out, self.steps = pdk, rc, out, timed_out, steps
        self.irdrop = irdrop          # True: the recorded report of the PDK; a string: that text; False: no report
        self.metrics = metrics if metrics is not None else flat(pdk)
        self.calls = []
        self.final = True
        self.other = FakeRunner().on(["vvp"], RunResult(0, "PASS\n", "")).on(["sh"], RunResult(0, VERSION_OUT, ""))

    def run(self, argv, cwd, mounts=(), env=None, timeout=None):
        self.calls.append(tuple(argv))
        if argv[0] != "librelane":
            return self.other.run(argv, cwd, mounts, env, timeout)
        build = next(Path(m.host) for m in mounts if m.container == settings.BUILD_MOUNT)
        rd = build / settings.RUNS_DIR / settings.RUN_TAG
        for i in range(1, self.steps + 1):
            d = rd / f"{i:02d}-step{i}"
            d.mkdir(parents=True, exist_ok=True)
            (d / "state_out.json").write_text(json.dumps({"metrics": self.metrics}))
        if "OpenROAD.IRDropReport" in argv and self.irdrop is not False:
            d = rd / "56-openroad-irdropreport"
            d.mkdir(parents=True, exist_ok=True)
            (d / "irdrop.rpt").write_text((FIXTURES / f"irdrop_{self.pdk}.rpt").read_text() if self.irdrop is True else self.irdrop)
        if "-T" not in argv and not self.rc and self.final:                       # the last slice ends with the final views
            for rel in ("final/gds/counter8.gds", "final/nl/counter8.nl.v"):
                (rd / rel).parent.mkdir(parents=True, exist_ok=True)
                (rd / rel).write_bytes(b"x")
        if self.rc:
            (rd / "error.log").write_text("1 Lint errors found.\n")
        return RunResult(self.rc, self.out, "", self.timed_out)


def checked(example, name="counter8", pdk=None):
    p = example(name)
    ctx = StageContext(p, FakeRunner(), pdk)
    from icflow.pipeline.stages import check
    assert check.run(ctx).status == PASS
    return ctx


@pytest.mark.parametrize("pdk", PDKS)
def test_flow_stages_pass_with_recorded_metrics(example, pdk):
    ctx = checked(example, pdk=pdk)
    ctx.runner = FlowRunner(pdk)
    for mod in (synth, pnr, sta, signoff):
        res = mod.run(ctx)
        assert res.status == PASS, res.messages
        assert (ctx.build_dir / f"raw/{mod.__name__.rsplit('.', 1)[1]}.metrics.json").is_file()
    assert res.metrics["lvs_mismatches"] == 0
    first, last = ctx.runner.calls[0], ctx.runner.calls[-1]
    assert "--overwrite" in first and "--overwrite" not in last
    assert (ctx.build_dir / "config.json").is_file() and (ctx.build_dir / "logs/signoff.log").is_file()


def test_sta_gate_fails_on_negative_slack_even_when_the_tool_exits_zero(example):
    ctx = checked(example)
    m = flat("sky130A")
    m["timing__hold__ws"] = -0.25
    ctx.runner = FlowRunner(metrics=m)
    res = sta.run(ctx)
    assert res.status == FAIL and res.messages == ["sta: negative hold slack: sta.hold_slack_ns = -0.25"]


def test_signoff_gate_fails_with_counts_when_a_checker_stopped_the_flow(example):
    ctx = checked(example)
    m = flat("sky130A")
    m.update({"magic__drc_error__count": 3, "design__lvs_error__count": 2})
    out = "Running 'Magic.DRC' at x\nRunning 'Checker.MagicDRC' at y\n[ERROR] 3 DRC errors found.\n"
    ctx.runner = FlowRunner(metrics=m, rc=2, out=out)
    res = signoff.run(ctx)
    assert res.status == FAIL
    assert res.messages == ["signoff: 3 Magic DRC violations", "signoff: 2 LVS mismatches"]
    assert res.metrics["drc_violations"] == 3


def test_checker_without_gate_violation_is_a_fail_with_the_checker_message(example):
    ctx = checked(example)
    ctx.runner = FlowRunner(metrics={}, rc=2, out="Running 'Yosys.Synthesis' at x\nRunning 'Checker.LintErrors' at y\n")
    res = synth.run(ctx)
    assert res.status == FAIL
    assert "Checker.LintErrors" in res.messages[0] and "logs/synth.log" in res.messages[0]
    assert res.messages[1] == "1 Lint errors found."


def test_tool_crash_is_an_error_with_log_tail_and_ignores_stale_metrics(example):
    ctx = checked(example)
    m = flat("sky130A")
    m["timing__setup__ws"] = -9.0                                # left over from an earlier step: must not decide
    out = "Running 'OpenROAD.STAPostPNR' at x\nSegmentation fault\n"
    ctx.runner = FlowRunner(metrics=m, rc=139, out=out)
    res = sta.run(ctx)
    assert res.status == ERROR and "OpenROAD.STAPostPNR" in res.messages[0] and "exit 139" in res.messages[0]
    assert "logs/sta.log" in res.messages[0] and len(res.messages) > 1


def test_timeout_and_missing_metrics_and_missing_tool_are_errors(example):
    ctx = checked(example)
    ctx.runner = FlowRunner(timed_out=True, rc=124)
    res = pnr.run(ctx)
    assert res.status == ERROR and "did not finish" in res.messages[0]
    m = flat("sky130A")
    del m["design__lvs_error__count"]
    ctx.runner = FlowRunner(metrics=m)
    res = signoff.run(ctx)
    assert res.status == ERROR and "signoff.lvs_mismatches (design__lvs_error__count)" in res.messages[0]
    ctx.runner = FlowRunner(steps=0)                             # exit 0 and nothing in the run directory
    import shutil
    shutil.rmtree(ctx.build_dir / "runs", ignore_errors=True)
    assert synth.run(ctx).status == ERROR
    from icflow.tools.runner import ToolUnavailable

    class Gone:
        def run(self, *a, **k):
            raise ToolUnavailable("no docker")
    ctx.runner = Gone()
    res = synth.run(ctx)
    assert res.status == ERROR and "no docker" in res.messages[0]


def test_failed_step_is_the_last_running_line():
    assert failed_step("Running 'A.B' at x\nnoise\nRunning 'Checker.C' at y\n") == "Checker.C"
    assert failed_step("nothing") is None


@pytest.mark.parametrize("pdk", PDKS)
def test_gate_level_tests_use_the_final_netlist_and_the_pdk_models(example, pdk):
    ctx = checked(example, pdk=pdk)
    runner = FlowRunner(pdk)
    ctx.runner = runner
    nl = ctx.build_dir / "runs/icflow/final/nl/counter8.nl.v"
    res = signoff.run(ctx)
    assert res.status == PASS and res.metrics["tests"]["counter8_gate"]["passed"] is True
    comp = list(next(c for c in runner.other.calls if c.argv[0] == "iverilog").argv)
    info = settings.PDKS[pdk]
    assert "/work/runs/icflow/final/nl/counter8.nl.v" in comp
    assert all(f"{info.models_dir}/{f}" in comp for f in info.model_files)
    assert all(f"-D{d}" in comp for d in info.sim_defines) and "-DFUNCTIONAL" in comp
    assert ("-DUNIT_DELAY=" in comp) == (pdk == "sky130A")
    runner.other = FakeRunner().on(["vvp"], RunResult(0, "FAIL\n", ""))
    res = signoff.run(ctx)
    assert res.status == FAIL and "gate test counter8_gate failed" in res.messages[-1]
    runner.final = False
    nl.unlink()
    res = signoff.run(ctx)
    assert res.status == ERROR and "netlist" in res.messages[-1]


# ---- gds, manifest, versions ------------------------------------------------------------------------------------------------

def test_versions_parse_and_cache(tmp_path):
    assert versions.parse(VERSION_OUT) == {"iverilog": "Icarus Verilog version 14.0", "librelane": "LibreLane v3.1.0.dev6",
                                           "yosys": "Yosys 0.71"}
    fr = FakeRunner().on(["sh"], RunResult(0, VERSION_OUT, ""))
    assert versions.tool_versions(fr, tmp_path)["yosys"] == "Yosys 0.71"
    assert versions.tool_versions(fr, tmp_path)["yosys"] == "Yosys 0.71"
    assert len(fr.calls) == 1                                    # queried once, then cached


def test_gds_stage_copies_and_writes_the_manifest(example):
    import hashlib
    ctx = checked(example)
    ctx.runner = FakeRunner().on(["sh"], RunResult(0, VERSION_OUT, ""))
    assert gds.run(ctx).status == ERROR                          # no GDS yet
    g = ctx.build_dir / "runs/icflow/final/gds/counter8.gds"
    g.parent.mkdir(parents=True)
    g.write_bytes(b"")
    res = gds.run(ctx)
    assert res.status == ERROR and "empty" in res.messages[0]
    g.write_bytes(b"GDSBYTES")
    (ctx.build_dir / "runs/icflow/final/render").mkdir()
    (ctx.build_dir / "runs/icflow/final/render/counter8.png").write_bytes(b"png")
    res = gds.run(ctx)
    assert res.status == PASS and res.metrics == {"gds_bytes": 8}
    assert sorted(res.artifacts) == ["out/counter8.gds", "out/counter8.png", "out/manifest.json"]
    man = json.loads((ctx.build_dir / "out/manifest.json").read_text())
    assert man["files"]["counter8.gds"] == {"bytes": 8, "sha256": hashlib.sha256(b"GDSBYTES").hexdigest()}
    assert man["pdk"] == "sky130A" and man["cell_library"] == "sky130_fd_sc_hd" and man["image"] == settings.image_ref()
    assert man["tool_versions"]["yosys"] == "Yosys 0.71" and len(man["project_hash"]) == 16
    assert (ctx.build_dir / "out/manifest.json").read_text() == (ctx.build_dir / "out/manifest.json").read_text()


# ---- doctor ---------------------------------------------------------------------------------------------------------------------

def test_doctor_reports_each_problem_with_the_fix():
    ok = FakeRunner(default=RunResult(0, "27.0\n", ""))
    assert doctor.diagnose(ok) == []
    missing = FakeRunner().on(["docker", "image"], RunResult(1, "", "No such image"))
    (msg,) = doctor.diagnose(missing)
    assert settings.pull_command() in msg and settings.pull_command() == f"docker pull {settings.image_ref()}"
    nodocker = FakeRunner(default=RunResult(127, "", "docker: not found"))
    assert "not installed" in doctor.diagnose(nodocker)[0]
    down = FakeRunner().on(["docker", "version"], RunResult(1, "", "Cannot connect to the Docker daemon"))
    assert "daemon" in doctor.diagnose(down)[0]


def test_doctor_cli_exit_codes(capsys):
    assert main(["doctor"], runner=FakeRunner(default=RunResult(0, "x", ""))) == 0
    assert "doctor: OK" in capsys.readouterr().out
    assert main(["doctor"], runner=FakeRunner().on(["docker", "image"], RunResult(1, "", "no"))) == 1
    assert "docker pull" in capsys.readouterr().out


# ---- check rules, report ------------------------------------------------------------------------------------------------------

def test_check_rejects_zero_or_several_clocks_and_unknown_pdk(example):
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: d.update(clocks=[{"port": "clk", "period_ns": 20}, {"port": "en", "period_ns": 10}]))
    _, issues = check_project(p)
    (m,) = [i for i in issues if i.code == "multi-clock"]
    assert "not supported yet" in m.message and "exactly one clock" in m.message
    edit_yaml(p / "chip.yaml", lambda d: d.update(clocks=[]))
    assert "no-clock" in [i.code for i in check_project(p)[1]]
    p2 = example("uart_tx")
    _, issues = check_project(p2, "asap7")
    assert [i.code for i in issues] == ["unknown-pdk"]


def test_report_line_has_metrics_and_wall_time_and_is_deterministic(example):
    p = example()
    g = p / "build/sky130A/runs/icflow/final/gds/counter8.gds"
    r = FlowRunner()
    st = engine.run_pipeline(p, r)
    assert st["verdict"]["ok"], st["verdict"]
    assert g.is_file() and all("wall_s" in s for s in st["stages"] if s["status"] != "skipped")
    text = (p / "build/sky130A/REPORT.md").read_text()
    assert re.search(r"- sta: OK \(setup slack 13\.855 ns @ max_ss_100C_1v60, hold slack 0\.11925 ns @ min_ff_n40C_1v95, max slew 0, max cap 0, power 6\.2147e-05 W\), \d+ s", text)
    assert re.search(r"- signoff: OK \(DRC 0, LVS 0, antenna 0, XOR 0\), \d+ s", text)
    assert re.search(r"- pnr: OK \(die 1772\.4 um2, util 0\.8254, instances 93, route DRC 0\)", text)
    project, _ = check_project(p)
    assert render(project, json.loads((p / "build/sky130A/status.json").read_text())) == text


# ---- sta: every corner, slew and cap gates, fanout warning, IR drop ----------------------------------------------------
# Fixtures are cut from the real LibreLane metrics of the rv32i_core example before the slew/cap fix.

def prefix(pdk):
    return json.loads((FIXTURES / f"sta_rv32i_prefix_{pdk}.json").read_text())


@pytest.mark.parametrize("pdk,slew_corner,slew,cap,fanout", [("sky130A", "max_ss_100C_1v60", 2659, 3, 3),
                                                              ("gf180mcuD", "max_ss_125C_4v50", 375, 106, 3)])
def test_per_corner_metrics_from_a_real_run_find_the_worst_corner(pdk, slew_corner, slew, cap, fanout):
    got, missing = normalize("sta", prefix(pdk) | {"design__max_fanout_violation__count": 3, "power__total": 0.1})
    assert len(got["corners"]) == 9 and set(got["corners"][slew_corner]) == {
        "setup_slack_ns", "hold_slack_ns", "max_slew_violations", "max_cap_violations", "max_fanout_violations"}
    assert got["max_slew_violations"] == slew and got["max_slew_corner"] == slew_corner
    assert got["max_cap_violations"] == cap
    # the tool's aggregate is the worst row: setup in the slow corner, hold in the fast one
    assert got["setup_slack_ns"] == min(c["setup_slack_ns"] for c in got["corners"].values())
    assert got["setup_slack_corner"].split("_")[1] == "ss" and got["hold_slack_corner"].split("_")[1] == "ff"


def test_aggregate_that_hides_a_corner_is_not_trusted():
    """The gates see the worst of the aggregate and of every corner, so a tool that under-reports the aggregate cannot hide one."""
    raw = {"timing__setup__ws": 5.0, "timing__hold__ws": 0.2, "design__max_slew_violation__count": 0,
           "design__max_cap_violation__count": 0, "design__max_fanout_violation__count": 0, "power__total": 1.0,
           "timing__setup__ws__corner:a_ss": -0.5, "timing__setup__ws__corner:b_tt": 4.0,
           "design__max_slew_violation__count__corner:a_ss": 7, "design__max_slew_violation__count__corner:b_tt": 0}
    got, _ = normalize("sta", raw)
    assert got["setup_slack_ns"] == -0.5 and got["setup_slack_corner"] == "a_ss" and got["max_slew_violations"] == 7
    msgs = gate_violations("sta", got)
    assert msgs == ["negative setup slack: sta.setup_slack_ns = -0.5 in a_ss", "7 max-slew violations in a_ss"]


def test_gate_messages_name_every_violating_corner():
    got, _ = normalize("sta", prefix("sky130A") | {"design__max_fanout_violation__count": 3, "power__total": 0.1})
    msgs = gate_violations("sta", got)
    assert msgs[0].startswith("2659 max-slew violations in max_ss_100C_1v60, the worst corner (")
    assert "nom_tt_025C_1v80 57" in msgs[0] and "max_ff_n40C_1v95 5" in msgs[0]
    assert msgs[1].startswith("3 max-capacitance violations in max_ss_100C_1v60")
    assert not any("slack" in m or "fanout" in m for m in msgs)       # slack is fine, fanout is not a gate


def sta_flow(example, metrics, pdk="sky130A"):
    ctx = checked(example, pdk=pdk)
    ctx.runner = FlowRunner(pdk, metrics=metrics)
    return sta.run(ctx), ctx


def test_sta_fails_on_slew_or_cap_violations_in_any_corner_even_when_the_tool_exits_zero(example):
    m = flat("sky130A") | prefix("sky130A")
    res, _ = sta_flow(example, m)
    assert res.status == FAIL
    assert res.messages[0].startswith("sta: 2659 max-slew violations in max_ss_100C_1v60")
    assert res.metrics["corners"]["nom_tt_025C_1v80"]["max_slew_violations"] == 57


def test_sta_cap_violations_alone_fail_too(example):
    only_cap = flat("sky130A") | {k: (0 if "slew_violation" in k else v) for k, v in prefix("sky130A").items()}
    res, _ = sta_flow(example, only_cap)
    gate = [m for m in res.messages if not m.startswith("warning")]
    assert res.status == FAIL and len(gate) == 1 and "max-slew" not in gate[0]
    assert gate[0].startswith("sta: 3 max-capacitance violations in max_ss_100C_1v60, the worst corner (")


def test_one_bad_corner_fails_even_when_the_default_corner_is_clean(example):
    m = flat("sky130A")
    m.update({"design__max_slew_violation__count__corner:nom_tt_025C_1v80": 0,
              "design__max_slew_violation__count__corner:max_ss_100C_1v60": 1,
              "design__max_slew_violation__count": 0})                 # an aggregate that missed it
    res, _ = sta_flow(example, m)
    assert res.status == FAIL and res.messages == ["sta: 1 max-slew violations in max_ss_100C_1v60"]


def test_fanout_is_a_warning_not_a_gate(example):
    m = flat("sky130A") | {"design__max_fanout_violation__count": 3,
                          "design__max_fanout_violation__count__corner:max_ss_100C_1v60": 3}
    res, _ = sta_flow(example, m)
    assert res.status == PASS and res.metrics["max_fanout_violations"] == 3
    assert res.messages == ["warning: 3 max-fanout violations in max_ss_100C_1v60 (a soft guideline, does not block the verdict)"]


def test_power_grid_violations_are_a_pnr_gate(example):
    ctx = checked(example)
    ctx.runner = FlowRunner(metrics=flat("sky130A") | {"design__power_grid_violation__count": 2})
    res = pnr.run(ctx)
    assert res.status == FAIL and res.messages == ["pnr: 2 power grid violations"]


@pytest.mark.parametrize("pdk,nets,supply,worst_net", [("sky130A", {"VPWR", "VGND"}, 1.8, "VPWR"), ("gf180mcuD", {"VDD", "VSS"}, 5.0, "VDD")])
def test_irdrop_report_parse_on_real_reports(pdk, nets, supply, worst_net):
    rows = irdrop.parse_report((FIXTURES / f"irdrop_{pdk}.rpt").read_text())
    assert set(rows) == nets and rows[worst_net]["supply_v"] == supply and rows[worst_net]["corner"].startswith("nom_tt")
    name, row = irdrop.worst(rows)
    assert name == worst_net and 0 < row["worst_drop_fraction"] < 0.001
    assert rows[worst_net]["worst_drop_fraction"] == rows[worst_net]["worst_drop_v"] / supply


def ir_status(res):
    return {"project": "p", "pdk": "sky130A", "verdict": {"ok": res.status == PASS, "reasons": []},
            "stages": [dict(res.as_dict(), wall_s=1)]}


def ir_sta(example, report=True, limit=None, p=None):
    """The sta stage on a copy of counter8 whose IR drop report is the recorded one (or `report`); `limit` sets
    max_ir_drop_pct. Run again on the same copy with `p`."""
    p = p or example()
    if limit is not None:
        edit_yaml(p / "chip.yaml", lambda d: d.update(max_ir_drop_pct=limit))
    ctx = StageContext(p, FlowRunner(irdrop=report), None)
    from icflow.pipeline.stages import check
    assert check.run(ctx).status == PASS
    return sta.run(ctx), p


def test_sta_irdrop_under_the_default_limit_passes_and_the_report_shows_it(example):
    res, _ = ir_sta(example)
    assert res.status == PASS and res.metrics["ir_drop_worst_net"] == "VPWR" and res.metrics["ir_drop"]["VPWR"]["supply_v"] == 1.8
    assert res.metrics["ir_drop_limit_pct"] == 5.0 and res.metrics["ir_drop_violations"] == 0
    assert all(r["ok"] for r in res.metrics["ir_drop"].values())
    text = render(None, ir_status(res))
    assert "IR drop VPWR (nom_tt_025C_1v80): worst 0.164 mV = 0.0091111 % of the supply, need <= 5 %: ok" in text
    assert "no limit set" not in text
    assert "max slew 0 @" not in text and "max slew 0, max cap 0" in text


def test_sta_fails_when_a_net_is_over_the_irdrop_limit_and_names_net_corner_value_and_limit(example):
    res, _ = ir_sta(example, limit=0.005)      # VPWR 0.0091 %: over; VGND 0.0087 %: over too
    assert res.status == FAIL and res.metrics["ir_drop_violations"] == 2 and res.metrics["ir_drop"]["VPWR"]["ok"] is False
    assert res.messages[0] == "sta: IR drop VGND in nom_tt_025C_1v80: 0.008722 % of the supply, limit 0.005 % (max_ir_drop_pct)"
    assert any(m.startswith("sta: IR drop VPWR in nom_tt_025C_1v80: 0.009111 %") for m in res.messages)
    text = render(None, ir_status(res))
    assert "need <= 0.005 %: FAIL" in text and "need <= 5 %" not in text


def test_irdrop_limit_applies_per_net(example):
    res, _ = ir_sta(example, limit=0.009)      # only VPWR (0.0091 %) is over
    assert res.status == FAIL and res.metrics["ir_drop_violations"] == 1
    assert res.metrics["ir_drop"]["VGND"]["ok"] is True and "VGND" not in " ".join(res.messages)


def test_irdrop_limit_is_inclusive_and_a_project_can_raise_it(example):
    res, p = ir_sta(example, limit=0.0091112)
    assert res.status == PASS
    res, _ = ir_sta(example, limit=100, p=p)
    assert res.status == PASS and res.metrics["ir_drop_limit_pct"] == 100.0


@pytest.mark.parametrize("report", [False, "no report of any net here\n"])
def test_missing_irdrop_result_is_an_error_not_a_pass(example, report):
    res, _ = ir_sta(example, report=report)
    assert res.status == ERROR and "IR drop result is missing" in res.messages[0]
    assert "ir_drop_worst_net" not in res.metrics and res.metrics["ir_drop_violations"] is None
    assert "IR drop: no result, need <= 5 %: FAIL (missing)" in render(None, ir_status(res))


def test_missing_irdrop_result_does_not_hide_another_failure(example):
    ctx = checked(example)
    ctx.runner = FlowRunner(metrics=flat("sky130A") | {"design__max_slew_violation__count": 3}, irdrop=False)
    res = sta.run(ctx)
    assert res.status == FAIL and "max-slew" in res.messages[0] and "IR drop result is missing" in res.messages[-1]


@pytest.mark.parametrize("value", ["5", True, 0, -1, 100.5, None])
def test_invalid_irdrop_limit_is_a_check_error(example, value):
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: d.update(max_ir_drop_pct=value if value is not None else "x"))
    _, issues = check_project(p)
    errs = [i for i in issues if i.severity == "error" and i.where == "max_ir_drop_pct"]
    assert len(errs) == 1 and errs[0].code in ("bad-type", "bad-value")


@pytest.mark.parametrize("value,expect", [(None, 5.0), (2, 2.0), (0.5, 0.5), (100, 100.0)])
def test_irdrop_limit_loads(example, value, expect):
    p = example()
    if value is not None:
        edit_yaml(p / "chip.yaml", lambda d: d.update(max_ir_drop_pct=value))
    project, issues = check_project(p)
    assert not [i for i in issues if i.severity == "error"] and project.max_ir_drop_pct == expect


def test_report_names_the_corner_of_a_violation_and_the_fanout_warning(example):
    res, _ = sta_flow(example, flat("sky130A") | prefix("sky130A"))
    status = {"project": "p", "pdk": "sky130A", "verdict": {"ok": False, "reasons": ["sta failed"]},
              "stages": [dict(res.as_dict(), wall_s=1)]}
    text = render(None, status)
    assert "max slew 2659 @ max_ss_100C_1v60, max cap 3 @ max_ss_100C_1v60" in text
    assert "setup slack 16.827 ns @ max_ss_100C_1v60" in text


def test_librelane_checkers_look_at_every_corner(example):
    cfg = librelane.make_config(checked(example).project)
    assert cfg["MAX_SLEW_VIOLATION_CORNERS"] == ["*"] and cfg["MAX_CAP_VIOLATION_CORNERS"] == ["*"]


@pytest.mark.parametrize("pdk", sorted(settings.PDKS))
def test_repair_config_repairs_in_the_slow_corner_with_extracted_wire_capacitance(example, pdk):
    info = settings.PDKS[pdk]
    cfg = librelane.make_config(checked(example, pdk=pdk).project)
    # slew/cap in the slow corner, hold in the fast one where the data table says it is safe (not on gf180mcuD)
    assert cfg["RSZ_CORNERS"] == [info.default_slow_corner, *([info.default_fast_corner] if info.default_fast_corner else [])]
    assert cfg.get("DESIGN_REPAIR_MAX_SLEW_PCT") == cfg.get("DESIGN_REPAIR_MAX_CAP_PCT") == info.repair_margin_pct
    assert cfg["CTS_DISTANCE_BETWEEN_BUFFERS"] == info.cts_buffer_distance_um
    assert cfg.get("CTS_CLK_BUFFERS") == (list(info.cts_clk_buffers) if info.cts_clk_buffers else None)
    # one entry per RC prefix; the slowest corner's RC is the largest capacitance, the fastest's the smallest
    rc = cfg["LAYERS_RC"]
    assert set(rc) == {"nom_*", "min_*", "max_*"}
    for layer in rc["nom_*"]:
        caps = {k: rc[k][layer]["cap"] for k in rc}
        assert caps["min_*"] < caps["nom_*"] < caps["max_*"]
        assert rc["nom_*"][layer]["res"] == rc["max_*"][layer]["res"] > 0
    assert settings.slowest_corner([info.default_slow_corner]) == info.default_slow_corner
    json.dumps(cfg)                                                                 # plain data: it goes into config.json


def test_repair_corner_follows_the_corners_a_profile_sets(example):
    """Tiny Tapeout runs gf180mcuD at 3.3 V: the repair corner must be one of the corners the run has."""
    project = checked(example).project
    profile = {"STA_CORNERS": ["nom_tt_025C_3v30", "max_ss_125C_3v00", "min_ff_n40C_3v60"], "DEFAULT_CORNER": "nom_tt_025C_3v30"}
    assert librelane.repair_config(project, profile)["RSZ_CORNERS"] == ["max_ss_125C_3v00", "min_ff_n40C_3v60"]   # sky130A project: the fast corner is the profile's
    # a PDK whose profile libraries OpenROAD cannot repair with (settings.PdkInfo.repair_with_profile): nothing is added
    assert settings.PDKS["sky130A"].repair_with_profile and not settings.PDKS["gf180mcuD"].repair_with_profile


def test_sky130_repairs_hold_in_the_fastest_corner_and_gf180_in_the_slow_corner_only():
    """Slew and capacitance fail in the slowest corner, hold in the fastest. gf180mcuD with both corners left slew violations
    on uart_tx that the slow corner alone repairs."""
    sky, gf = settings.PDKS["sky130A"], settings.PDKS["gf180mcuD"]
    assert settings.fastest_corner([sky.default_fast_corner]) == sky.default_fast_corner == "min_ff_n40C_1v95"
    assert gf.default_fast_corner == ""


def test_repair_margin_stays_below_the_resizer_bail_out_of_weak_drivers():
    """With 50 percent the slew budget (0.246 ns on sky130A) falls to 2.3 times driver resistance times repeater
    capacitance and the resizer leaves nets of single-size cells (a222oi_1) unrepaired (RSZ-0170); 40 does not."""
    assert settings.PDKS["sky130A"].repair_margin_pct == 40
