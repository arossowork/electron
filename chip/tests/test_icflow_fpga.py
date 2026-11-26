"""The optional fpga stage: keys, LPF file, parsers, and the stage with a scripted tool container."""

import json

import pytest
import yaml
from conftest import edit_yaml

from icflow.core.model import active_stages
from icflow.core.specs import FpgaPin
from icflow.core.validate import check_project
from icflow.pipeline import engine
from icflow.pipeline.stages import StageContext, check, fpga
from icflow.tools import fpga as tf
from icflow.tools.runner import FakeRunner, RunResult

YOSYS_LOG = """
=== counter8 ===
       13 submodules
        4   CCU2C
        1   LUT4
        8   TRELLIS_FF
"""
DESIGN = {"modules": {"counter8": {"ports": {
    "clk": {"direction": "input", "bits": [2]}, "rst": {"direction": "input", "bits": [3]},
    "en": {"direction": "input", "bits": [4]}, "count": {"direction": "output", "bits": list(range(8))}}}}}
REPORT = {"utilization": {"TRELLIS_COMB": {"available": 24288, "used": 13}, "TRELLIS_FF": {"available": 24288, "used": 8},
                          "DP16KD": {"available": 56, "used": 0}, "TRELLIS_IO": {"available": 197, "used": 11}},
          "fmax": {"$glbnet$clk": {"achieved": 384.76, "constraint": 50}}}
PINS = {"clk": "P6", "rst": "R5", "en": "R6", **{f"count[{i}]": f"A{i + 2}" for i in range(8)}}


class FpgaTools:
    """Plays yosys, nextpnr-ecp5 and ecppack: writes the files the stage reads."""
    def __init__(self, build, report=REPORT, pnr_rc=0, pnr_log=""):
        self.build, self.report, self.pnr_rc, self.pnr_log, self.calls = build, report, pnr_rc, pnr_log, []

    def run(self, argv, cwd, mounts=(), env=None, timeout=None):
        self.calls.append(list(argv))
        out = self.build / "fpga"
        out.mkdir(parents=True, exist_ok=True)
        if argv[0] == "yosys":
            (out / "synth.log").write_text(YOSYS_LOG)
            (out / "design.json").write_text(json.dumps(DESIGN))
        elif argv[0] == "nextpnr-ecp5":
            (out / "nextpnr.log").write_text(self.pnr_log)
            if self.pnr_rc == 0:
                (out / "report.json").write_text(json.dumps(self.report))
            return RunResult(self.pnr_rc, "", "")
        elif argv[0] == "ecppack":
            (out / "design.bit").write_bytes(b"\xff" * 64)
        return RunResult(0, "", "")


def project_with_fpga(example, **fpga_over):
    p = example(optional=True)
    edit_yaml(p / "chip.yaml", lambda d: d["fpga"].update(fpga_over))
    return p


def run_stage(p, tools=None):
    ctx = StageContext(p, FakeRunner())
    check.run(ctx)
    ctx.runner = tools or FpgaTools(ctx.project.build_dir)
    return fpga.run(ctx), ctx


def test_example_asks_for_the_stage_and_a_plain_project_does_not(example):
    plain, _ = check_project(example("uart_tx"))
    assert plain.fpga is None and plain.formal is None and "fpga" not in active_stages(plain)
    asked, issues = check_project(example(optional=True))
    assert [i for i in issues if i.severity == "error"] == []
    assert asked.fpga.device == "25k" and asked.fpga.pins["count[3]"] == FpgaPin("A8", "LVCMOS33")
    assert active_stages(asked).index("sim") < active_stages(asked).index("fpga") < active_stages(asked).index("synth")


@pytest.mark.parametrize("edit,where", [
    (lambda f: f.update(device="9k"), "fpga.device"),
    (lambda f: f.update(family="ice40"), "fpga.family"),
    (lambda f: f.update(speed=5), "fpga.speed"),
    (lambda f: f.update(constraints="x.lpf"), "fpga"),                       # pins and constraints together
    (lambda f: (f.pop("pins"), f.pop("constraints", None)), "fpga"),           # no pins at all: never guessed
    (lambda f: f.pop("io_type"), "fpga.pins.clk.io_type"),                    # nor the IO standard
    (lambda f: f["pins"].update({"count[x]": "A1"}), "fpga.pins.count[x]"),
    (lambda f: f.update(freq_mhz=-1), "fpga.freq_mhz"),
    (lambda f: f.update(bogus=1), "fpga.bogus"),
])
def test_fpga_key_errors(example, edit, where):
    p = example(optional=True)
    edit_yaml(p / "chip.yaml", lambda d: edit(d["fpga"]))
    _, issues = check_project(p)
    assert where in [i.where for i in issues if i.severity == "error"], [str(i) for i in issues]


def test_constraint_file_must_exist_and_counts_for_the_hash(example):
    from icflow.pipeline.status import project_hash
    p = example(optional=True)
    edit_yaml(p / "chip.yaml", lambda d: (d["fpga"].pop("pins"), d["fpga"].update(constraints="fpga/pins.lpf")))
    _, issues = check_project(p)
    assert any(i.code == "missing-file" and i.where == "fpga.constraints" for i in issues)
    (p / "fpga").mkdir()
    (p / "fpga/pins.lpf").write_text("LOCATE COMP \"clk\" SITE \"P6\";\n")
    project, issues = check_project(p)
    assert [i for i in issues if i.severity == "error"] == [] and "fpga/pins.lpf" in project.extra_files
    before = project_hash(project)
    (p / "fpga/pins.lpf").write_text("LOCATE COMP \"clk\" SITE \"P7\";\n")
    assert project_hash(check_project(p)[0]) != before


def test_limit_on_a_stage_the_project_did_not_ask_for_is_an_error(example):
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: d["limits"].append({"name": "f", "metric": "fpga.fmax_mhz", "min": 50}))
    _, issues = check_project(p)
    assert any(i.code == "stage-not-enabled" for i in issues)


def test_lpf_and_parsers():
    text = tf.lpf_text({"b[1]": FpgaPin("A2", "LVCMOS33", 8, "UP"), "a": FpgaPin("P6", "LVCMOS25")})
    assert text.splitlines() == ['LOCATE COMP "a" SITE "P6";', 'IOBUF PORT "a" IO_TYPE=LVCMOS25;',
                                 'LOCATE COMP "b[1]" SITE "A2";', 'IOBUF PORT "b[1]" IO_TYPE=LVCMOS33 DRIVE=8 PULLMODE=UP;']
    assert tf.top_port_bits(json.dumps(DESIGN), "counter8")["count[7]"] == "output"
    assert tf.top_port_bits(json.dumps(DESIGN), "counter8")["clk"] == "input"
    assert tf.yosys_cells(YOSYS_LOG) == {"CCU2C": 4, "LUT4": 1, "TRELLIS_FF": 8}
    assert tf.synth_luts({"CCU2C": 4, "LUT4": 1}) == 9
    m = tf.report_metrics(REPORT)
    assert (m["luts"], m["ffs"], m["bram"], m["io"], m["fits"], m["fmax_mhz"], m["timing_met"]) == (13, 8, 0, 11, 1, 384.76, 1)
    over = {"utilization": {"TRELLIS_FF": {"available": 4, "used": 8}}}
    assert tf.report_metrics(over)["fits"] == 0 and tf.report_metrics(over)["timing_met"] == 1


def test_stage_passes_and_runs_the_three_tools_with_the_documented_flags(example):
    p = example(optional=True)
    res, ctx = run_stage(p)
    assert res.status == "pass" and res.messages == []
    assert res.metrics["luts"] == 13 and res.metrics["bitstream_bytes"] == 64 and res.metrics["target_mhz"] == 50
    yosys, pnr, pack = ctx.runner.calls
    assert yosys[:2] == ["yosys", "-q"] and "synth_ecp5 -top counter8" in yosys[-1]
    assert pnr[0] == "nextpnr-ecp5" and "--25k" in pnr and pnr[pnr.index("--package") + 1] == "CABGA256"
    assert pnr[pnr.index("--freq") + 1] == "50" and "--timing-allow-fail" in pnr and pnr[pnr.index("--seed") + 1] == "1"
    assert pack[0] == "ecppack"
    lpf = (ctx.project.build_dir / "fpga/pins.lpf").read_text()
    assert 'LOCATE COMP "count[0]" SITE "A5";' in lpf


def test_frequency_target_defaults_to_the_asic_clock_and_can_be_set(example):
    res, ctx = run_stage(project_with_fpga(example, freq_mhz=25))
    assert [c for c in ctx.runner.calls if c[0] == "nextpnr-ecp5"][0][ -1 - 0:] and res.status == "pass"
    pnr = [c for c in ctx.runner.calls if c[0] == "nextpnr-ecp5"][0]
    assert pnr[pnr.index("--freq") + 1] == "25"


def test_missing_and_extra_pins_fail_before_nextpnr_runs(example):
    p = example(optional=True)
    edit_yaml(p / "chip.yaml", lambda d: (d["fpga"]["pins"].pop("en"), d["fpga"]["pins"].update({"spare": "T1"})))
    res, ctx = run_stage(p)
    assert res.status == "fail" and "ports without a pin in fpga.pins: en" in res.messages[0]
    assert "pins of no port of 'counter8': spare" in res.messages[1]
    assert all(c[0] != "nextpnr-ecp5" for c in ctx.runner.calls)


def test_timing_miss_does_not_fit_and_tool_refusal_are_fails_with_the_reason(example):
    slow = {**REPORT, "fmax": {"c": {"achieved": 40.0, "constraint": 50}}}
    p = example(optional=True)
    res, _ = run_stage(p, FpgaTools(check_project(p)[0].build_dir, report=slow))
    assert res.status == "fail" and "timing not met: 40 MHz reached, 50 MHz needed" in res.messages[0]
    big = {"utilization": {"TRELLIS_FF": {"available": 4, "used": 8}}, "fmax": {}}
    res, _ = run_stage(p, FpgaTools(check_project(p)[0].build_dir, report=big))
    assert res.status == "fail" and res.metrics["fits"] == 0 and "more of a resource" in res.messages[0]
    res, _ = run_stage(p, FpgaTools(check_project(p)[0].build_dir, pnr_rc=125,
                                    pnr_log="ERROR: Unable to place cell 'x', no BELs remaining\n"))
    assert res.status == "fail" and any("Unable to place" in m for m in res.messages)
    assert "fpga: synthesis needs about 9 LUT4, 8 flip-flops" in res.messages[1]
    res, _ = run_stage(p, FpgaTools(check_project(p)[0].build_dir, pnr_rc=139, pnr_log="Segmentation fault\n"))
    assert res.status == "error"                      # no ERROR line: the tool crashed


def test_a_project_without_the_key_has_the_same_stages_and_verdict(example):
    st = engine.run_pipeline(example(), FakeRunner(), "sim", write=False)
    assert [s["stage"] for s in st["stages"]] == ["check", "sim", "synth", "pnr", "sta", "signoff", "gds"]


def test_until_an_optional_stage_the_project_did_not_ask_for_is_refused(example):
    with pytest.raises(ValueError, match="not enabled"):
        engine.run_pipeline(example(), FakeRunner(), "fpga", write=False)


def test_requirement_is_verified_by_the_fpga_stage(example):
    p = example(optional=True)
    edit_yaml(p / "chip.yaml", lambda d: d["fpga"].update(verifies=["R20"]))
    res, ctx = run_stage(p)
    from icflow.pipeline.trace import trace
    t = trace(ctx.project, {"fpga": res.metrics})
    row = [r for r in t["rows"] if r["id"] == "R20"][0]
    assert row["status"] == "formal" or row["status"] == "pass"
    assert trace(ctx.project, {})["rows"][-1]["status"] == "UNVERIFIED"
