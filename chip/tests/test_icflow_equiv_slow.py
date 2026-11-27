"""The equivalence check with the real tools: the true netlists are proved and every mutant is not. Slow."""

import json

import pytest
from test_icflow_e2e import copy, requires_tools

from icflow.cli import main

pytestmark = pytest.mark.slow


@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_equiv_proves_the_true_netlists_and_fails_every_mutant(pdk, tmp_path):
    p = copy("counter8", tmp_path / "counter8")
    main(["build", str(p), "--pdk", pdk, "--until", "pnr"])         # exit 1: the stages after pnr did not run
    assert (p / "build" / pdk / "runs" / "icflow" / "final" / "nl" / "counter8.nl.v").is_file()
    assert main(["equiv-selftest", str(p), "--pdk", pdk, "--per-kind", "2"]) == 0
    rep = json.loads((p / "build" / pdk / "equiv" / "selftest.json").read_text())
    assert rep["accepted"]
    for label, entry in rep["netlists"].items():
        assert entry["true"]["status"] == "proved", label
        assert len(entry["mutants"]) >= 6 and {m["kind"] for m in entry["mutants"].values()} == {"inverted", "stuck", "swapped"}
        assert all(m["status"] != "proved" for m in entry["mutants"].values()), label
