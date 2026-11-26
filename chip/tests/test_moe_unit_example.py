"""The moe_unit example (compute unit of docs/moe-tile.md section 3): the committed test tapes are what the generator
makes now, the project passes `icflow check`, and the mutation list applies (fast, no docker). The slow tests are what
the orchestrator runs with the tool container: simulation and synthesis, and the full build."""

import importlib.util
import json
import re
import shutil
import sys

import pytest
from conftest import EXAMPLES

from icflow.cli import main
from icflow.core.validate import check_project
from icflow.tools import doctor
from icflow.tools.runner import HostRunner

EX = EXAMPLES / "moe_unit"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


gen = _load("moe_unit_gen_vectors", EX / "model" / "gen_vectors.py")
mutate = _load("moe_mutate", EXAMPLES / "moe_tile" / "mutate.py")


def test_project_checks_clean():
    project, issues = check_project(EX)
    assert project is not None and issues == []
    assert sorted(project.data_files) == sorted(f"data/tape_{n}.hex" for n in gen.TAPES)
    assert {t.name: t.level for t in project.tests} == {"unit_rtl": "rtl", "unit_rtl_nv8": "rtl", "unit_gate": "gate"}


def test_committed_tapes_equal_the_generated_ones():
    made = gen.generate()
    assert set(made) == {p.name for p in (EX / "data").glob("*")}, "a file in data/ that the generator does not write"
    for name, text in made.items():
        assert (EX / "data" / name).read_text() == text, f"{name} differs: run gen_vectors.py gen"


def test_tapes_are_well_formed():
    total = 0
    for name in gen.TAPES:
        lines = (EX / "data" / f"tape_{name}.hex").read_text().split("\n")
        assert lines[-1] == "" and all(re.fullmatch(r"[0-9a-f]{40}", ln) for ln in lines[:-1]), name
        kinds = [int(ln[:2], 16) for ln in lines[:-1]]
        assert kinds[-1] == gen.END and kinds.count(gen.END) == 1 and kinds.count(gen.QEND) == 1, name
        assert kinds.index(gen.QEND) < len(kinds) // 2, f"the quick subset of {name} is not a first part"
        total += sum(len(ln) + 1 for ln in lines[:-1])
    assert total < 400_000                   # the vectors stay small enough to commit


def test_generator_is_deterministic():
    assert gen.generate() == gen.generate()


def test_every_operation_and_edge_is_in_the_tapes():
    """Cheap coverage facts about the commands: every op, every precision and shape, a keep, a reject, a reset."""
    ops, shapes, extras = set(), set(), set()
    for name in gen.TAPES:
        for ln in (EX / "data" / f"tape_{name}.hex").read_text().split():
            v = int(ln, 16)
            if v >> 152 != gen.CMD:
                continue
            d = v & ((1 << 128) - 1)
            ops.add(d & 7)
            if d & 7 == gen.OP_MATVEC:
                shapes.add((((d >> 12) & 15) + 1, ((d >> 33) & 1) + 1, 2 << ((d >> 31) & 3)))
            extras |= {k for k, bit in (("keep", 34), ("hostile", 44), ("reject", 45), ("wr_same", 46)) if d >> bit & 1}
            if d >> 62 & 0x1FF:
                extras.add("reset")
    assert ops == {0, 1, 2, 3, 4, 5, 6, 7}
    assert {(8, 2, 2), (8, 2, 4), (8, 2, 8), (16, 1, 2), (16, 1, 4), (16, 1, 8), (16, 2, 8), (1, 1, 2)} <= shapes
    assert extras == {"keep", "hostile", "reject", "wr_same", "reset"}


def test_mutation_list_applies_to_the_rtl():
    muts = mutate.load_mutations(EX / "mutations.json")
    assert len(muts) >= 8
    for m in muts:
        text = (EX / m["file"]).read_text()
        assert text.count(m["find"]) == m.get("count", 1), m["id"]
        assert m["find"] != m["replace"], m["id"]


_problems = doctor.diagnose(HostRunner())
requires_tools = pytest.mark.skipif(bool(_problems), reason="tool container not available: " + " ".join(_problems))


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_moe_unit_simulates_and_synthesizes(pdk, tmp_path):
    """Real tools, a minute: both RTL benches pass and synthesis finishes without a latch or a lint error."""
    p = tmp_path / "moe_unit"
    shutil.copytree(EX, p, ignore=shutil.ignore_patterns("build"))
    assert main(["build", str(p), "--pdk", pdk, "--until", "synth"]) == 1       # until synth is never a PASS
    st = json.loads((p / "build" / pdk / "status.json").read_text())
    stages = {s["stage"]: s for s in st["stages"]}
    assert [stages[n]["status"] for n in ("check", "sim", "synth")] == ["pass"] * 3
    tests = stages["sim"]["metrics"]["tests"]
    assert tests["unit_rtl"]["passed"] and tests["unit_rtl_nv8"]["passed"]
    assert stages["synth"]["metrics"]["cell_count"] > 0


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_moe_unit_builds_to_pass(pdk, tmp_path, capsys):
    """The full build, as the orchestrator runs it (placement, routing, signoff and the gate-level run)."""
    p = tmp_path / "moe_unit"
    shutil.copytree(EX, p, ignore=shutil.ignore_patterns("build"))
    assert main(["build", str(p), "--pdk", pdk]) == 0
    st = json.loads((p / "build" / pdk / "status.json").read_text())
    assert st["verdict"] == {"ok": True, "reasons": []}
    assert [s["status"] for s in st["stages"]] == ["pass"] * 7
    sig = {s["stage"]: s for s in st["stages"]}["signoff"]["metrics"]
    assert sig["drc_violations"] == 0 and sig["lvs_mismatches"] == 0 and sig["tests"]["unit_gate"]["passed"]
    capsys.readouterr()
    assert main(["trace", str(p), "--pdk", pdk]) == 0
    assert "0 failing, 0 unverified" in capsys.readouterr().out
