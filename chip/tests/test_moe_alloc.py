"""Precision per expert record in the moe-tile golden model (docs/moe-tile.md 3.2, 4.3, 4.4, decision A of 2026-11-26): header
word 0, packed slow-memory images and the index table, allocations (b2, b4, b8, mixed, usage_*, explicit), uniform
allocations equal to the earlier uniform model, bit-exactness of mixed runs, slow-memory word accounting, the generated
files and the mixed-report (all fast)."""

import json
import sys

import pytest
from conftest import EXAMPLES
from test_moe_model import reference_token

sys.path.insert(0, str(EXAMPLES / "moe_tile" / "model"))

import moe_cache as mc  # noqa: E402
import moe_model as mm  # noqa: E402
import moe_ops as ops  # noqa: E402

DATA = EXAMPLES / "moe_tile" / "data"
PC = {2: 0, 4: 1, 8: 2}


def tile0(kind, layer, e):
    return mc.msg(kind, 0, layer, e)


# ---- header word 0 and records ------------------------------------------------------------------------------------
def test_header_word_0_carries_the_precision_code():
    for b in ops.BITS:
        m = mm.Model(1, b)
        for l in range(2):
            for e in range(8):
                w = m.record(l, e)
                ex = m.experts[l][e]
                assert w[0] == ex.sh1 | PC[b] << 5 and w[0] < 128 and w[1] == ex.sh2 and len(w) == 2 + 32 * b
                assert ops.record_bits(w) == b and (w[0] >> 5) & 3 == PC[b]
    with pytest.raises(ValueError):
        ops.record_bits([3 << 5] + [0] * 65)        # reserved code 3
    with pytest.raises(ValueError):
        ops.record_bits([1 << 7] + [0] * 65)        # bit 7 set
    rec = mm.Model(1, 4).record(0, 0)
    with pytest.raises(ValueError):
        ops.unpack_expert(rec, 8)                   # the header says 4 bits
    assert ops.unpack_expert(rec)[2:] == (rec[0] & 31, rec[1])


def test_expert_forward_reads_the_precision_from_the_header():
    m = mm.Model(1, "mixed")
    xn = [(-1) ** i * (7 * i + 3) for i in range(16)]
    for l in range(2):
        for e in range(8):
            w = m.record(l, e)
            assert ops.expert_forward(w, None, xn) == ops.expert_forward(w, m.alloc[l][e], xn)


# ---- allocations --------------------------------------------------------------------------------------------------
def test_uniform_presets_and_ints_agree():
    for b in ops.BITS:
        a, c = mm.Model(1, b), mm.Model(1, f"b{b}")
        assert a.alloc == c.alloc == [[b] * 8] * 2 and a.bits == c.bits == b and a.avg_bits() == b
        assert a.alloc_name == f"b{b}"
    assert mm.Model(1, [[8] * 8, [8] * 8]).bits == 8


def test_mixed_rule_every_tile_has_all_three_precisions():
    m = mm.Model(1, "mixed")
    assert m.bits is None and m.avg_bits() == 4.5
    for l in range(2):
        for e in range(8):
            assert m.alloc[l][e] == (2, 4, 8, 4)[l * 2 + (e >> 2)]
    for t in range(4):
        assert m.tile_bits(t) == [2, 4, 8, 4] and m.index_words(t) == [0, 1, 2, 1]


def test_mixed_is_a_per_expert_pick_from_the_uniform_models():
    mixed = mm.Model(3, "mixed", "skewed")
    uni = {b: mm.Model(3, b, "skewed") for b in ops.BITS}
    for l in range(2):
        for e in range(8):
            b = mixed.alloc[l][e]
            assert mixed.record(l, e) == uni[b].record(l, e)
            assert mixed.experts[l][e].W1 == uni[b].experts[l][e].W1
    assert mixed.embed == uni[4].embed and mixed.router_image() == uni[4].router_image()


def test_usage_rule_hand_cases():
    # all equal: the ties go to the lower expert number: experts 0, 1 get 8 bits, experts 6, 7 get 2 bits
    g = mm.alloc_from_usage([[5] * 8, [5] * 8])
    assert g[0] == (8, 8, 4, 4, 4, 4, 2, 2) == g[1]
    # picks 0 9 ... : order 1 (9), 4 (7), 2 (3), 3 (3), 6 (1), 7 (1), 0 (0), 5 (0)
    g = mm.alloc_from_usage([[0, 9, 3, 3, 7, 0, 1, 1], [1, 0, 0, 0, 0, 0, 0, 0]])
    assert g[0] == (2, 8, 4, 4, 8, 2, 4, 4)
    assert g[1] == (8, 8, 4, 4, 4, 4, 2, 2)           # expert 0 first (1 pick), then ties by number: 1 gets 8; 6, 7 get 2
    assert all(sorted(r) == [2, 2, 4, 4, 4, 4, 8, 8] for r in g)


def test_usage_allocation_follows_the_measured_histogram():
    seed = 2
    for pattern in mm.PATTERNS:
        grid = mm.usage_alloc(seed, pattern)
        hist = mm.usage_histogram(mm.Model(seed, 8, pattern), mm.usage_calibration_tokens(seed))
        assert grid == mm.alloc_from_usage(hist)
        for l in range(2):
            most = max(range(8), key=lambda e: (hist[l][e], -e))
            assert grid[l][most] == 8
            assert min(hist[l][e] for e in range(8) if grid[l][e] == 8) >= max(hist[l][e] for e in range(8) if grid[l][e] == 4)
            assert max(hist[l][e] for e in range(8) if grid[l][e] == 2) <= min(hist[l][e] for e in range(8) if grid[l][e] == 4)
        m = mm.Model(seed, f"usage_{pattern}", pattern)
        assert m.alloc_name == f"usage_{pattern}" and m.alloc == [list(r) for r in grid] and m.avg_bits() == 4.5
        assert mm.Model(seed, "usage", pattern).alloc == m.alloc
    # the skewed router concentrates the 8-bit records on its hot experts
    sk = mm.usage_alloc(seed, "skewed")
    for l in range(2):
        assert all(sk[l][e] == 8 for e in mm.hot_experts(seed, l)[:1])


def test_bad_allocations_are_refused():
    for bad in ("b3", "usage_flat", "nonsense", [[8] * 8], [[8] * 8, [8] * 7], [[3] * 8, [8] * 8]):
        with pytest.raises(ValueError):
            mm.Model(1, bad)


# ---- slow-memory image: packed records and the index table --------------------------------------------------------
def decode_image(img, tile):
    """What the tile firmware does: read the index words, add up the record lengths, unpack every record."""
    pcs = img[0x0FFC:0x1000]
    bits = [ops.BITS_OF_PC[p] for p in pcs]
    out, off = [], 0
    for b in bits:
        rec = img[off:off + ops.record_words(b)]
        assert ops.record_bits(rec) == b
        out.append((off, b, ops.unpack_expert(rec)))
        off += ops.record_words(b)
    return out


@pytest.mark.parametrize("alloc", ["b2", "b8", "mixed", "usage_uniform", "usage_skewed"])
def test_slow_image_packing_and_index_round_trip(alloc):
    m = mm.Model(1, alloc, "uniform" if alloc != "usage_skewed" else "skewed")
    for t in range(4):
        img = m.slow_image(t)
        assert len(img) == mm.SLOW_LEN[t] and all(0 <= v < 256 for v in img)
        offs = ops.record_offsets(m.tile_bits(t))
        assert offs[0] == 0 and all(offs[i + 1] - offs[i] == ops.record_words(m.tile_bits(t)[i]) for i in range(3))
        end = offs[3] + ops.record_words(m.tile_bits(t)[3])
        assert end <= 4 * 258 <= 0x0FFC and not any(img[end:0x0FFC])
        for n, (off, b, (W1, W2, sh1, sh2)) in enumerate(decode_image(img, t)):
            l, e = ops.expert_of(t, n)
            ex = m.experts[l][e]
            assert (off, b) == (offs[n], m.alloc[l][e]) and (W1, W2, sh1, sh2) == (ex.W1, ex.W2, ex.sh1, ex.sh2)
    t0 = m.slow_image(0)
    assert [(x + 128) % 256 - 128 for x in t0[0x1000:0x1010]] == m.embed[0]
    assert not any(m.slow_image(1)[0x1000:])


def test_mixed_image_offsets():
    img = mm.Model(1, "mixed").slow_image(2)
    assert ops.record_offsets([2, 4, 8, 4]) == [0, 66, 196, 454]
    assert img[0x0FFC:0x1000] == [0, 1, 2, 1]
    assert (img[0] >> 5, img[66] >> 5, img[196] >> 5, img[454] >> 5) == (0, 1, 2, 1)


# ---- uniform allocations are the earlier model --------------------------------------------------------------------
@pytest.mark.parametrize("b", ops.BITS)
@pytest.mark.parametrize("pattern", mm.PATTERNS)
def test_uniform_alloc_reproduces_the_committed_expected_outputs(b, pattern):
    toks = mm.gen_tokens(1, 8)
    run = mm.Model(1, f"b{b}", pattern).run(toks)
    want = [int(x, 16) for x in (DATA / f"expect_b{b}_{pattern}.hex").read_text().split()]
    assert [v & 0xFF for r in run["tokens"] for v in r["x"]] == want
    # counters: the earlier data had 258 / 130 / 66 words per load and no index read
    for c in run["cache"].counters:
        assert c["words_read"] == c["sm_words"] == 4 + 16 * c["embeds"] + ops.record_words(b) * (c["act_miss"] + c["pf_load"])


# ---- mixed runs are bit exact per record --------------------------------------------------------------------------
@pytest.mark.parametrize("alloc,pattern", [("mixed", "uniform"), ("mixed", "skewed"), ("usage_uniform", "uniform"),
                                           ("usage_skewed", "skewed")])
def test_mixed_run_matches_direct_reference(alloc, pattern):
    m = mm.Model(2, alloc, pattern)
    for token in range(16):
        res = m.run_token(token)
        ref = reference_token(m, token)
        assert [(r["a"], r["bb"], r["ga"], r["x"]) for r in res["layers"]] == ref
    # and the per-record plane-wise forward equals the direct integer weights of that record's own precision
    xn = [(7 * i) % 61 - 30 for i in range(16)]
    for l in range(2):
        for e in range(8):
            ex = m.experts[l][e]
            h, s, y = ops.expert_forward(ex.words, None, xn)
            assert h == ops.matvec_direct(ex.W1, ex.sh1, xn) and y == ops.matvec_direct(ex.W2, ex.sh2, s)


def test_mixed_differs_from_the_uniform_allocations_and_is_deterministic():
    toks = mm.gen_tokens(1, 12)
    outs = {a: [r["x"] for r in mm.Model(1, a).run(toks)["tokens"]] for a in ("b2", "b4", "b8", "mixed")}
    assert len({json.dumps(v) for v in outs.values()}) == 4
    assert outs["mixed"] == [r["x"] for r in mm.Model(1, "mixed").run(toks)["tokens"]]
    grid = [[(2, 4, 8, 4)[l * 2 + (e >> 2)] for e in range(8)] for l in range(2)]
    assert [r["x"] for r in mm.Model(1, grid).run(toks)["tokens"]] == outs["mixed"]


# ---- messages and word accounting ---------------------------------------------------------------------------------
def test_config_payload_is_zero_and_messages_do_not_depend_on_the_allocation():
    toks = mm.gen_tokens(1, 6)
    ref = mm.Model(1, "b8").run(toks)["messages"]
    assert [m for m in ref[:4]] == [mc.Msg("CONFIG", t, None, None, 0, 2) for t in range(4)]
    for a in ("b2", "mixed"):
        assert [m.kind for m in mm.Model(1, a).run(toks)["messages"][:4]] == ["CONFIG"] * 4
    assert mc.Control().start(8) == mc.Control().start()


def test_words_accounting_with_a_mixed_allocation():
    sim = mc.CacheSim(alloc=[[2, 2, 2, 2, 4, 4, 4, 4], [8, 8, 8, 8, 4, 4, 4, 4]])   # mixed
    sim.process(mc.msg("CONFIG", 0, arg=0))
    seq = [("ACT", 0, 0), ("ACT", 0, 4), ("ACT", 1, 0), ("ACT", 1, 4)]               # n = 0, 1, 2, 3: 2, 4, 8, 4 bits
    out = [sim.process(tile0(*s)) for s in seq]
    assert [o["sm_words"] for o in out] == [66, 130, 258, 130]
    assert [o["sm_addr"] for o in out] == [0, 66, 196, 454]
    assert [o["bits"] for o in out] == [2, 4, 8, 4]
    c = sim.counters[0]
    assert c["words_records"] == 66 + 130 + 258 + 130 and c["words_index"] == 4 and c["words_read"] == 4 + 584
    assert c["sm_cycles"] == (25 + 8 * 4) + sum(25 + 8 * w for w in (66, 130, 258, 130))
    # the slot holds two records: n = 2 evicted n = 0; a hit reads nothing
    assert [o.get("evicted") for o in out] == [None, None, 0, 1]
    before = c["words_read"]
    sim.process(tile0("ACT", 1, 0))
    assert c["words_read"] == before and c["act_hit"] == 1


def test_run_words_equal_the_sum_over_the_trace():
    toks = mm.gen_tokens(1, 24)
    for a in ("mixed", "b4"):
        for pf in (False, True):
            run = mm.Model(1, a, "uniform").run(toks, prefetch=pf)
            for t, c in enumerate(run["cache"].counters):
                tr = run["cache"].trace[t]
                assert c["words_read"] == sum(x.get("sm_words", 0) for x in tr)
                assert c["words_read"] == c["words_index"] + c["words_embed"] + c["words_records"]
                recs = [x for x in tr if x["kind"] in ("ACT", "PREFETCH") and x["result"] in ("act_miss", "pf_load")]
                assert c["words_records"] == sum(2 + 32 * x["bits"] for x in recs)


def test_fewer_bits_read_fewer_words():
    toks = mm.gen_tokens(1, 64)
    tot = {a: mm.Model(1, a, "uniform").run(toks, prefetch=False)["cache"].totals()["words_read"] for a in ("b2", "b4", "b8")}
    assert tot["b2"] < tot["b4"] < tot["b8"]


# ---- generated files and the report -------------------------------------------------------------------------------
def test_generated_file_names_cover_every_allocation():
    names = {p.name for p in DATA.iterdir()}
    for a in mm.ALLOCS:
        assert {f"slow_{a}_t{t}.hex" for t in range(4)} <= names
        for p in mm.PATTERNS:
            assert f"expect_{a}_{p}.hex" in names and f"layers_{a}_{p}.json" in names
            for pf in (0, 1):
                assert f"cache_{a}_{p}_pf{pf}.json" in names and f"trace_{a}_{p}_pf{pf}.json" in names


def test_committed_mixed_image_and_counters():
    img = [int(x, 16) for x in (DATA / "slow_mixed_t3.hex").read_text().split()]
    assert len(img) == 0x1000 and img[0x0FFC:] == [0, 1, 2, 1]
    meta = json.loads((DATA / "meta.json").read_text())
    assert meta["alloc"]["mixed"]["record_offsets"] == [[0, 66, 196, 454]] * 4 and meta["alloc"]["mixed"]["avg_bits"] == 4.5
    cj = json.loads((DATA / "cache_mixed_skewed_pf1.json").read_text())
    for c in cj["tiles"]:
        assert c["words_index"] == 4 and c["words_read"] == c["sm_words"]
        assert c["words_read"] == c["words_index"] + c["words_embed"] + c["words_records"]


def test_mixed_report_is_reproducible_and_complete():
    a = mm.mixed_report(range(1, 3), 24)
    assert a == mm.mixed_report(range(1, 3), 24)
    for name in ("b2", "b4", "b8", "mixed", "usage_uniform", "usage_skewed"):
        assert f"| {name} |" in a
    assert "owns only 4 records" in a and "## router uniform" in a and "## router skewed" in a
    cells = mm.mixed_cells(range(1, 3), 24)
    assert len(cells) == 2 * 5 * 2 and all(len(v) == 2 for v in cells.values())
    for pat in mm.PATTERNS:
        avg = {k[1]: v[0]["avg_bits"] for k, v in cells.items() if k[0] == pat}
        assert avg["b2"] == 2 and avg["b4"] == 4 and avg["b8"] == 8 and avg["mixed"] == 4.5 == avg[f"usage_{pat}"]
