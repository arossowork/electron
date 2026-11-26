"""End to end, Tiny Tapeout profile: the real tools in the pinned container. Slow (about a minute and a half per build);
skipped when docker or the image is missing (`icflow doctor` says what to do)."""

import json
import shutil
from pathlib import Path

import pytest
import yaml
from conftest import EXAMPLES

from icflow.cli import main
from icflow.profiles.tinytapeout import outputs as tt_outputs
from icflow.profiles.tinytapeout import tech as tt
from icflow.tools import doctor
from icflow.tools.runner import HostRunner

pytestmark = pytest.mark.slow

_problems = doctor.diagnose(HostRunner())
requires_tools = pytest.mark.skipif(bool(_problems), reason="tool container not available: " + " ".join(_problems))

TOPS = {"tt_counter": "tt_um_icflow_counter", "tt_uart": "tt_um_icflow_uart"}


def copy(name, dst: Path) -> Path:
    shutil.copytree(EXAMPLES / name, dst, ignore=shutil.ignore_patterns("build"))
    return dst


def status(project: Path, pdk: str) -> dict:
    return json.loads((project / "build" / pdk / "status.json").read_text())


@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
@pytest.mark.parametrize("name", ["tt_counter", "tt_uart"])
def test_tiny_tapeout_example_builds_to_pass(name, pdk, tmp_path, capsys):
    p = copy(name, tmp_path / name)
    top = TOPS[name]
    assert main(["build", str(p), "--pdk", pdk]) == 0
    st = status(p, pdk)
    assert st["verdict"] == {"ok": True, "reasons": []}
    by = {s["stage"]: s for s in st["stages"]}
    assert [s["status"] for s in st["stages"]] == ["pass"] * 7
    # the die is the tile
    w, h = tt.tile_sizes(pdk)["1x1"]
    assert by["pnr"]["metrics"]["die_area_um2"] == pytest.approx(float(w * h), rel=1e-3)
    # the profile checks ran and passed (the pins sit at the template positions: that is the pin check)
    assert by["synth"]["metrics"]["profile_checks"]["top-ports"]["passed"]
    sig = by["signoff"]["metrics"]
    assert set(sig["profile_checks"]) == {"pin-check", "power-pin-check", "forbidden-layers", "top-cell-name", "cell-name-chars"}
    assert sig["profile_violations"] == 0 and by["synth"]["metrics"]["profile_violations"] == 0
    assert sig["drc_violations"] == 0 and sig["lvs_mismatches"] == 0 and sig["antenna_violations"] == 0 and sig["xor_differences"] == 0
    sta = by["sta"]["metrics"]
    assert sta["max_slew_violations"] == 0 and sta["max_cap_violations"] == 0
    assert all(c["max_slew_violations"] == 0 and c["max_cap_violations"] == 0 for c in sta["corners"].values())
    # the submission-shaped folder
    out = p / "build" / pdk / "out" / "tinytapeout"
    for f in (f"{top}.gds", f"{top}.lef", f"{top}.v", f"{top}.nom.spef", "info.yaml", "stats/metrics.csv", f"src/{top}.v"):
        assert (out / f).stat().st_size > 0, f
    info = yaml.safe_load((out / "info.yaml").read_text())
    assert tt_outputs.info_problems(info, tt.tile_keys(pdk)) == [] and info["project"]["top_module"] == top
    man = json.loads((p / "build" / pdk / "out" / "manifest.json").read_text())
    assert man["profile"]["name"] == "tinytapeout" and f"{top}.gds" in man["profile"]["files"]
    capsys.readouterr()
    assert main(["trace", str(p), "--pdk", pdk]) == 0
    assert "0 failing, 0 unverified" in capsys.readouterr().out


@requires_tools
def test_extra_port_fails_the_synth_stage_with_a_precise_message(tmp_path, capsys):
    p = copy("tt_counter", tmp_path / "tt_counter")
    rtl = p / "rtl" / "tt_um_icflow_counter.v"
    rtl.write_text(rtl.read_text().replace("    input  wire       rst_n     // reset, active low\n",
                                           "    input  wire       rst_n,    // reset, active low\n    output wire       debug\n")
                   .replace("    assign uio_oe  = 8'd0;", "    assign uio_oe  = 8'd0;\n    assign debug   = count[0];"))
    assert main(["build", str(p)]) == 1
    st = status(p, "sky130A")
    by = {s["stage"]: s for s in st["stages"]}
    assert by["sim"]["status"] == "pass" and by["synth"]["status"] == "fail"
    assert by["synth"]["metrics"]["profile_violations"] == 1
    assert "extra port 'debug'" in by["synth"]["messages"][0] and by["pnr"]["status"] == "skipped"
    assert not st["verdict"]["ok"]
    assert "synth failed" in capsys.readouterr().out
