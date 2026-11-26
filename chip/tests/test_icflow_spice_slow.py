"""The spice stage with the real tools (OpenSTA `write_path_spice` and ngspice) on a routed example. Slow."""

import pytest
from test_icflow_e2e import copy, requires_tools, status

from icflow.cli import main

pytestmark = pytest.mark.slow


@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_paths_are_simulated_and_compared(pdk, tmp_path):
    p = copy("counter8", tmp_path / "counter8")
    main(["build", str(p), "--pdk", pdk, "--until", "spice"])          # exit 1: the stages after spice did not run
    st = {s["stage"]: s for s in status(p, pdk)["stages"]}
    assert st["sta"]["status"] == "pass" and st["spice"]["status"] == "pass", st["spice"]["messages"]
    m = st["spice"]["metrics"]
    assert m["paths_simulated"] == 4 and m["paths_failed"] == 0
    assert [r["kind"] for r in m["paths"]] == ["setup", "setup", "setup", "hold"]
    for r in m["paths"]:
        assert r["spice_ns"] > 0 and r["sta_ns"] > 0 and r["per_pin"][0][2] == 0.0
        # the cell netlists of the PDKs have no internal parasitics, so SPICE is faster than the liberty-based STA
        assert -90 < r["error_pct"] < 0, r
    assert (p / "build" / pdk / "spice" / "p1.run.sp").is_file()
