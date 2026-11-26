"""The spice stage: the text work on the PDK netlists, the reading of OpenSTA reports, the deck for ngspice, the delay
measurement, and the stage with a scripted tool container. The real tools run in `test_icflow_spice_slow.py`."""

import json
from pathlib import Path

import pytest
from conftest import edit_yaml

from icflow import settings
from icflow.core.model import active_stages
from icflow.core.validate import check_project
from icflow.pipeline.stages import StageContext, check, spice
from icflow.pipeline.trace import trace
from icflow.tools import spicepath as sp
from icflow.tools.runner import FakeRunner, RunResult

CELLS = """* a comment
.subckt sky130_fd_sc_hd__inv_1 A VGND VNB VPB VPWR Y
X0 Y A VGND VNB sky130_fd_pr__nfet_01v8 w=650000u l=150000u
X1 VPWR A Y VPB sky130_fd_pr__pfet_01v8_hvt w=1e+06u l=150000u
.ends

.subckt sky130_fd_sc_hd__tapvpwrvgnd_1 VGND VPB VPWR
.ends

.subckt sky130_fd_sc_hd__buf_1 A VGND VNB VPB VPWR X
X0 a_1# A VGND VNB sky130_fd_pr__nfet_01v8 w=420000u l=150000u
X1 X a_1# VPWR VPB sky130_fd_sc_hd__inv_1
.ends
"""

REPORT = """Warning 198: x
ICFLOW_PATH setup
Startpoint: _333_ (rising edge-triggered flip-flop clocked by clk)
Endpoint: busy (output port clocked by clk)
Path Group: clk
Path Type: max

    Delay      Time   Description
-------------------------------------------------------------
   0.0000    0.0000   clock clk (rise edge)
   0.0000    0.0000   clock source latency
   0.0436    0.0436 ^ clk (in)
   0.1594    0.2030 ^ clkbuf_0_clk/X (sky130_fd_sc_hd__clkbuf_16)
   0.0006    0.2036 ^ _333_/CLK (sky130_fd_sc_hd__dfxtp_1)
   0.3158    0.5194 v _333_/Q (sky130_fd_sc_hd__dfxtp_1)
   0.1949    0.7143 v output11/X (sky130_fd_sc_hd__buf_2)
   0.0009    0.7152 v busy (out)
             0.7152 data arrival time

  20.0000   20.0000   clock clk (rise edge)
  -4.0000   15.7500   output external delay
            15.7500   data required time
-------------------------------------------------------------
            13.8975   slack (MET)


ICFLOW_PATH setup
Startpoint: start (input port clocked by clk)
Endpoint: _311_ (rising edge-triggered flip-flop clocked by clk)
    Delay      Time   Description
-------------------------------------------------------------
   0.0000    0.0000   clock clk (rise edge)
   4.0000    4.0000   input external delay
   0.0000    4.0000 v start (in)
   0.1581    4.1581 v input10/X (sky130_fd_sc_hd__buf_1)
   0.2000    4.3581 ^ _311_/D (sky130_fd_sc_hd__dfxtp_1)
             4.3581 data arrival time
            -0.5000   slack (VIOLATED)
"""

CLOCK_DECK = """* Path from _333_/Q v to busy v
.include "/work/spice/models.sp"
.include "p1.sp_1.subckt"
.tran 1e-13 6.2e-08

.print tran v(clk) v(busy)

v1 clk 0 pwl(
+0.000e+00 0.000e+00
+5.231e-11 1.800e+00
+9.946e-09 1.800e+00
+)

xstage4 _333_/CLK _333_/Q stage4
.subckt stage4 _333_/CLK _333_/Q
x_333_ _333_/CLK _333_/D _333_/VGND _333_/Q sky130_fd_sc_hd__dfxtp_1
v1 _333_/D 0 0.000
v2 _333_/VGND 0 0.000
.ends

.end
"""


def test_sta_parseable_removes_parameters_physical_cells_and_defines_the_device_models():
    t = sp.sta_parseable(CELLS)
    assert "w=" not in t and "l=150000u" not in t
    assert "tapvpwrvgnd" not in t                         # no signal pins: OpenSTA refuses it
    assert ".subckt sky130_fd_pr__nfet_01v8 d g s b\n.ends" in t
    assert ".subckt sky130_fd_pr__pfet_01v8_hvt d g s b" in t
    assert t.count(".subckt sky130_fd_sc_hd__inv_1") == 1          # a cell that is defined is not stubbed
    assert "X1 X a_1# VPWR VPB sky130_fd_sc_hd__inv_1" in t


def test_restore_subckts_puts_the_original_definitions_back_and_drops_the_stubs():
    written = sp.sta_parseable(CELLS).replace("tapvpwrvgnd", "x")
    written = ".subckt sky130_fd_sc_hd__inv_1 A VGND VNB VPB VPWR Y\nX0 Y A VGND VNB sky130_fd_pr__nfet_01v8\n.ends\n" \
              ".subckt sky130_fd_pr__nfet_01v8 d g s b\n.ends\n"
    out = sp.restore_subckts(written, CELLS)
    assert "w=650000u l=150000u" in out and "sky130_fd_pr__nfet_01v8 d g s b" not in out and out.count(".subckt") == 1


def test_parse_reports_takes_the_path_from_the_first_pin_to_the_data_arrival():
    reps = sp.parse_reports(REPORT)
    assert [r.kind for r in reps] == ["setup", "setup"]
    a, b = reps
    assert (a.startpoint, a.endpoint, a.slack_ns) == ("_333_", "busy", 13.8975)
    assert [h.pin for h in a.hops] == ["clk", "clkbuf_0_clk/X", "_333_/CLK", "_333_/Q", "output11/X", "busy"]
    assert [h.edge for h in a.hops] == ["rise", "rise", "rise", "fall", "fall", "fall"]
    assert a.hops[3].cell == "sky130_fd_sc_hd__dfxtp_1" and a.hops[0].cell == ""
    assert a.sta_delay_ns == pytest.approx(0.7152 - 0.0436)
    # the input path: the "input external delay" row is not a pin; the first pin is the port, whatever its arrival
    assert [h.pin for h in b.hops][:2] == ["start", "input10/X"]
    assert b.sta_delay_ns == pytest.approx(0.3581) and b.slack_ns == -0.5


def test_launch_flop_is_the_first_clock_pin_to_output_pair_of_one_cell():
    a, b = sp.parse_reports(REPORT)
    assert sp.launch_flop(a.hops) == 3 and sp.launch_flop(b.hops) is None


def test_deck_for_a_flop_path_prerolls_the_state_and_measures_after_the_second_edge():
    a = sp.parse_reports(REPORT)[0]
    text, start = sp.deck(CLOCK_DECK, "p1.real.subckt", a.hops, 1.8, 2e-9, "/work/spice/p1.wave")
    assert '.include "p1.real.subckt"' in text and ".print" not in text
    assert "uic" not in text and ".ic " not in text                                # plain DC start, the pre-roll does the rest
    d_src = text.split("v1 _333_/D 0 pwl(")[1].split("+)")[0]
    assert d_src.split()[1] == "1.800000e+00" and d_src.split("\n")[-2].endswith("0.000000e+00")      # opposite level, then the real one
    clk = text.split("v1 clk 0 pwl(")[1].split("+)")[0].split()
    levels = clk[1::2]
    assert levels[:6] == ["0.000000e+00", "0.000000e+00", "1.800000e+00", "1.800000e+00", "0.000000e+00", "0.000000e+00"]
    assert start == pytest.approx(1.45e-9) and ".tran" in text and "3.5" in text.split(".tran")[1].split("\n")[0].split()[1][:3]
    assert "wrdata /work/spice/p1.wave v(clk) v(clkbuf_0_clk/X) v(_333_/CLK) v(_333_/Q) v(output11/X) v(busy)" in text
    assert text.rstrip().endswith(".end") and ".endc" in text


def test_deck_for_a_port_path_delays_the_source_and_renames_bus_bits():
    deck = "* p\n.include \"p2.sp_1.subckt\"\n.tran 1e-13 5e-9\nv1 start 0 pwl(\n+0.000e+00 1.800e+00\n+1.322e-11 0.000e+00\n+)\n.end\n"
    b = sp.parse_reports(REPORT)[1]
    b.hops.append(sp.Hop("count[3]", "rise", 4.4, ""))
    text, start = sp.deck(deck, "p2.real.subckt", b.hops, 1.8, 1e-9, "/w/p2.wave")
    assert "+5.132200e-10 0.000000e+00" in text and "+0.000000e+00 1.800000e+00" in text      # shifted by the pre-roll
    assert "count__lb3__rb" in text and "[" not in text and start == pytest.approx(0.25e-9)


def test_crossing_and_measure():
    t = [i * 1e-11 for i in range(400)]
    src = [min(1.8, max(0.0, (x - 2e-10) / 1e-10 * 1.8)) for x in t]                     # rises 0.2 .. 0.3 ns
    end = [min(1.8, max(0.0, (x - 1e-9) / 2e-10 * 1.8)) for x in t]                      # rises 1.0 .. 1.2 ns
    assert sp.crossing(t, src, 0.9, True) == pytest.approx(2.5e-10, abs=1e-12)
    assert sp.crossing(t, src, 0.9, False) is None
    rep = sp.PathReport("setup", "a", "b", [sp.Hop("a", "rise", 0.0), sp.Hop("b", "rise", 1.0)], 3.0)
    r = sp.measure(rep, t, [src, end], 1.8)
    assert r.spice_ns == pytest.approx(0.85, abs=0.002) and r.error_pct == pytest.approx(-15.0, abs=0.3)
    assert r.per_pin[0] == ["a", 0.0, 0.0] and r.per_pin[1][1] == 1.0
    flat = sp.measure(rep, t, [src, [0.0] * len(t)], 1.8)
    assert flat.spice_ns is None and "did not switch" in flat.note            # no delay is invented
    # t_start: an edge before it is not the edge of the path
    assert sp.measure(rep, t, [src, end], 1.8, t_start=5e-10).spice_ns is None


def test_read_waves():
    t, w = sp.read_waves(" 0 1.0 0 2.0\n 1e-9 1.5 1e-9 2.5\n", 2)
    assert t == [0.0, 1e-9] and w == [[1.0, 1.5], [2.0, 2.5]]


def test_sta_script_names_the_files_and_collects_the_endpoints_before_writing():
    s = sp.sta_script("L.lib", "n.v", "top", "t.sdc", "t.spef", "/w/p", "/w/c.sp", "/w/m.sp", "VPWR", "VGND", 3, 1)
    assert "read_spef t.spef" in s and "lappend todo" in s
    assert s.index("lappend todo") < s.index("write_path_spice")        # the path objects are gone after the first write
    assert "-power VPWR -ground VGND -simulator ngspice" in s and "[list max 3 setup] [list min 1 hold]" in s


# ---- the stage with a scripted container ----------------------------------------------------------------------------

RESOLVED = {"DEFAULT_CORNER": "nom_tt_025C_1v80", "PDK_ROOT": "/foss/pdks", "VDD_PIN": "VPWR", "GND_PIN": "VGND",
            "CELL_LIBS": {"*_tt_025C_1v80": ["/foss/x/tt.lib.gz"], "*_ss_100C_1v60": ["/foss/x/ss.lib.gz"]},
            "CELL_SPICE_MODELS": ["/foss/x/cells.spice"]}


def wave(hops, t_src=1.5e-9, t_end=2.4e-9):
    """wrdata text: the first pin switches at `t_src` and the last at `t_end`, each in its own direction (the others follow
    the first)."""
    def level(x, t0, edge):
        r = min(1.0, max(0.0, (x - t0) / 1e-10))
        return 1.8 * (r if edge == "rise" else 1 - r)
    rows = []
    for i in range(0, 400):
        x = i * 1e-11
        vals = [level(x, t_src, h.edge) for h in hops[:-1]] + [level(x, t_end, hops[-1].edge)]
        rows.append(" ".join(f"{x:.6e} {v:.6e}" for v in vals))
    return "\n".join(rows) + "\n"


class SpiceTools:
    """Plays sh (cat of the cell files), sta and the ngspice loop."""
    def __init__(self, build, report=REPORT, wave_text=None, sta_rc=0):
        self.build, self.report, self.wave_text, self.sta_rc, self.calls = build, report, wave_text, sta_rc, []

    def run(self, argv, cwd, mounts=(), env=None, timeout=None):
        self.calls.append(list(argv))
        out = self.build / "spice"
        out.mkdir(parents=True, exist_ok=True)
        cmd = argv[-1]
        if cmd.startswith("cat "):
            (out / "cells.spice").write_text(CELLS)
        elif " sta " in " " + cmd or cmd.startswith("sta "):
            (out / "sta.log").write_text(self.report)
            n = self.report.count("ICFLOW_PATH")
            for k in range(1, n + 1):
                (out / f"p{k}.sp_1.sp").write_text(CLOCK_DECK if k == 1 else CLOCK_DECK.replace("_333_", "_311_"))
                (out / f"p{k}.sp_1.subckt").write_text(sp.sta_parseable(CELLS))
            return RunResult(self.sta_rc, "", "")
        elif "ngspice" in cmd:
            for k in range(1, self.report.count("ICFLOW_PATH") + 1):
                (out / f"p{k}.wave").write_text(self.wave_text if self.wave_text is not None else wave(sp.parse_reports(self.report)[k - 1].hops))
        return RunResult(0, "", "")


def stage(example, tools=None, name="uart_tx", **spec):
    p = example(name, optional=True)
    if spec:
        edit_yaml(p / "chip.yaml", lambda d: d["spice"].update(spec))
    run = p / "build" / "sky130A" / settings.RUNS_DIR / settings.RUN_TAG
    (run / "final" / "nl").mkdir(parents=True)
    (run / "final" / "sdc").mkdir(parents=True)
    (run / "final" / "spef" / "nom").mkdir(parents=True)
    (run / "55-openroad-stapostpnr").mkdir()
    (run / "resolved.json").write_text(json.dumps(RESOLVED))
    for f in (run / "final" / "nl" / f"{name}.nl.v", run / "final" / "sdc" / f"{name}.sdc", run / "final" / "spef" / "nom" / f"{name}.nom.spef"):
        f.write_text("x")
    ctx = StageContext(p, FakeRunner())
    check.run(ctx)
    ctx.runner = tools or SpiceTools(ctx.project.build_dir)
    return spice.run(ctx), ctx


def test_stage_reports_every_path_and_judges_nothing_without_a_limit(example):
    res, ctx = stage(example)
    assert res.status == "pass", res.messages
    m = res.metrics
    assert m["paths_simulated"] == 2 and m["paths_failed"] == 0 and m["corner"] == "nom_tt_025C_1v80"
    first = m["paths"][0]
    assert (first["kind"], first["endpoint"]) == ("setup", "busy") and first["sta_ns"] == pytest.approx(0.6716, abs=1e-4)
    assert first["spice_ns"] is not None and first["error_pct"] is not None and len(first["per_pin"]) == 6
    assert m["worst_error_pct"] == max(abs(p["error_pct"]) for p in m["paths"])
    assert m["error_spread_pct"] >= 0
    sta_cmd = next(c for c in ctx.runner.calls if "sta -no_splash" in c[-1])[-1]
    assert "/work/spice/paths.tcl" in sta_cmd
    tcl = (ctx.project.build_dir / "spice" / "paths.tcl").read_text()
    assert "read_liberty /foss/x/tt.lib.gz" in tcl and "read_spef /work/runs/icflow/final/spef/nom/uart_tx.nom.spef" in tcl
    assert (ctx.project.build_dir / "spice" / "models.sp").read_text().startswith('.lib "/foss/pdks/sky130A/')
    assert "sky130_fd_pr__nfet_01v8 d g s b" not in (ctx.project.build_dir / "spice" / "p1.real.subckt").read_text()


def test_the_limit_is_a_project_key_and_fails_the_stage(example):
    res, ctx = stage(example, max_error_pct=1.0)
    assert res.status == "fail" and res.metrics["paths_failed"] == 2
    assert "is above the limit of 1 %" in res.messages[0]
    edit_yaml(ctx.project.dir / "chip.yaml", lambda d: d["spice"].update(max_error_pct=200.0))
    ctx2 = StageContext(ctx.project.dir, ctx.runner)
    check.run(ctx2)
    ctx2.runner = ctx.runner
    assert spice.run(ctx2).status == "pass"


def test_a_path_that_does_not_switch_fails_and_is_not_given_a_delay(example):
    res, ctx = stage(example)
    flat = "\n".join(" ".join(f"{i * 1e-11:.6e} 0.0" for _ in range(6)) for i in range(400)) + "\n"
    ctx.runner = SpiceTools(ctx.project.build_dir, wave_text=flat)
    res = spice.run(ctx)
    assert res.status == "fail" and res.metrics["paths_simulated"] == 0
    assert all(p["spice_ns"] is None and "did not switch" in p["note"] for p in res.metrics["paths"])


def test_stage_errors_say_what_is_missing(example):
    res, ctx = stage(example)
    run = ctx.project.build_dir / settings.RUNS_DIR / settings.RUN_TAG
    (run / "final" / "sdc" / "uart_tx.sdc").unlink()
    res = spice.run(ctx)
    assert res.status == "error" and "sdc" in res.messages[0]
    (run / "55-openroad-stapostpnr").rmdir()
    assert "results of `sta` are missing" in spice.run(ctx).messages[0]


def test_stage_errors_on_a_corner_that_is_not_typical_and_on_an_sta_failure(example):
    res, ctx = stage(example)
    rj = ctx.project.build_dir / settings.RUNS_DIR / settings.RUN_TAG / "resolved.json"
    rj.write_text(json.dumps({**RESOLVED, "DEFAULT_CORNER": "nom_ss_100C_1v60"}))
    assert "typical" in spice.run(ctx).messages[0]
    rj.write_text(json.dumps(RESOLVED))
    ctx.runner = SpiceTools(ctx.project.build_dir, report="Error: nothing\n", sta_rc=1)
    res = spice.run(ctx)
    assert res.status == "error" and "OpenSTA could not write" in res.messages[0]


def test_spice_keys(example):
    p = example("uart_tx", optional=True)
    project, issues = check_project(p)
    assert [i for i in issues if i.severity == "error"] == []
    assert project.spice.setup_paths == 3 and project.spice.max_error_pct is None and "spice" in active_stages(project)
    for bad, where in (({"setup_paths": 0}, "spice.setup_paths"), ({"max_error_pct": -1}, "spice.max_error_pct"),
                       ({"hold_paths": 99}, "spice.hold_paths"), ({"bogus": 1}, "spice.bogus")):
        edit_yaml(p / "chip.yaml", lambda d, b=bad: d["spice"].update(b))
        _, issues = check_project(p)
        assert where in [i.where for i in issues if i.severity == "error"], bad
        edit_yaml(p / "chip.yaml", lambda d, b=bad: [d["spice"].pop(k) for k in b])


def test_a_project_without_the_key_has_no_spice_stage(example):
    project, _ = check_project(example("uart_tx"))
    assert project.spice is None and "spice" not in active_stages(project)


def test_requirement_and_limit_on_the_stage_metrics(example):
    p = example("uart_tx", optional=True)
    edit_yaml(p / "requirements.yaml", lambda d: d["requirements"].append(
        {"id": "R23", "priority": "should", "text": "SPICE agrees with STA", "acceptance": "the spice stage passes"}))
    edit_yaml(p / "chip.yaml", lambda d: d["spice"].update(verifies=["R23"], max_error_pct=50))
    project, issues = check_project(p)
    assert [i for i in issues if i.severity == "error"] == []
    row = lambda m: next(r for r in trace(project, {"spice": m})["rows"] if r["id"] == "R23")           # noqa: E731
    assert row({"paths_failed": 0, "paths_simulated": 4})["status"] == "pass"
    assert row({"paths_failed": 1, "paths_simulated": 4})["status"] == "FAIL"
    assert row({})["status"] == "UNVERIFIED"
    edit_yaml(p / "chip.yaml", lambda d: d["limits"].append({"name": "spice_spread", "metric": "spice.error_spread_pct", "max": 20}))
    assert [i for i in check_project(p)[1] if i.severity == "error"] == []
