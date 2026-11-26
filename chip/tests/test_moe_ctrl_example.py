"""The moe_ctrl example (control die of docs/moe-tile.md section 4): the committed tapes are what the generator makes now
and agree with the committed golden data of chip/examples/moe_tile/data, the project passes `icflow check`, the
mutation list applies, the port list of the RTL is the one of the note (fast, no docker). The slow tests are what the
orchestrator runs with the tool container: simulation and synthesis, and the full build."""

import importlib.util
import json
import re
import shutil
import sys

import pytest
import yaml
from conftest import EXAMPLES

from icflow.cli import main
from icflow.core.validate import check_project
from icflow.tools import doctor
from icflow.tools.runner import HostRunner

EX = EXAMPLES / "moe_ctrl"
GOLDEN = EXAMPLES / "moe_tile" / "data"
ALLOCS = ("b2", "b4", "b8", "mixed")
NOTE = EXAMPLES.parents[1] / "docs" / "moe-tile.md"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


gen = _load("moe_ctrl_gen_vectors", EX / "gen_ctrl_vectors.py")
mutate = _load("moe_mutate", EXAMPLES / "moe_tile" / "mutate.py")


def parse_tape(name):
    """(kind, byte) lines of a tape file."""
    lines = (EX / "data" / name).read_text().split("\n")
    assert lines[-1] == "" and all(re.fullmatch(r"[0-9a-f]{4}", ln) for ln in lines[:-1]), name
    return [(int(ln[:2], 16), int(ln[2:], 16)) for ln in lines[:-1]]


def tile_messages(words, base, t, pf):
    """Packets (header byte, payload) of the stream of kind `base` (EXP) and `gen.EXP_PF` of tile t, in order."""
    lengths = {1: 19, 2: 3, 3: 2, 5: 2, 4: 19, 6: 18, 7: 1}
    stream = [v for k, v in words if k == base + t or (pf and base == gen.EXP and k == gen.EXP_PF + t)]
    out, i = [], 0
    while i < len(stream):
        n = lengths[stream[i] >> 4]
        out.append(stream[i:i + n])
        i += n
    assert i == len(stream)
    return out


def test_project_checks_clean():
    project, issues = check_project(EX)
    assert project is not None and issues == []
    names = {t.name: t.level for t in project.tests}
    # every allocation x uniform and skewed x pf 0 and 1 are all there, at RTL and at gate level
    for alloc in ALLOCS:
        for pattern in ("uniform", "skewed"):
            for pf in (0, 1):
                assert f"{alloc}_{pattern}_pf{pf}" in names and f"gate_{alloc}_{pattern}_pf{pf}" in names
    assert {"cycles_b8_uniform", "b8_uniform_badtag"} <= set(names)
    assert sorted(project.data_files) == sorted(f"data/{p.name}" for p in (EX / "data").glob("*.hex"))


def test_every_test_names_an_existing_tape_and_router():
    cfg = yaml.safe_load((EX / "chip.yaml").read_text())
    for t in cfg["tests"]:
        args = dict(a.split("=", 1) for a in t.get("plusargs", []))
        assert (EX / "data" / f"tape_{args['tape']}.hex").is_file(), t["name"]
        assert (EX / "data" / f"router_{args['router']}.hex").is_file(), t["name"]
        assert args["tape"].split("_")[0] in ALLOCS and "bits" not in args, t["name"]     # the die knows no precision
        assert "pf" not in args or args["pf"] in ("0", "1")


def test_committed_tapes_equal_the_generated_ones():
    made = gen.generate()
    assert set(made) == {p.name for p in (EX / "data").glob("*")}, "a file in data/ that the generator does not write"
    for name, text in made.items():
        assert (EX / "data" / name).read_text() == text, f"{name} differs: run gen_ctrl_vectors.py gen"
    assert gen.generate() == made


def test_tapes_are_small_and_well_formed():
    total = 0
    for p in (EX / "data").glob("tape_*.hex"):
        words = parse_tape(p.name)
        assert words[-1] == (gen.END, 0) and [k for k, _ in words].count(gen.END) == 1
        total += p.stat().st_size
        ntok = sum(1 for k, _ in words if k == gen.TOK)
        assert sum(1 for k, _ in words if k == gen.XOUT) == 16 * ntok
        # every tile stream is a sequence of whole packets; every message with an answer has one in the REP stream
        for t in range(4):
            sent = tile_messages(words, gen.EXP, t, pf=True)
            answers = tile_messages(words, gen.REP, t, pf=True)
            want = [{1: 4, 3: 7, 5: 6}[m[0] >> 4] for m in sent if m[0] >> 4 != 2]
            assert [a[0] >> 4 for a in answers] == want, (p.name, t)
    assert total + sum(q.stat().st_size for q in (EX / "data").glob("router_*.hex")) < 120_000


@pytest.mark.parametrize("alloc", ALLOCS)
@pytest.mark.parametrize("pattern", ["uniform", "skewed"])
@pytest.mark.parametrize("pf", [0, 1])
def test_tape_agrees_with_the_golden_trace_data(alloc, pattern, pf):
    """The messages of the tape are the committed golden trace (moe_tile/data/trace_*.json) and the expected output
    is the committed golden `expect_*.hex`: an independent check of the generator."""
    trace = json.loads((GOLDEN / f"trace_{alloc}_{pattern}_pf{pf}.json").read_text())
    words = parse_tape(f"tape_{alloc}_{pattern}.hex")
    for t in range(4):
        got = tile_messages(words, gen.EXP, t, pf=bool(pf))
        want = [m for m in trace["messages"] if m["tile"] == t]
        assert len(got) == len(want)
        for g, w in zip(got, want):
            assert g[0] >> 4 == w["type"] and len(g) == w["bytes"]
            if w["kind"] in ("ACT", "PREFETCH"):
                assert g[1:3] == [w["layer"], w["expert"]]
            elif w["kind"] in ("CONFIG", "EMBED"):
                assert g[1] == w["arg"]
                assert w["kind"] != "CONFIG" or g[1] == 0                  # CONFIG(0): one reserved byte
    xs = [v for k, v in words if k == gen.XOUT]
    assert xs == [int(line, 16) for line in (GOLDEN / f"expect_{alloc}_{pattern}.hex").read_text().split()]
    assert [v for k, v in words if k == gen.TOK] == [int(x, 16) for x in (GOLDEN / "tokens.hex").read_text().split()]


@pytest.mark.parametrize("pattern", ["uniform", "skewed"])
def test_router_images_are_the_golden_ones(pattern):
    assert (EX / "data" / f"router_{pattern}.hex").read_text() == (GOLDEN / f"router_{pattern}.hex").read_text()


def test_edge_pattern_covers_what_it_is_for():
    c = gen.coverage("mixed", "edge")
    assert c["tie_a_bb"] > 0 and c["tie_lower"] > 0 and c["dlt_ge31"] > 0 and c["dlt_0"] > 0 and c["ms_clamp"] > 0
    assert c["q"] == {0, 1, 2, 3, 4, 5} and {1, 7, 8, 14, 15} <= c["n"]
    for alloc in ALLOCS:
        c = gen.coverage(alloc, "uniform")
        assert c["same_tile"] > 0 and c["a_gt_bb"] > 0 and c["tie_a_bb"] > 0


def test_mutation_list_applies_to_the_rtl():
    muts = mutate.load_mutations(EX / "mutations.json")
    assert len(muts) >= 8
    for m in muts:
        text = (EX / m["file"]).read_text()
        found = len(re.findall(m["find"], text, flags=re.M)) if m.get("regex") else text.count(m["find"])
        assert found == m.get("count", 1), m["id"]
        assert m["find"] != m["replace"], m["id"]


def test_ports_of_the_rtl_are_in_section_9_of_the_note():
    text = (EX / "rtl" / "moe_ctrl.v").read_text()
    start = text.index("\nmodule moe_ctrl")
    top = text[start:text.index("\n);", start)]
    ports = re.findall(r"(?:input|output)\s+wire\s*(?:\[[^\]]*\])?\s*(\w+)", top)
    assert len(ports) >= 20 and "prec" not in ports       # the precision belongs to the expert record (note 4.3, A)
    note = NOTE.read_text()
    section = note[note.index("## 9."):note.index("## 10.")]
    for p in ports:
        assert f"`{p}" in section, f"port {p} is not in section 9 of docs/moe-tile.md"


def test_rtl_style_rules():
    for f in (EX / "rtl").glob("*.v"):
        text = re.sub(r"//.*", "", f.read_text())
        assert not re.search(r"\binitial\b|\$readmem|\blatch\b", text), f.name
        assert not re.search(r"\b(?:input|output|inout)\s+(?:wire\s+|reg\s+)?signed\b", text), f.name   # OpenSTA cannot read it
        assert not re.search(r"\b(?:logic|always_ff|always_comb|always_latch)\b", text), f.name         # Verilog-2001


_problems = doctor.diagnose(HostRunner())
requires_tools = pytest.mark.skipif(bool(_problems), reason="tool container not available: " + " ".join(_problems))


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_moe_ctrl_simulates_and_synthesizes(pdk, tmp_path):
    """Real tools, a few minutes: every RTL bench passes and synthesis finishes without a latch or a lint error."""
    p = tmp_path / "moe_ctrl"
    shutil.copytree(EX, p, ignore=shutil.ignore_patterns("build"))
    shutil.copytree(EXAMPLES / "moe_unit", tmp_path / "moe_unit", ignore=shutil.ignore_patterns("build"))     # sibling sources
    assert main(["build", str(p), "--pdk", pdk, "--until", "synth"]) == 1       # until synth is never a PASS
    st = json.loads((p / "build" / pdk / "status.json").read_text())
    stages = {s["stage"]: s for s in st["stages"]}
    assert [stages[n]["status"] for n in ("check", "sim", "synth")] == ["pass"] * 3
    tests = stages["sim"]["metrics"]["tests"]
    assert tests and all(t["passed"] for t in tests.values())
    assert stages["synth"]["metrics"]["cell_count"] > 0


@pytest.mark.slow
@requires_tools
def test_moe_ctrl_mutations_are_all_caught(tmp_path):
    """Every mutation of mutations.json is caught by a test of chip.yaml (a quarter of an hour with 6 jobs)."""
    assert mutate.main([str(EX), str(EX / "mutations.json"), "--jobs", "6"]) == 0


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_moe_ctrl_builds_to_pass(pdk, tmp_path, capsys):
    """The full build, as the orchestrator runs it (placement, routing, signoff and the gate-level runs)."""
    p = tmp_path / "moe_ctrl"
    shutil.copytree(EX, p, ignore=shutil.ignore_patterns("build"))
    shutil.copytree(EXAMPLES / "moe_unit", tmp_path / "moe_unit", ignore=shutil.ignore_patterns("build"))
    assert main(["build", str(p), "--pdk", pdk]) == 0
    st = json.loads((p / "build" / pdk / "status.json").read_text())
    assert st["verdict"] == {"ok": True, "reasons": []}
    assert [s["status"] for s in st["stages"]] == ["pass"] * 7
    sig = {s["stage"]: s for s in st["stages"]}["signoff"]["metrics"]
    assert sig["drc_violations"] == 0 and sig["lvs_mismatches"] == 0
    assert all(t["passed"] for name, t in sig["tests"].items())
    capsys.readouterr()
    assert main(["trace", str(p), "--pdk", pdk]) == 0
    assert "0 failing, 0 unverified" in capsys.readouterr().out
