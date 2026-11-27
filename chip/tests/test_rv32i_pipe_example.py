"""The rv32i_pipe example: its committed test programs match their sources (fast), and it builds to PASS on both PDKs
(slow, real tools, about 15 minutes per PDK)."""

import importlib.util
import json
import re
import shutil

import pytest
from conftest import EXAMPLES

from icflow.cli import main
from icflow.core.validate import check_project
from icflow.tools import doctor
from icflow.tools.runner import HostRunner

EX = EXAMPLES / "rv32i_pipe"
SKIP = {"fence_i", "ma_data"}          # outside the ISA of the core; build.sh and the README say why


def test_project_checks_clean():
    project, issues = check_project(EX)
    assert project is not None and issues == []
    assert project.data_files and all(f.startswith(("fw/hex/", "tb/")) for f in project.data_files)


def test_every_vendored_program_has_a_hex_file():
    sources = {p.stem for p in (EX / "fw/riscv-tests/rv32ui").glob("*.S")}
    assert len(sources) >= 40
    hexes = {p.stem for p in (EX / "fw/hex").glob("*.hex")}
    listed = (EX / "fw/hex/tests.txt").read_text().split()
    assert sorted(listed) == sorted(sources - SKIP)
    assert (sources - SKIP) <= hexes, "run chip/examples/rv32i_pipe/fw/build.sh: a .hex is missing"
    for name in listed:
        words = (EX / "fw/hex" / f"{name}.hex").read_text().split()
        assert words and all(re.fullmatch(r"[0-9a-f]{8}", w) for w in words), name


def test_build_script_skip_list_matches():
    script = (EX / "fw/build.sh").read_text()
    assert set(re.search(r'^SKIP="([^"]*)"', script, re.M).group(1).split()) == SKIP


def test_generated_programs_are_current(tmp_path):
    """The committed pipeline programs are exactly what fw/gen/gen_pipe_tests.py writes (no compiler needed)."""
    spec = importlib.util.spec_from_file_location("gen_pipe_tests", EX / "fw/gen/gen_pipe_tests.py")
    gen = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gen)
    import sys
    argv = sys.argv
    sys.argv = ["gen", str(tmp_path)]
    try:
        gen.main()
    finally:
        sys.argv = argv
    made = {p.name: p.read_bytes() for p in tmp_path.iterdir()}
    committed = {n: (EX / "fw/hex" / n).read_bytes() for n in made}
    assert made == committed, "run chip/examples/rv32i_pipe/fw/gen/gen_pipe_tests.py"
    lines = (tmp_path / "tests_pipe.txt").read_text().split("\n")[:-1]
    assert len(lines) >= 40 and all((tmp_path / f"{ln.split()[0]}.hex").is_file() for ln in lines)
    assert sum(ln.split()[1] == "rand" for ln in lines) == 12


def test_rvfi_ports_only_under_the_formal_define():
    src = (EX / "rtl/rv32i_pipe.v").read_text()
    assert src.count("`ifdef RISCV_FORMAL") == 2 and src.count("rvfi_") > 20
    outside = re.sub(r"`ifdef RISCV_FORMAL.*?`endif", "", src, flags=re.S)
    assert "rvfi_" not in outside


_problems = doctor.diagnose(HostRunner())
requires_tools = pytest.mark.skipif(bool(_problems), reason="tool container not available: " + " ".join(_problems))


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_rv32i_pipe_builds_to_pass(pdk, tmp_path, capsys):
    p = tmp_path / "rv32i_pipe"
    shutil.copytree(EX, p, ignore=shutil.ignore_patterns("build"))
    assert main(["build", str(p), "--pdk", pdk]) == 0
    st = json.loads((p / "build" / pdk / "status.json").read_text())
    assert st["verdict"] == {"ok": True, "reasons": []}
    assert [s["status"] for s in st["stages"]] == ["pass"] * 7
    sig = {s["stage"]: s for s in st["stages"]}["signoff"]["metrics"]
    assert sig["drc_violations"] == 0 and sig["lvs_mismatches"] == 0 and sig["tests"]["pipe_gate"]["passed"]
    capsys.readouterr()
    assert main(["trace", str(p), "--pdk", pdk]) == 0
    assert "0 failing, 0 unverified" in capsys.readouterr().out
