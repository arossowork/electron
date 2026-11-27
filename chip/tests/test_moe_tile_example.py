"""The moe_tile example (the tile of docs/moe-tile.md sections 5 to 8): the committed tapes are what the generator makes
now, the program ROM is the committed firmware, the project passes `icflow check`, and the mutation list applies (all
fast, no docker). The slow tests are what the orchestrator runs with the tool container: firmware rebuild, simulation
and synthesis, and the full build on both PDKs (hours of gate-level simulation are not in them: the gate tests of
chip.yaml are a subset, see the README)."""

import importlib.util
import json
import re
import shutil
import subprocess
import sys

import pytest
from conftest import EXAMPLES

from icflow.cli import main
from icflow.core.validate import check_project
from icflow.tools import doctor
from icflow.tools.runner import HostRunner

EX = EXAMPLES / "moe_tile"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


gen = _load("moe_tile_gen_tile_vectors", EX / "gen_tile_vectors.py")
mkrom = _load("moe_tile_mkrom", EX / "fw" / "mkrom.py")
mutate = _load("moe_tile_mutate", EX / "mutate.py")
count = _load("moe_tile_count_insns", EX / "fw" / "count_insns.py")


def test_project_checks_clean():
    project, issues = check_project(EX)
    assert project is not None and issues == []
    tests = {t.name: t.level for t in project.tests}
    assert sum(1 for lv in tests.values() if lv == "rtl") >= 40 and sum(1 for lv in tests.values() if lv == "gate") >= 4
    assert {"rtl_dir_b2_t0", "rtl_dir_mixed_t1", "rtl_dirmix_t0", "rtl_dircfg_t1", "rtl_real_mixed_s_t1_pf1", "rtl_real_b8_s_t1_pf1",
            "gate_dircfg_t0", "gate_dir_mixed_t1"} <= set(tests)
    # the core and the unit are used by path, not copied
    assert "../rv32i_core/rtl/*.v" in project.sources and "../moe_unit/rtl/*.v" in project.sources
    assert not list((EX / "rtl").glob("rv32i_*")) and not list((EX / "rtl").glob("moe_unit*"))


def test_every_test_names_existing_data():
    """Each tape and slow-memory image named in a plusarg of chip.yaml exists."""
    import yaml
    cfg = yaml.safe_load((EX / "chip.yaml").read_text())
    for t in cfg["tests"]:
        pa = dict(a.split("=", 1) for a in t["plusargs"])
        assert (EX / "tiledata" / pa["tape"]).is_file(), t["name"]
        folder = EX / pa["imgdir"].replace("{project}/", "") if "imgdir" in pa else EX / "data"
        for k, v in pa.items():
            if k.startswith("slow"):
                assert (folder / v).is_file(), t["name"]


def test_committed_tapes_equal_the_generated_ones():
    made = gen.generate()
    assert set(made) == {p.name for p in (EX / "tiledata").glob("*")}, "a file in tiledata/ that the generator does not write"
    for name, text in made.items():
        assert (EX / "tiledata" / name).read_text() == text, f"{name} differs: run gen_tile_vectors.py gen"


def test_generator_is_deterministic():
    assert gen.generate() == gen.generate()


def _load_tape(name):
    """(messages, totals line) of a tape file."""
    recs = [bytes.fromhex(ln) for ln in (EX / "tiledata" / name).read_text().split()]
    assert recs[-1][0] == gen.T_END, f"{name}: the last line is the totals line (type 0)"
    return recs[:-1], recs[-1]


def _totals(end):
    return [int.from_bytes(end[4 + 2 * i:6 + 2 * i], "big") for i in range(4)]       # index, records, embed, transactions


def test_tapes_are_well_formed():
    total = 0
    for p in sorted((EX / "tiledata").glob("tape_*.hex")):
        lines = p.read_text().split("\n")
        assert lines[-1] == "" and all(re.fullmatch(r"[0-9a-f]{88}", ln) for ln in lines[:-1]), p.name
        recs, end = _load_tape(p.name)
        assert 8 <= len(recs) < 255                                   # the bench holds 256 lines, the last one is the totals
        assert all(r[0] in (gen.T_ACT, gen.T_PF, gen.T_CONFIG, gen.T_EMBED) for r in recs)
        assert recs[0][0] == gen.T_CONFIG                              # every run starts with a CONFIG
        ev = [r[36:39] for r in recs]
        assert all(a[i] <= b[i] for a, b in zip(ev, ev[1:]) for i in range(3)), "event counts are cumulative"
        words = {gen.T_CONFIG: 0, gen.T_PF: 1, gen.T_ACT: 1, gen.T_EMBED: 2}
        sums, ntx = [0, 0, 0], 0
        for r in recs:
            assert r[39] in (0, 1)
            if r[0] == gen.T_CONFIG:                                   # the payload is reserved 0, byte 3 names the image bank
                assert r[2] == 0 and r[3] in range(len(gen.ALLOCS)), p.name
                assert (r[39], r[40] << 8 | r[41], r[42] << 8 | r[43]) == (1, 0x0FFC, 4)      # the index table
            if r[39]:
                n = r[42] << 8 | r[43]
                assert n in (4, 16, 66, 130, 258)                       # index table, a row, a record of 2, 4, 8 bits
                sums[words[r[0]]] += n
                ntx += 1
        assert _totals(end) == [*sums, ntx], f"{p.name}: the totals line is the sum of the transactions of the tape"
        total += len(p.read_text())
    assert total < 250_000


def test_tape_coverage():
    """What the tapes make the tile do: every message type, hits, misses, loads by PREFETCH, an image change, records of
    three precisions in one slot pair, and the words read from the slow memory the golden counters give."""
    for alloc in gen.ALLOCS:
        for t in (0, 1):
            recs, _ = _load_tape(f"tape_dir_{alloc}_t{t}.hex")
            kinds = [r[0] for r in recs]
            assert {gen.T_ACT, gen.T_PF, gen.T_CONFIG, gen.T_EMBED} == set(kinds)
            hit, miss, pf = recs[-1][36:39]
            assert hit >= 8 and miss >= 8 and pf >= 3
            assert kinds.count(gen.T_CONFIG) == 2, "a CONFIG in the middle of the run"
            assert [r[3] for r in recs if r[0] == gen.T_CONFIG] == [gen.ALLOCS.index(alloc)] * 2
    for t in (0, 1):
        recs, _ = _load_tape(f"tape_dircfg_t{t}.hex")
        assert [r[3] for r in recs if r[0] == gen.T_CONFIG] == [1, 0, 2, 3, 0, 3], "CONFIG switches the image: b4 b2 b8 mixed b2 mixed"
        recs, end = _load_tape(f"tape_dirmix_t{t}.hex")
        lengths = [r[42] << 8 | r[43] for r in recs if r[0] in (gen.T_ACT, gen.T_PF) and r[39]]
        assert {66, 130, 258} <= set(lengths), "records of 2, 4 and 8 bits are loaded"
        assert len(lengths) >= 30, "and evicted and reloaded in a loop"
        assert recs[-1][37] >= 20 and recs[-1][38] >= 10, "many misses, many loads by PREFETCH"
    row = [r for r in _load_tape("tape_dircfg_t0.hex")[0] if r[0] == gen.T_EMBED][0]
    assert any(row[20:36]), "tile 0 returns a real row"
    row1 = [r for r in _load_tape("tape_dircfg_t1.hex")[0] if r[0] == gen.T_EMBED][0]
    assert not any(row1[20:36]), "tile 1 holds no table: zeros"
    # real runs: the counts of data/cache_*.json (the golden counters of the whole system) split over the tiles
    for alloc in gen.ALLOCS:
        for pattern in ("uniform", "skewed"):
            for pf in (0, 1):
                cache = json.loads((EX / "data" / f"cache_{alloc}_{pattern}_pf{pf}.json").read_text())
                for t in (0, 1):
                    recs, end = _load_tape(f"tape_real_{alloc}_{pattern}_pf{pf}_t{t}.hex")
                    gold = cache["tiles"][t]
                    assert tuple(recs[-1][36:39]) == tuple(gold[k] for k in ("act_hit", "act_miss", "pf_load"))
                    assert sum(r[0] == gen.T_PF for r in recs) == gold["rx_msgs"].get("PREFETCH", 0)
                    assert _totals(end) == [gold[k] for k in ("words_index", "words_records", "words_embed", "sm_transactions")]
                    assert sum(_totals(end)[:3]) == gold["words_read"]


def test_firmware_instruction_counts():
    """The instruction counts of the note (6.4): the precision per record costs a few instructions per message."""
    res = count.measure(EX / "fw" / "hex" / "moe_tile_fw.hex", True, (2, 4, 8))
    for b in (2, 4, 8):
        assert [res[(m, b)] for m in ("CONFIG", "ACT hit", "ACT miss", "PREFETCH load", "PREFETCH resident", "EMBED")] == \
            [48, 54, 77, 45, 21, 27]


def test_rom_is_the_committed_firmware():
    words = mkrom.read_hex(EX / "fw" / "hex" / "moe_tile_fw.hex")
    assert 50 < len(words) <= mkrom.DEPTH
    assert (EX / "rtl" / "moe_tile_rom.v").read_text() == mkrom.rom_text(words)
    assert mkrom.main(["--project", str(EX), "--check"]) == 0
    # every word is a 32-bit RV32I instruction (low bits 11: no compressed instruction)
    assert all(w & 3 == 3 for w in words)


def test_firmware_uses_no_stack_and_no_data_memory():
    """The firmware touches the MMIO block only: no load or store through sp, no data section."""
    src = (EX / "fw" / "moe_tile_fw.S").read_text()
    assert not re.search(r"\b(sp|x2)\b", src)
    assert ".data" not in src and ".bss" not in src
    lst = (EX / "fw" / "hex" / "moe_tile_fw.lst").read_text()
    mem = re.findall(r"\t(?:lw|sw|lb|lbu|lh|lhu|sb|sh)\t[^,]+,(-?\d+)\((\w+)\)", lst)
    assert mem and all(base in ("s0", "t3") for _, base in mem)        # s0 = MMIO base, t3 = base + 16*slot (peek)


def test_mutation_list_applies_to_the_sources(tmp_path):
    muts = mutate.load_mutations(EX / "mutations.json")
    assert len(muts) >= 40
    assert len([m for m in muts if m["id"].startswith(("index_", "offset_", "pc_", "record_length_ignores"))]) >= 4
    kinds = set()
    for m in muts:
        copy = tmp_path / m["id"]
        shutil.copytree(EX / "rtl", copy / "rtl", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(EX / "fw", copy / "fw", ignore=shutil.ignore_patterns("hex", "__pycache__"))
        before = {p: p.read_text() for p in copy.rglob("*") if p.is_file()}
        mutate.apply_mutation(copy, m)            # raises when a text does not occur exactly `count` times
        assert any(p.read_text() != before[p] for p in before), m["id"]
        kinds.update(e["file"].split("/")[0] for e in mutate.edits_of(m))
        if "post" in m:
            assert all(a[0] == "sh" and "{project}" in " ".join(a) for a in m["post"]), m["id"]
    assert kinds == {"rtl", "fw"}, "bugs in both the RTL and the firmware"


_problems = doctor.diagnose(HostRunner())
requires_tools = pytest.mark.skipif(bool(_problems), reason="tool container not available: " + " ".join(_problems))


@pytest.mark.slow
@requires_tools
def test_firmware_rebuilds_to_the_committed_hex(tmp_path):
    """fw/build.sh (the container's riscv64-unknown-elf-gcc) gives the committed hex file and ROM."""
    p = tmp_path / "moe_tile"
    shutil.copytree(EX, p, ignore=shutil.ignore_patterns("build", "data", "tiledata"))
    (p.parent / "rv32i_core").mkdir()
    run = subprocess.run([str(EX / "fw" / "build.sh"), str(p)], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr
    assert (p / "fw/hex/moe_tile_fw.hex").read_text() == (EX / "fw/hex/moe_tile_fw.hex").read_text()
    assert (p / "rtl/moe_tile_rom.v").read_text() == (EX / "rtl/moe_tile_rom.v").read_text()


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_moe_tile_simulates_and_synthesizes(pdk, tmp_path):
    """Real tools, a few minutes: every RTL test passes and synthesis finishes without a latch or a lint error."""
    ws = tmp_path
    for name in ("moe_tile", "rv32i_core", "moe_unit"):
        shutil.copytree(EXAMPLES / name, ws / name, ignore=shutil.ignore_patterns("build"))
    assert main(["build", str(ws / "moe_tile"), "--pdk", pdk, "--until", "synth"]) == 1     # until synth is never a PASS
    st = json.loads((ws / "moe_tile" / "build" / pdk / "status.json").read_text())
    stages = {s["stage"]: s for s in st["stages"]}
    assert [stages[n]["status"] for n in ("check", "sim", "synth")] == ["pass"] * 3
    tests = stages["sim"]["metrics"]["tests"]
    assert len(tests) >= 40 and all(t["passed"] for t in tests.values())
    assert stages["synth"]["metrics"]["cell_count"] > 0


@pytest.mark.slow
@requires_tools
@pytest.mark.parametrize("pdk", ["sky130A", "gf180mcuD"])
def test_moe_tile_builds_to_pass(pdk, tmp_path, capsys):
    """The full build, as the orchestrator runs it (placement, routing, signoff and the gate-level subset)."""
    ws = tmp_path
    for name in ("moe_tile", "rv32i_core", "moe_unit"):
        shutil.copytree(EXAMPLES / name, ws / name, ignore=shutil.ignore_patterns("build"))
    assert main(["build", str(ws / "moe_tile"), "--pdk", pdk]) == 0
    st = json.loads((ws / "moe_tile" / "build" / pdk / "status.json").read_text())
    assert st["verdict"] == {"ok": True, "reasons": []}
    assert [s["status"] for s in st["stages"]] == ["pass"] * 7
    sig = {s["stage"]: s for s in st["stages"]}["signoff"]["metrics"]
    assert sig["drc_violations"] == 0 and sig["lvs_mismatches"] == 0
    assert all(t["passed"] for n, t in sig["tests"].items() if n.startswith("gate_"))
    capsys.readouterr()
    assert main(["trace", str(ws / "moe_tile"), "--pdk", pdk]) == 0
    assert "0 failing, 0 unverified" in capsys.readouterr().out
