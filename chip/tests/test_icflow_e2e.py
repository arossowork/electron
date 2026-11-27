"""End to end: the real tools in the pinned container. Slow (about a minute per build); skipped when docker or the
image is missing (`icflow doctor` says what to do)."""

import json
import shutil
from pathlib import Path

import pytest
from conftest import EXAMPLES, edit_yaml

from icflow.cli import main
from icflow.tools import doctor
from icflow.tools.runner import HostRunner

pytestmark = pytest.mark.slow

_problems = doctor.diagnose(HostRunner())
requires_tools = pytest.mark.skipif(bool(_problems), reason="tool container not available: " + " ".join(_problems))


def copy(name, dst: Path) -> Path:
    shutil.copytree(EXAMPLES / name, dst, ignore=shutil.ignore_patterns("build"))
    return dst


def status(project: Path, pdk: str) -> dict:
    return json.loads((project / "build" / pdk / "status.json").read_text())


@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
@pytest.mark.parametrize("name", ["counter8", "uart_tx"])
def test_example_builds_to_pass(name, pdk, tmp_path, capsys):
    p = copy(name, tmp_path / name)
    assert main(["build", str(p), "--pdk", pdk]) == 0
    st = status(p, pdk)
    assert st["verdict"] == {"ok": True, "reasons": []}
    assert [s["status"] for s in st["stages"]] == ["pass"] * len(st["stages"])
    assert len(st["stages"]) >= 7
    out = p / "build" / pdk / "out"
    assert (out / f"{name}.gds").stat().st_size > 0
    man = json.loads((out / "manifest.json").read_text())
    assert man["pdk"] == pdk and man["files"][f"{name}.gds"]["bytes"] > 0 and "yosys" in man["tool_versions"]
    sig = {s["stage"]: s for s in st["stages"]}["signoff"]["metrics"]
    assert sig["drc_violations"] == 0 and sig["lvs_mismatches"] == 0 and sig["tests"][f"{name}_gate"]["passed"]
    sta = {s["stage"]: s for s in st["stages"]}["sta"]["metrics"]
    assert sta["max_slew_violations"] == 0 and sta["max_cap_violations"] == 0   # in every corner, see sta["corners"]
    assert all(c["max_slew_violations"] == 0 and c["max_cap_violations"] == 0 for c in sta["corners"].values())
    if name == "uart_tx":
        assert sig["tests"]["uart_tx_sdf"]["passed"] and len(sig["tests"]["uart_tx_sdf"]["corners"]) == 2
    capsys.readouterr()
    assert main(["trace", str(p), "--pdk", pdk]) == 0
    out_text = capsys.readouterr().out
    assert "0 failing, 0 unverified" in out_text and "UNVERIFIED" not in out_text and "FAIL" not in out_text


@requires_tools
def test_die_area_follows_the_utilization_setting(tmp_path):
    areas = {}
    for util in (0.5, 0.25):
        p = copy("counter8", tmp_path / f"u{util}")
        edit_yaml(p / "chip.yaml", lambda d, u=util: d.update(die={"utilization": u}))
        main(["build", str(p), "--until", "pnr"])
        areas[util] = {s["stage"]: s for s in status(p, "sky130A")["stages"]}["pnr"]["metrics"]["die_area_um2"]
    assert areas[0.25] > 1.5 * areas[0.5]


@requires_tools
def test_broken_testbench_fails_the_build_with_the_bench_verdict(tmp_path, capsys):
    p = copy("counter8", tmp_path / "counter8")
    bench = p / "tb/tb_counter8.v"
    bench.write_text(bench.read_text().replace("if (errors == 0)", "if (errors == 0 && 1'b0)"))
    assert main(["build", str(p)]) == 1
    st = status(p, "sky130A")
    by = {s["stage"]: s for s in st["stages"]}
    assert by["sim"]["status"] == "fail" and "bench printed 'FAIL'" in by["sim"]["messages"][0]
    assert by["synth"]["status"] == "skipped" and not st["verdict"]["ok"]
    assert "sim failed" in capsys.readouterr().out


@requires_tools
def test_impossible_clock_fails_sta_for_a_real_reason(tmp_path, capsys):
    p = copy("counter8", tmp_path / "counter8")
    edit_yaml(p / "chip.yaml", lambda d: d.update(clocks=[{"port": "clk", "period_ns": 2.5}]))
    assert main(["build", str(p)]) == 1
    st = status(p, "sky130A")
    by = {s["stage"]: s for s in st["stages"]}
    assert by["sta"]["status"] == "fail" and by["sta"]["metrics"]["setup_slack_ns"] < 0
    assert "negative setup slack" in by["sta"]["messages"][0]
    assert by["signoff"]["status"] == "skipped"
    capsys.readouterr()
    main(["trace", str(p)])
    assert "R3    FAIL" in capsys.readouterr().out
