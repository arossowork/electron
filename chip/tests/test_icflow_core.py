"""Project model and the tool-free checks: the examples pass, every validation error fires."""

import pytest
from conftest import EXAMPLES, edit_yaml

from icflow.core.load import load_project
from icflow.core.validate import check_project


def codes(path, pdk=None, severity="error"):
    _, issues = check_project(path, pdk)
    return sorted(i.code for i in issues if i.severity == severity)


@pytest.mark.parametrize("name", ["counter8", "uart_tx"])
def test_examples_pass(name):
    project, issues = check_project(EXAMPLES / name)
    assert project is not None and issues == []
    assert project.source_files == (f"rtl/{name}.v",)
    assert project.pdk.name == "sky130A" and project.clocks[0].period_ns == 20


def test_pdk_override_drops_cell_library(example):
    p = example()
    project, _ = load_project(p, "gf180mcuD")
    assert project.pdk.name == "gf180mcuD" and project.pdk.cell_library == "gf180mcu_fd_sc_mcu7t5v0"
    assert project.build_dir == p.resolve() / "build" / "gf180mcuD"
    assert load_project(p)[0].pdk.cell_library == "sky130_fd_sc_hd"


def test_unknown_key_suggests(example):
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: d.update(clock=d.pop("clocks")))
    _, issues = check_project(p)
    msg = next(i for i in issues if i.code == "unknown-key")
    assert "did you mean 'clocks'" in msg.message and msg.where == "clock"


def test_unknown_key_in_requirement(example):
    p = example()
    edit_yaml(p / "requirements.yaml", lambda d: d["requirements"][0].update(priorty="must"))
    assert "unknown-key" in codes(p)


@pytest.mark.parametrize("mutate,code", [
    (lambda d: d.pop("top"), "missing-key"),
    (lambda d: d.update(top="nope"), "top-not-found"),
    (lambda d: d.update(sources=["rtl/none.v"]), "missing-file"),
    (lambda d: d.update(sources=["../../x.v"]), "bad-path"),
    (lambda d: d.update(sources=["/etc/hosts"]), "bad-path"),
    (lambda d: d.update(clocks=[]), "no-clock"),
    (lambda d: d.update(clocks=[{"port": "nclk", "period_ns": 20}]), "clock-port"),
    (lambda d: d.update(clocks=[{"port": "clk", "period_ns": -1}]), "bad-value"),
    (lambda d: d.update(die={"utilization": 0.5, "width_um": 10, "height_um": 10}), "conflict"),
    (lambda d: d.update(die={"width_um": 10}), "missing-key"),
    (lambda d: d.update(die={"utilization": 1.5}), "bad-value"),
    (lambda d: d.update(pnr={"antenna_repair_iterations": 2.5}), "bad-value"),
    (lambda d: d.update(pnr={"antenna_repair_iterations": 0}), "bad-value"),
    (lambda d: d.update(pnr={"antenna": 3}), "unknown-key"),
    (lambda d: d.update(pnr={"antenna_repair_margin_pct": 100}), "bad-value"),
    (lambda d: d.update(pdk={"cell_library": "x"}), "missing-key"),
    (lambda d: d.update(target={"profile": "tinytapout"}), "unknown-profile"),
    (lambda d: d["tests"][0].update(bench="tb/none.v"), "missing-file"),
    (lambda d: d["tests"][0].update(level="layout"), "bad-value"),
    (lambda d: d["tests"][0].update(verifies=["R99"]), "unknown-requirement"),
    (lambda d: d["tests"][1].update(name="counter8_rtl"), "duplicate-id"),
    (lambda d: d["limits"][0].update(metric="timing.slack"), "bad-value"),
    (lambda d: d["limits"][0].update(metric="sta"), "bad-value"),
    (lambda d: (d["limits"][0].pop("min")), "missing-key"),
    (lambda d: d["limits"][0].update(min=5, max=1), "bad-value"),
])
def test_chip_yaml_errors(example, mutate, code):
    p = example()
    edit_yaml(p / "chip.yaml", mutate)
    assert code in codes(p)


def test_test_data_files(example):
    from icflow.pipeline.status import project_hash
    p = example()
    (p / "fw").mkdir()
    (p / "fw" / "a.hex").write_text("00\n")
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update(data=["fw/*.hex"], plusargs="x=1"))
    project, issues = check_project(p)
    assert issues == [] and project.data_files == ("fw/a.hex",) and project.tests[0].plusargs == ("x=1",)
    before = project_hash(project)
    (p / "fw" / "a.hex").write_text("01\n")                    # a data file counts for the project hash
    assert project_hash(check_project(p)[0]) != before
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update(data=["fw/*.bin"]))
    assert "missing-file" in codes(p)


@pytest.mark.parametrize("field,value", [("plusargs", ["a b"]), ("plusargs", [3]), ("timeout_s", 0), ("timeout_s", "x"),
                                         ("data", [""]), ("data", ["../x"])])
def test_test_extra_fields_errors(example, field, value):
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: d["tests"][0].update({field: value}))
    assert codes(p)


def test_requirement_errors(example):
    p = example()
    edit_yaml(p / "requirements.yaml", lambda d: d["requirements"].append(dict(d["requirements"][0])))
    assert "duplicate-id" in codes(p)
    edit_yaml(p / "requirements.yaml", lambda d: d["requirements"].__setitem__(-1, {"id": "R99", "priority": "urgent"}))
    assert "bad-value" in codes(p)
    edit_yaml(p / "requirements.yaml", lambda d: d["requirements"].__setitem__(-1, {"id": "R99", "verification": "magic"}))
    assert "bad-value" in codes(p)


def test_must_without_test_or_limit_is_an_error_should_a_warning(example):
    p = example()
    def add(d):
        d["requirements"] += [{"id": "R97", "priority": "must", "text": "x"}, {"id": "R98", "priority": "should", "text": "y"}]
    edit_yaml(p / "requirements.yaml", add)
    _, issues = check_project(p)
    by = {i.where: i.severity for i in issues if i.code == "no-verification"}
    assert by == {"requirements[R97]": "error", "requirements[R98]": "warning"}


def test_manual_must_needs_evidence(example):
    p = example()
    edit_yaml(p / "requirements.yaml", lambda d: d["requirements"].append(
        {"id": "R99", "priority": "must", "verification": "inspection", "text": "x"}))
    assert "no-evidence" in codes(p)


def test_verification_without_matching_link(example):
    p = example()
    edit_yaml(p / "requirements.yaml", lambda d: d["requirements"][2].update(verification="simulation"))
    assert "no-link" in codes(p)


def test_missing_and_broken_files(tmp_path):
    assert "missing-file" in codes(tmp_path)
    (tmp_path / "chip.yaml").write_text("name: [unclosed")
    (tmp_path / "requirements.yaml").write_text("requirements: []\n")
    assert "yaml-syntax" in codes(tmp_path)
    assert load_project(tmp_path / "absent")[0] is None


def test_tinytapeout_profile_rules_are_real(example):
    """The profile is no stub any more: counter8 (no Tiny Tapeout top, no info) is refused for the profile's reasons.
    The profile's own tests are in test_icflow_tinytapeout.py."""
    p = example()
    edit_yaml(p / "chip.yaml", lambda d: (d.pop("die"), d.update(target={"profile": "tinytapeout", "tiles": "1x1"})))
    found = codes(p)
    assert "profile-not-implemented" not in found
    assert {"top-prefix", "missing-key", "empty-pinout"} <= set(found)
    edit_yaml(p / "chip.yaml", lambda d: d.update(target={"profile": "tinytapeout", "tiles": "big"}))
    assert "bad-value" in codes(p)
    edit_yaml(p / "chip.yaml", lambda d: d.update(target={"profile": "tinytapeout", "tile": "1x1"}))
    assert "unknown-key" in codes(p)


def test_comments_in_rtl_do_not_hide_a_missing_top(example):
    p = example()
    (p / "rtl" / "counter8.v").write_text("// module counter8 (input clk);\n/* module counter8 */\n")
    assert "top-not-found" in codes(p)
