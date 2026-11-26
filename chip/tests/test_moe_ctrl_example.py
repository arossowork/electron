"""The moe_ctrl example (control die of docs/moe-tile.md section 4): the committed tapes are what the generator makes now
and agree with the committed golden data of chip/examples/moe_tile/data, the project passes `icflow check`, the
mutation list applies, the port list of the RTL is the one of the note (fast, no docker). The slow tests are what the
orchestrator runs with the tool container: simulation and synthesis, and the full build."""

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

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
    for alloc in ALLOCS:
        for pattern in ("uniform", "skewed"):
            for pf in (0, 1):
                assert f"sys_{alloc}_{pattern}_pf{pf}" in names
    assert {"sys_b4_skewed_pf1_gaps", "sys_mixed_uniform_pf0_gaps12", "sys_long_mixed_uniform_pf1"} <= set(names)
    own = [f for f in project.data_files if f.startswith("data/")]
    assert sorted(own) == sorted(f"data/{p.name}" for p in (EX / "data").glob("*.hex"))
    assert any(f.startswith("../moe_tile/data/slow_") for f in project.data_files)


def test_every_test_names_an_existing_tape_and_router():
    cfg = yaml.safe_load((EX / "chip.yaml").read_text())
    for t in cfg["tests"]:
        if t["name"].startswith("sys_"):
            continue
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


def _sys_args(t):
    return dict(a.split("=", 1) for a in t.get("plusargs", []))


def test_every_system_test_names_existing_golden_and_counter_files():
    cfg = yaml.safe_load((EX / "chip.yaml").read_text())
    systems = [t for t in cfg["tests"] if t["name"].startswith("sys_")]
    assert len(systems) == 19
    for t in systems:
        args = _sys_args(t)
        assert t["bench"] == "tb/tb_moe_system.v" and t["level"] == "rtl" and t.get("timeout_s", 0) >= 3000, t["name"]
        assert sorted(t["extra_sources"]) == ["../moe_tile/rtl/*.v", "../rv32i_core/rtl/*.v"], t["name"]
        alloc, pattern, pf = args["alloc"], args["pattern"], args["pf"]
        assert alloc in ALLOCS and pattern in ("uniform", "skewed") and pf in ("0", "1"), t["name"]
        for tile in range(4):
            assert (GOLDEN / f"slow_{alloc}_t{tile}.hex").is_file(), t["name"]
        assert (GOLDEN / f"router_{pattern}.hex").is_file() and (GOLDEN / "tokens.hex").is_file()
        if "tokens" in args:                                     # the long run names its own files
            for key in ("tokens", "expect", "counters"):
                assert (EX / "data" / Path(args[key]).name).is_file(), t["name"]
        else:
            assert (GOLDEN / f"expect_{alloc}_{pattern}.hex").is_file(), t["name"]
            assert (EX / "data" / f"sys_{alloc}_{pattern}_pf{pf}.hex").is_file(), t["name"]


def _words(name):
    lines = (EX / "data" / name).read_text().split("\n")
    assert lines[-1] == "" and all(re.fullmatch(r"[0-9a-f]{8}", ln) for ln in lines[:-1]), name
    return [int(ln, 16) for ln in lines[:-1]]


@pytest.mark.parametrize("alloc", ALLOCS)
@pytest.mark.parametrize("pattern", ["uniform", "skewed"])
@pytest.mark.parametrize("pf", [0, 1])
def test_system_counters_are_the_golden_cache_json(alloc, pattern, pf):
    """The 4 x 16 words the system bench compares are the committed golden counters (read again here, independently)."""
    cache = json.loads((GOLDEN / f"cache_{alloc}_{pattern}_pf{pf}.json").read_text())
    w = _words(f"sys_{alloc}_{pattern}_pf{pf}.hex")
    assert len(w) == 64
    tot = cache["totals"]
    per = [w[16 * t:16 * t + 16] for t in range(4)]
    assert sum(p[0] for p in per) == tot["act_hit"] and sum(p[1] for p in per) == tot["act_miss"]
    assert sum(p[2] for p in per) == tot["pf_load"] and sum(p[3] for p in per) == tot["words_read"]
    for t, c in enumerate(cache["tiles"]):
        assert per[t][4] == c["sm_transactions"] and per[t][12] == c["rx_bytes"] and per[t][13] == c["tx_bytes"]
        assert per[t][5:9] == [c["rx_msgs"].get(k, 0) for k in ("CONFIG", "EMBED", "ACT", "PREFETCH")]
        assert per[t][9:12] == [c["tx_msgs"].get(k, 0) for k in ("ACK", "ROW", "RES")]
        assert per[t][14:] == [0, 0]
    assert per[0][6] == 8 and sum(p[7] for p in per) == 32          # 8 tokens, 2 layers, 2 ACT
    if pf == 0:
        assert sum(p[8] for p in per) == 0 and per[0][2] == 0
    else:
        assert sum(p[8] for p in per) > 0


def test_long_run_files_extend_the_golden_ones():
    toks = [int(x, 16) for x in (EX / "data" / "sys_long_tokens.hex").read_text().split()]
    gold = [int(x, 16) for x in (GOLDEN / "tokens.hex").read_text().split()]
    assert len(toks) == gen.LONG_TOKENS and toks[:len(gold)] == gold
    alloc, pattern, _ = gen.LONG
    exp = [int(x, 16) for x in (EX / "data" / "sys_long_expect.hex").read_text().split()]
    gexp = [int(x, 16) for x in (GOLDEN / f"expect_{alloc}_{pattern}.hex").read_text().split()]
    assert len(exp) == 16 * len(toks) and exp[:len(gexp)] == gexp
    w, g = _words("sys_long_counters.hex"), _words(f"sys_{alloc}_{pattern}_pf1.hex")
    assert len(w) == 64
    assert all(a >= b for a, b in zip(w, g))                        # more tokens, never fewer events, words or bytes


def test_system_mutation_list_applies_and_names_system_only_behaviour():
    muts = mutate.load_mutations(EX / "system_mutations.json")
    assert len(muts) >= 3
    for m in muts:
        for e in mutate.edits_of(m):
            text = (EX / e["file"]).read_text()
            found = len(re.findall(e["find"], text, flags=re.M)) if e.get("regex") else text.count(e["find"])
            assert found == e.get("count", 1), m["id"]
            assert e["find"] != e["replace"], m["id"]
        assert m["id"].startswith("sys_")


def test_measure_script_parses_the_stat_lines_of_the_bench():
    meas = _load("moe_ctrl_measure_system", EX / "measure_system.py")
    lines = ["STAT run alloc=b8 pattern=uniform pf=1 tokens=8 warm=2 gap=0",
             "STAT cycles total=100 config=7 window=60 window_tokens=6",
             "STAT token 0 start=1 end=10 cycles=10",
             "STAT buckets embed=1 die=2 dispatch=3 collect=40 collect_sm=20 collect_compute=10 collect_other=10 idle=4 layers=12",
             "STAT layer 0 collect=3 tile=1 sm=1 compute=1 other=1",
             "STAT tile 0 act_hit=1 act_miss=2 pf_load=3 words=4 transactions=5 sm_cycles=6 unit_busy_cycles=7 to_tile_bytes=8 from_tile_bytes=9",
             "STAT packets 0 to_tile ACT=1 PREFETCH=2 CONFIG=0 EMBED=3 from_tile RES=1 ROW=3 ACK=0"]
    d = meas.parse(lines)
    assert d["cycles"]["window"] == 60 and d["tokens"] == [10] and d["layers"][0]["tile"] == 1
    assert d["tiles"][0]["words"] == 4 and d["packets"][0]["PREFETCH"] == 2 and d["buckets"]["collect"] == 40
    row = meas.summarize({"stat": {**d, "tiles": {0: d["tiles"][0]}, "packets": {0: d["packets"][0]}}})
    assert abs(row["cycles"] - 10) < 1e-9 and abs(row["hit"] - 1 / 3) < 1e-9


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


def _copy_with_siblings(tmp_path):
    """The project and the folders its sources and system tests read: the unit, the tile and its golden data, the core."""
    p = tmp_path / "moe_ctrl"
    shutil.copytree(EX, p, ignore=shutil.ignore_patterns("build", "__pycache__"))
    for sib in ("moe_unit", "moe_tile", "rv32i_core"):
        shutil.copytree(EXAMPLES / sib, tmp_path / sib, ignore=shutil.ignore_patterns("build", "__pycache__"))
    return p


def _die_tests():
    cfg = yaml.safe_load((EX / "chip.yaml").read_text())
    return [t["name"] for t in cfg["tests"] if t["level"] == "rtl" and not t["name"].startswith("sys_")]


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_moe_ctrl_simulates_and_synthesizes(pdk, tmp_path):
    """Real tools, about ten minutes: every RTL bench (the die against behavioral tiles, and the 19 system runs with four
    real tiles) passes and synthesis finishes without a latch or a lint error."""
    p = _copy_with_siblings(tmp_path)
    assert main(["build", str(p), "--pdk", pdk, "--until", "synth"]) == 1       # until synth is never a PASS
    st = json.loads((p / "build" / pdk / "status.json").read_text())
    stages = {s["stage"]: s for s in st["stages"]}
    assert [stages[n]["status"] for n in ("check", "sim", "synth")] == ["pass"] * 3
    tests = stages["sim"]["metrics"]["tests"]
    assert tests and all(t["passed"] for t in tests.values())
    assert sum(1 for n in tests if n.startswith("sys_")) == 19
    assert stages["synth"]["metrics"]["cell_count"] > 0


@pytest.mark.slow
@requires_tools
def test_moe_ctrl_mutations_are_all_caught(tmp_path):
    """Every mutation of mutations.json is caught by a test of the die's own bench (the system runs are left out: they
    are slow and the mutations of system_mutations.json cover them)."""
    assert mutate.main([str(EX), str(EX / "mutations.json"), "--jobs", "6", "--tests", ",".join(_die_tests())]) == 0


@pytest.mark.slow
@requires_tools
def test_moe_ctrl_system_mutations_are_all_caught(tmp_path):
    """Every mutation of system_mutations.json is caught by one of four system runs (about ten minutes with 4 jobs)."""
    tests = "sys_b8_uniform_pf1,sys_b2_skewed_pf0,sys_mixed_uniform_pf1,sys_b4_skewed_pf1_gaps"
    assert mutate.main([str(EX), str(EX / "system_mutations.json"), "--jobs", "4", "--tests", tests, "--timeout", "1500"]) == 0


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_moe_ctrl_builds_to_pass(pdk, tmp_path, capsys):
    """The full build, as the orchestrator runs it (placement, routing, signoff and the gate-level runs)."""
    p = _copy_with_siblings(tmp_path)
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
