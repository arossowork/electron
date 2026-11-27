"""The rv32i_core example: its committed test programs match the vendored sources (fast), and it builds to PASS on both
PDKs (slow, real tools, about 10 minutes per PDK)."""

import json
import re
import shutil

import pytest
from conftest import EXAMPLES

from icflow.cli import main
from icflow.core.validate import check_project
from icflow.tools import doctor
from icflow.tools.runner import HostRunner

EX = EXAMPLES / "rv32i_core"
SKIP = {"fence_i", "ma_data"}          # outside the ISA of the core; build.sh and the README say why


def test_project_checks_clean():
    project, issues = check_project(EX)
    # the bench has `=== 1'bx` checks: the check says plainly that Verilator cannot see them
    assert project is not None and [i for i in issues if i.code != "two-state"] == []
    assert project.data_files and all(f.startswith(("fw/hex/", "fw/long/hex/")) for f in project.data_files)


def test_every_vendored_program_has_a_hex_file():
    sources = {p.stem for p in (EX / "fw/riscv-tests/rv32ui").glob("*.S")}
    assert len(sources) >= 40
    hexes = {p.stem for p in (EX / "fw/hex").glob("*.hex")}
    assert sources - SKIP - hexes == set(), "run chip/examples/rv32i_core/fw/build.sh: a .hex is missing"
    assert hexes - (sources - SKIP) == set(), "a .hex has no vendored source"
    listed = (EX / "fw/hex/tests.txt").read_text().split()
    assert sorted(listed) == sorted(hexes)
    for name in hexes:
        words = (EX / "fw/hex" / f"{name}.hex").read_text().split()
        assert words and all(re.fullmatch(r"[0-9a-f]{8}", w) for w in words), name


def test_build_script_skip_list_matches():
    script = (EX / "fw/build.sh").read_text()
    assert set(re.search(r'^SKIP="([^"]*)"', script, re.M).group(1).split()) == SKIP


def test_every_rv64ui_include_is_vendored():
    for wrapper in (EX / "fw/riscv-tests/rv32ui").glob("*.S"):
        for inc in re.findall(r'#include "(\.\./rv64ui/[^"]+)"', wrapper.read_text()):
            assert (wrapper.parent / inc).is_file(), inc


_problems = doctor.diagnose(HostRunner())
requires_tools = pytest.mark.skipif(bool(_problems), reason="tool container not available: " + " ".join(_problems))


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_rv32i_core_builds_to_pass(pdk, tmp_path, capsys):
    p = tmp_path / "rv32i_core"
    shutil.copytree(EX, p, ignore=shutil.ignore_patterns("build"))
    assert main(["build", str(p), "--pdk", pdk]) == 0
    st = json.loads((p / "build" / pdk / "status.json").read_text())
    assert st["verdict"] == {"ok": True, "reasons": []}
    assert [s["status"] for s in st["stages"]] == ["pass"] * 7
    sig = {s["stage"]: s for s in st["stages"]}["signoff"]["metrics"]
    assert sig["drc_violations"] == 0 and sig["lvs_mismatches"] == 0 and sig["tests"]["rv32i_gate"]["passed"]
    sta = {s["stage"]: s for s in st["stages"]}["sta"]["metrics"]
    assert sta["max_slew_violations"] == 0 and sta["max_cap_violations"] == 0
    assert all(c["max_slew_violations"] == 0 and c["max_cap_violations"] == 0 for c in sta["corners"].values())
    assert sig["tests"]["rv32i_sdf"]["passed"] and len(sig["tests"]["rv32i_sdf"]["corners"]) == 2
    capsys.readouterr()
    assert main(["trace", str(p), "--pdk", pdk]) == 0
    assert "0 failing, 0 unverified" in capsys.readouterr().out
