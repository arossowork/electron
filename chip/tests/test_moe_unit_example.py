"""The moe_unit example (compute unit of docs/moe-tile.md section 3) and its width sweeps moe_unit_p32 and
moe_unit_p128: the committed test tapes are what the generator makes now, the projects pass `icflow check`, the wrappers
have the ports of the unit, no port is declared `signed` (OpenSTA rejects it in the netlist), and the mutation list
applies (fast, no docker). The slow tests are what the orchestrator runs with the tool container: simulation and
synthesis (the netlist has no `signed`), and the full build."""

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
SWEEP_PROJECTS = {"moe_unit_p32": (32, 32), "moe_unit_p128": (128, 128)}      # project -> (P, VL)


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
    assert sorted(project.data_files) == sorted(f"data/tape_{n}.hex" for n in gen.ALL_TAPES)
    levels = {t.name: t.level for t in project.tests}
    starts = ("mv_b2", "mv_b4", "mv_b8_g1", "dot", "scale", "vadd", "lut")
    assert levels == {"unit_rtl": "rtl", "unit_rtl_nv8": "rtl", "unit_gate": "gate",
                      **{f"unit_rtl_p{P}_vl{VL}": "rtl" for P, VL in gen.SWEEPS},
                      **{f"unit_{lvl}_start_{n}": lvl for n in starts for lvl in ("rtl", "gate")}}
    # the start-up bench runs the same scenarios on the RTL and on the netlist (R11)
    plus = {t.name: t.plusargs for t in project.tests}
    assert all(plus[f"unit_rtl_start_{n}"] == plus[f"unit_gate_start_{n}"] for n in starts)
    sweeps = [t for t in project.tests if t.name.startswith("unit_rtl_p")]
    assert len(sweeps) == len(gen.SWEEPS) and all("R10" in t.verifies for t in sweeps)
    assert {P for P, _ in gen.SWEEPS} >= {8, 32, 128} and (32, 64) in gen.SWEEPS     # the sweep of the width item


@pytest.mark.parametrize("name", SWEEP_PROJECTS)
def test_sweep_projects_check_clean_and_use_the_unit_sources(name):
    project, issues = check_project(EXAMPLES / name)
    assert project is not None and issues == []
    assert project.sources == ("rtl/*.v", "../moe_unit/rtl/*.v")
    assert project.die.utilization == 0.5
    P, VL = SWEEP_PROJECTS[name]
    assert [t.name for t in project.tests] == ["sweep_rtl"] and project.tests[0].level == "rtl"
    assert project.tests[0].verifies and f"../moe_unit/data/tape_{gen.sweep_name(P, VL)}.hex" in project.data_files


def _ports(text):
    """Names of the ports of the first module of a Verilog text (ANSI or not), in order."""
    head = re.search(r"\bmodule\s+\w+\s*(?:#\s*\(.*?\)\s*)?\((.*?)\)\s*;", text, re.S).group(1)
    head = re.sub(r"//[^\n]*", "", head)
    return re.findall(r"(\w+)\s*(?:,|$)", re.sub(r"\[[^\]]*\]", "", re.sub(r"\b(input|output|wire|reg|signed)\b", "", head)))


@pytest.mark.parametrize("name", SWEEP_PROJECTS)
def test_sweep_wrapper_has_the_ports_of_the_unit_and_the_parameters_of_the_project(name):
    P, VL = SWEEP_PROJECTS[name]
    wrapper = (EXAMPLES / name / "rtl" / f"{name}.v").read_text()
    unit = (EX / "rtl" / "moe_unit.v").read_text()
    unit_ports = [x for x in _ports(unit)]
    assert _ports(wrapper) == unit_ports and len(unit_ports) == 24
    assert re.search(rf"moe_unit\s*#\(\s*\.P\({P}\),\s*\.VL\({VL}\)\s*\)", wrapper)
    for port in unit_ports:                                  # every port is connected by name
        assert re.search(rf"\.{port}\s*\(\s*{port}\s*\)", wrapper), port


def test_no_port_or_wire_of_the_rtl_is_declared_signed():
    """OpenSTA stops at `output signed [..]` in the Yosys netlist (syntax error): the ports are unsigned and a reader
    that wants the number uses `$signed(acc)`. Checked on the RTL here and on the netlist in the slow tests."""
    for proj in (EX, *(EXAMPLES / n for n in SWEEP_PROJECTS)):
        for f in (proj / "rtl").glob("*.v"):
            for ln in f.read_text().split("\n"):
                code = ln.split("//")[0]
                assert not re.match(r"\s*(input|output|inout)\b[^;]*\bsigned\b", code), f"{f.name}: {ln.strip()}"


def test_committed_tapes_equal_the_generated_ones():
    made = gen.generate()
    assert set(made) == {p.name for p in (EX / "data").glob("*")}, "a file in data/ that the generator does not write"
    for name, text in made.items():
        assert (EX / "data" / name).read_text() == text, f"{name} differs: run gen_vectors.py gen"


def test_tapes_are_well_formed():
    total = 0
    for name in gen.ALL_TAPES:
        lines = (EX / "data" / f"tape_{name}.hex").read_text().split("\n")
        assert lines[-1] == "" and all(re.fullmatch(r"[0-9a-f]{40}", ln) for ln in lines[:-1]), name
        kinds = [int(ln[:2], 16) for ln in lines[:-1]]
        assert kinds[-1] == gen.END and kinds.count(gen.END) == 1 and kinds.count(gen.QEND) == 1, name
        if name in gen.TAPES:                # a sweep tape ends its quick part after the MATVEC cases (a bigger share)
            assert kinds.index(gen.QEND) < len(kinds) // 2, f"the quick subset of {name} is not a first part"
        total += sum(len(ln) + 1 for ln in lines[:-1])
    assert total < 700_000                   # the vectors (default tapes about 355 KB, sweeps about 200 KB) stay small


def test_generator_is_deterministic():
    assert gen.generate() == gen.generate()


def test_every_operation_and_edge_is_in_the_tapes():
    """Cheap coverage facts about the commands: every op, every precision and shape, a keep, a reject, a reset."""
    ops, shapes, extras = set(), set(), set()
    for name in gen.TAPES:                   # the default tapes: the sweep tapes have wider fields (cmd_n, cmd_g)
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
    ids = {m["id"] for m in muts}
    assert "ws_q_not_reset" in ids                                          # wm_addr after reset is 0
    assert {"lane_sum_11_bits", "group_index_1_bit", "acc_width_24_fixed"} <= ids      # bugs that need P != 8 or VL != 16


_problems = doctor.diagnose(HostRunner())
requires_tools = pytest.mark.skipif(bool(_problems), reason="tool container not available: " + " ".join(_problems))


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_moe_unit_simulates_and_synthesizes(pdk, tmp_path):
    """Real tools, a minute: both RTL benches pass and synthesis finishes without a latch or a lint error."""
    p = tmp_path / "moe_unit"
    shutil.copytree(EX, p, ignore=shutil.ignore_patterns("build", "__pycache__"))
    assert main(["build", str(p), "--pdk", pdk, "--until", "synth"]) == 1       # until synth is never a PASS
    st = json.loads((p / "build" / pdk / "status.json").read_text())
    stages = {s["stage"]: s for s in st["stages"]}
    assert [stages[n]["status"] for n in ("check", "sim", "synth")] == ["pass"] * 3
    tests = stages["sim"]["metrics"]["tests"]
    assert tests["unit_rtl"]["passed"] and tests["unit_rtl_nv8"]["passed"]
    assert all(tests[f"unit_rtl_p{P}_vl{VL}"]["passed"] for P, VL in gen.SWEEPS)
    assert stages["synth"]["metrics"]["cell_count"] > 0
    for nl in (p / "build" / pdk / "runs").glob("*/final/nl/*.nl.v"):
        assert not re.search(r"\bsigned\b", nl.read_text()), f"{nl.name}: `signed` in the netlist (OpenSTA rejects it)"


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("name", SWEEP_PROJECTS)
def test_sweep_projects_simulate_and_synthesize(name, tmp_path):
    """The width sweeps on sky130A: the wrapper bench passes, synthesis finishes, no `signed` in the netlist."""
    for folder in ("moe_unit", name):
        shutil.copytree(EXAMPLES / folder, tmp_path / folder, ignore=shutil.ignore_patterns("build", "__pycache__"))
    p = tmp_path / name
    assert main(["build", str(p), "--until", "synth"]) == 1
    st = json.loads((p / "build" / "sky130A" / "status.json").read_text())
    stages = {s["stage"]: s for s in st["stages"]}
    assert [stages[n]["status"] for n in ("check", "sim", "synth")] == ["pass"] * 3
    assert stages["sim"]["metrics"]["tests"]["sweep_rtl"]["passed"]
    for nl in (p / "build" / "sky130A" / "runs").glob("*/final/nl/*.nl.v"):
        assert not re.search(r"\bsigned\b", nl.read_text()), f"{nl.name}: `signed` in the netlist (OpenSTA rejects it)"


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
