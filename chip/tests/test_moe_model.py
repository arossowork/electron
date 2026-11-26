"""The moe-tile golden model (chip/examples/moe_tile/model, docs/moe-tile.md): operations against hand-computed cases and
properties, tables, layouts, cache policy, the whole model, and the committed generated files (all fast)."""

import functools
import json
import math
import random
import re
import statistics
import sys
from fractions import Fraction

import pytest
from conftest import EXAMPLES

MODEL_DIR = EXAMPLES / "moe_tile" / "model"
sys.path.insert(0, str(MODEL_DIR))

import moe_cache as mc  # noqa: E402
import moe_model as mm  # noqa: E402
import moe_ops as ops  # noqa: E402
from moe_rng import Rng  # noqa: E402

DATA = EXAMPLES / "moe_tile" / "data"
ROM = EXAMPLES / "moe_unit" / "rtl" / "moe_tables.v"


@functools.lru_cache(maxsize=None)
def model(seed=1, bits=8, pattern="uniform"):
    return mm.Model(seed, bits, pattern)


def rand_i8(rng, n=16):
    return [rng.randrange(-128, 128) for _ in range(n)]


# ---- PRNG ---------------------------------------------------------------------------------------------------------
def test_splitmix64_reference_vector():
    r = Rng(0)
    assert [r.u64() for _ in range(3)] == [0xE220A8397B1DCDAF, 0x6E789E6AA1B965F4, 0x06C45D188009454F]


def test_streams_are_independent_and_reproducible():
    assert Rng(1, "a", 2).u64() == Rng(1, "a", 2).u64()
    assert len({Rng(1, "a", 2).u64(), Rng(1, "a", 3).u64(), Rng(1, "b", 2).u64(), Rng(2, "a", 2).u64()}) == 4


def test_normal_has_the_documented_spread():
    r = Rng(7, "stat")
    xs = [r.normal(11) for _ in range(20000)]
    assert abs(statistics.mean(xs)) < 1.5 and 31 < statistics.pstdev(xs) < 33
    r = Rng(7, "stat4")
    ws = [r.normal(19 - 4) for _ in range(20000)]
    assert 1.9 < statistics.pstdev(ws) < 2.1             # 2^(4-3)


def test_below_is_in_range_and_covers():
    r = Rng(3, "below")
    vals = {r.below(7) for _ in range(500)}
    assert vals == set(range(7))


# ---- scalar semantics ---------------------------------------------------------------------------------------------
@pytest.mark.parametrize("v,s,want", [(5, 1, 3), (-5, 1, -2), (-3, 1, -1), (-1, 1, 0), (1, 1, 1), (2, 2, 1), (-2, 2, 0),
                                      (-6, 2, -1), (6, 2, 2), (7, 0, 7), (-7, 0, -7), (127 * 256, 8, 127), (-129, 0, -129)])
def test_rs_hand_cases(v, s, want):
    assert ops.rs(v, s) == want


def test_rs_is_round_half_up_for_all_small_values():
    for s in range(0, 6):
        for v in range(-300, 300):
            assert ops.rs(v, s) == math.floor(Fraction(v, 1 << s) + Fraction(1, 2))


def test_sat8_and_requant():
    assert [ops.sat8(v) for v in (-129, -128, 0, 127, 128, 10**6)] == [-128, -128, 0, 127, 127, 127]
    assert ops.requant(128 * 8, 3) == 127 and ops.requant(-129 * 8, 3) == -128 and ops.requant(-4, 3) == 0


def test_scale_identity_at_256_shift_8():
    x = list(range(-128, 128))
    assert ops.scale(x, 256, 8) == x


def test_scale_negative_half_and_saturation():
    assert ops.scale([-1], 128, 8) == [0]              # -128 + 128 = 0
    assert ops.scale([-3], 128, 8) == [-1]             # -384 + 128 >> 8 = -1
    assert ops.scale([1], -128, 8) == [0]              # -128 + 128
    assert ops.scale([127], 511, 0) == [127] and ops.scale([-128], 511, 0) == [-128]
    assert ops.scale([5], 0, 3) == [0]
    with pytest.raises(ValueError):
        ops.scale([1], 512, 0)
    with pytest.raises(ValueError):
        ops.scale([1], -513, 0)


def test_scale_len_and_vadd():
    assert ops.scale([10, 20, 30], 16, 2, 2) == [40, 80]
    assert ops.scale([10, 20, 30], 64, 2, 2) == [127, 127]
    assert ops.vadd([100, -100, 3], [100, -100, -4]) == [127, -128, -1]
    assert ops.vadd([1, 2, 3], [4, 5, 6], 2) == [5, 7]


def test_dot_keep_and_extremes():
    a = [-128] * 16
    assert ops.dot(a, a, 16) == 16 * 128 * 128 == 1 << 18
    acc = 0
    for _ in range(16):                               # a dot of 256 elements by 16 DOTs with keep
        acc = ops.dot(a, a, 16, acc, keep=True)
    assert acc == 1 << 22
    assert ops.dot([1, 2, 3], [4, 5, 6], 3, acc=100, keep=False) == 32
    assert ops.dot([1, 2, 3], [4, 5, 6], 3, acc=100, keep=True) == 132
    assert ops.dot([1, 2, 3], [4, 5, 6], 2) == 14
    with pytest.raises(OverflowError):
        ops.dot([127], [127], 1, (1 << 23) - 1, keep=True)


# ---- MATVEC -------------------------------------------------------------------------------------------------------
def test_matvec_hand_case_planes():
    # one row, b = 4, lane 0 weight 3 (0011), lane 1 weight -1 (1111): planes 0..3 = 0b11, 0b11, 0b10, 0b10.
    words = [0b11, 0b11, 0b10, 0b10] + [0] * 4                 # R = 1, G = 2: group 1 all zero
    A = [5, 7] + [0] * 14
    # 3*5 - 7 = 8: plane sums 12, 12<<1, 7<<2, -(7<<3) -> 12 + 24 + 28 - 56
    assert ops.matvec_planes(words, 0, 1, 2, 4, 0, A) == [8]
    assert ops.matvec_planes(words, 0, 1, 2, 4, 1, A) == [4]   # RS(8, 1) = 4
    assert ops.matvec_planes(words, 0, 1, 2, 4, 4, A) == [1]   # RS(8, 4) = (8 + 8) >> 4 = 1


@pytest.mark.parametrize("b", ops.BITS)
def test_matvec_planes_equals_direct(b):
    rng = random.Random(b)
    lo, hi = ops.wrange(b)
    for R, G in ((8, 2), (16, 1), (1, 1), (3, 2)):
        for _ in range(30):
            W = [[rng.randint(lo, hi) for _ in range(G * 8)] for _ in range(R)]
            A = rand_i8(rng, G * 8)
            words = ops.pack_matrix(W, R, G, b)
            for sh in (0, 3, 9):
                assert ops.matvec_planes(words, 0, R, G, b, sh, A) == ops.matvec_direct(W, sh, A)
            assert ops.unpack_matrix(words, R, G, b) == W


@pytest.mark.parametrize("b", ops.BITS)
def test_matvec_extreme_weights(b):
    lo, hi = ops.wrange(b)
    for w in (lo, hi, -1, 0):
        for a in (-128, 127, 0, 1):
            W = [[w] * 16] * 4
            A = [a] * 16
            got = ops.matvec_planes(ops.pack_matrix(W, 4, 2, b), 0, 4, 2, b, 0, A)
            assert got == [ops.sat8(16 * w * a)] * 4
    # the most negative weight everywhere against the most negative activation: 16 * 2^(b-1) * 128 before saturation
    W = [[lo] * 16]
    acc = 16 * lo * -128
    assert acc == 16 * (1 << (b - 1)) * 128
    assert ops.matvec_planes(ops.pack_matrix(W, 1, 2, b), 0, 1, 2, b, 12, [-128] * 16) == [ops.sat8(ops.rs(acc, 12))]


def test_matvec_base_offset():
    W = [[1] * 16]
    words = [0xAA] * 5 + ops.pack_matrix(W, 1, 2, 2)
    assert ops.matvec_planes(words, 5, 1, 2, 2, 0, [1] * 16) == [16]


def test_layout_index_formula():
    for b in ops.BITS:
        for R, G in ((8, 2), (16, 1)):
            W = [[0] * (8 * G) for _ in range(R)]
            r, g, lane, j = R - 1, G - 1, 5, b - 1
            W[r][g * 8 + lane] = -(1 << (b - 1))                 # only the sign bit (plane b-1) is set
            words = ops.pack_matrix(W, R, G, b)
            nonzero = [i for i, w in enumerate(words) if w]
            assert nonzero == [(r * G + g) * b + j] == [ops.word_addr(0, r, g, j, G, b)]
            assert words[nonzero[0]] == 1 << lane
            assert ops.word_addr(100, 2, 1, 1, 2, 4) == 100 + (2 * 2 + 1) * 4 + 1


def test_record_layout():
    rng = random.Random(1)
    for b, n in ((2, 66), (4, 130), (8, 258)):
        assert ops.record_words(b) == n
        lo, hi = ops.wrange(b)
        W1 = [[rng.randint(lo, hi) for _ in range(16)] for _ in range(8)]
        W2 = [[rng.randint(lo, hi) for _ in range(8)] for _ in range(16)]
        rec = ops.pack_expert(W1, W2, 7, 31, b)
        pc = {2: 0, 4: 1, 8: 2}[b]
        assert len(rec) == n and rec[:2] == [7 | pc << 5, 31]
        assert rec[2:2 + 16 * b] == ops.pack_matrix(W1, 8, 2, b)
        assert rec[2 + 16 * b:] == ops.pack_matrix(W2, 16, 1, b)
        assert ops.unpack_expert(rec, b) == ops.unpack_expert(rec) == (W1, W2, 7, 31)
    with pytest.raises(ValueError):
        ops.pack_expert(W1, W2, 32, 0, 8)
    with pytest.raises(ValueError):
        ops.unpack_expert([0] * 257, 8)


def test_router_layout():
    rng = random.Random(2)
    rows = [[rng.randint(-128, 127) for _ in range(16)] for _ in range(8)]
    words = ops.pack_router(rows)
    assert len(words) == ops.ROUTER_WORDS == 128
    assert ops.unpack_router(words) == rows
    # word (r*2 + g)*8 + j
    r, g, j = 5, 1, 3
    for lane in range(8):
        assert (words[(r * 2 + g) * 8 + j] >> lane) & 1 == ((rows[r][g * 8 + lane] & 0xFF) >> j) & 1


def test_expert_forward_matches_direct():
    rng = random.Random(3)
    for b in ops.BITS:
        lo, hi = ops.wrange(b)
        W1 = [[rng.randint(lo, hi) for _ in range(16)] for _ in range(8)]
        W2 = [[rng.randint(lo, hi) for _ in range(8)] for _ in range(16)]
        rec = ops.pack_expert(W1, W2, 5, 4, b)
        x = rand_i8(rng)
        h, s, y = ops.expert_forward(rec, b, x)
        assert h == ops.matvec_direct(W1, 5, x)
        assert s == ops.lut(ops.SILU, h)
        assert y == ops.matvec_direct(W2, 4, s)


# ---- tables -------------------------------------------------------------------------------------------------------
def test_table_hand_values():
    lut, sig = ops.tables()
    silu, exp, rsq = lut
    assert all(len(t) == 64 for t in lut) and len(sig) == 32
    assert silu[32] == 0 and silu[0] == 0 and silu[63] == 124            # 16 * 7.75 / (1 + e^-7.75) = 123.95
    assert exp[32:] == [127] * 32 and exp[0] == 0 and exp[28] == 47      # 127 * e^-1 = 46.72
    assert rsq[0] == rsq[1] == 255 and rsq[4] == 128 and rsq[16] == 64 and rsq[2] == 181 and rsq[63] == 32
    assert sig[0] == 128 and sig[31] == 256 and sig[4] == 187            # 256 / (1 + e^-1) = 187.3


def test_silu_hand_value_exact():
    # silu(1) = 1 / (1 + e^-1) = 0.73106, 16 * 0.73106 = 11.697 -> R = 12
    assert ops.tables()[0][0][36] == 12


def test_table_properties():
    silu, exp, rsq = ops.tables()[0]
    sig = ops.tables()[1]
    assert all(-128 <= v <= 127 for v in silu) and all(0 <= v <= 127 for v in exp) and all(0 <= v <= 255 for v in rsq)
    assert exp == sorted(exp) and sig == sorted(sig) and rsq[1:] == sorted(rsq[1:], reverse=True)
    assert all(0 <= v <= 256 for v in sig)
    for i in range(32):
        ga, gb = ops.gate(i)
        assert ga + gb == 256 and 128 <= ga <= 256 and 0 <= gb <= 128


def test_table_entries_are_not_near_a_rounding_boundary():
    """R(x) = floor(x + 0.5) is computed in binary floating point; no raw value may be close to a .5 boundary."""
    raw = []
    for i in range(64):
        v = (i - 32) / 4
        raw += [16 * (v / (1 + math.exp(-v))), 127 * math.exp(min(0.0, v)), 256 / math.sqrt(max(i, 1))]
    raw += [256 / (1 + math.exp(-i / 4)) for i in range(32)]
    for x in raw:
        frac = x - math.floor(x)
        assert abs(frac - 0.5) > 1e-6, x


def test_lut_indexing():
    assert [ops.lut_idx(0, a) for a in (-128, -125, -4, -1, 0, 3, 4, 127)] == [0, 0, 31, 31, 32, 32, 33, 63]
    assert ops.lut_idx(2, 63) == 63 and ops.lut_idx(2, 0) == 0
    assert ops.lut(ops.SILU, [0, -128, 127]) == [0, 0, 124]
    assert ops.lut(ops.RSQ, [1, 16]) == [255, 64]
    with pytest.raises(ValueError):
        ops.lut(ops.RSQ, [64])
    with pytest.raises(ValueError):
        ops.lut(ops.SILU, [128])


# ---- normalization, top-2, gate -----------------------------------------------------------------------------------
@pytest.mark.parametrize("ms,n,q,m6", [(1, 1, 0, 1), (63, 6, 0, 63), (64, 7, 1, 16), (65, 7, 1, 16), (127, 7, 1, 31),
                                       (128, 8, 1, 32), (255, 8, 1, 63), (256, 9, 2, 16), (16384, 15, 5, 16)])
def test_normalization_index_math(ms, n, q, m6):
    p = ops.norm_params(ms << 4)
    assert (p["ms"], p["n"], p["q"], p["m6"]) == (ms, n, q, m6)
    assert p["r"] == ops.tables()[0][ops.RSQ][m6]


def test_normalization_floor_and_ranges():
    assert ops.norm_params(0)["ms"] == 1 and ops.norm_params(15)["ms"] == 1 and ops.norm_params(16)["ms"] == 1
    for ms in range(1, 16385):
        p = ops.norm_params(ms << 4)
        assert 1 <= p["m6"] <= 63 and (p["n"] <= 6 or 16 <= p["m6"] <= 63)
        assert p["m6"] == ms >> (2 * p["q"]) and p["q"] <= 5


def test_rmsnorm_constant_vector():
    # x = 32 everywhere: ss = 16384, ms = 1024, n = 11, q = 3, m6 = 16, r = 64, xn = RS(32 * 64, 6) = 32
    xn, ss, p = ops.rmsnorm([32] * 16)
    assert (ss, p["ms"], p["n"], p["q"], p["m6"], p["r"]) == (16384, 1024, 11, 3, 16, 64)
    assert xn == [32] * 16


def test_rmsnorm_output_rms_is_about_32():
    rng = random.Random(5)
    for scale_ in (4, 16, 60, 127):
        for _ in range(20):
            x = [rng.randint(-scale_, scale_) for _ in range(16)]
            if sum(v * v for v in x) < 256:
                continue
            xn, _, _ = ops.rmsnorm(x)
            rms = math.sqrt(sum(v * v for v in xn) / 16)
            assert 24 < rms < 40, (x, rms)


def test_top2_tie_rules():
    assert ops.top2([0] * 8) == (0, 1, 0)
    assert ops.top2([5, 9, 9, 3, 9, 0, 0, 0]) == (1, 2, 0)
    assert ops.top2([0, 10, 7, 7, 7, 1, 2, 3]) == (1, 2, 3)
    assert ops.top2([-5, -3, -3, -9, -8, -8, -7, -4]) == (1, 2, 0)
    assert ops.top2([1, 2, 3, 4, 5, 6, 7, 8]) == (7, 6, 1)
    assert ops.top2([127, -128, -128, -128, -128, -128, -128, -128]) == (0, 1, 255)
    assert ops.top2([3, 3, 3, 3, 3, 3, 3, 9]) == (7, 0, 6)


def test_gate_endpoints_and_clamp():
    assert ops.gate(0) == (128, 128)
    assert ops.gate(31) == (256, 0) and ops.gate(255) == (256, 0) and ops.gate(32) == ops.gate(31)
    assert ops.gate(4) == (187, 69)
    assert ops.scale([77], 256, 8) == [77]            # gb = 0 and ga = 256 act as identity / zero


# ---- cache policy -------------------------------------------------------------------------------------------------
def tile0(kind, layer, e):
    """A message to tile 0 (experts 0 and 4 live there): n = l*2 + (e >> 2)."""
    return mc.msg(kind, 0, layer, e)


def test_cache_hand_trace_eviction_order_and_flush():
    sim = mc.CacheSim()
    seq = [("ACT", 0, 0), ("ACT", 0, 4), ("ACT", 0, 0), ("ACT", 1, 0), ("PREFETCH", 0, 0), ("ACT", 1, 4)]
    results = [sim.process(tile0(*s)) for s in seq]
    # n = 0, 1, 0, 2, 0, 3
    assert [r["n"] for r in results] == [0, 1, 0, 2, 0, 3]
    assert [r["result"] for r in results] == ["act_miss", "act_miss", "act_hit", "act_miss", "pf_hit", "act_miss"]
    assert [r["slot"] for r in results] == [0, 1, 0, 1, 0, 1]          # n=2 evicts slot 1 (n=1, LRU); n=3 evicts slot 1 (n=2)
    assert [r.get("evicted") for r in results] == [None, None, None, 1, None, 2]
    c = sim.counters[0]
    assert (c["act_hit"], c["act_miss"], c["pf_load"], c["pf_hit"], c["evictions"], c["acts"]) == (1, 4, 0, 1, 2, 5)
    # CONFIG clears: next load goes to the lowest invalid slot, no eviction; mru reset
    sim.process(mc.msg("CONFIG", 0, arg=0))
    r = sim.process(tile0("ACT", 1, 4))
    assert (r["result"], r["slot"], r.get("evicted")) == ("act_miss", 0, None)
    assert sim.counters[0]["configs"] == 1
    r = sim.process(tile0("PREFETCH", 0, 4))
    assert (r["result"], r["slot"], r.get("evicted")) == ("pf_load", 1, None)      # PREFETCH loads into the invalid slot
    r = sim.process(tile0("PREFETCH", 0, 0))                                    # both valid: LRU is slot 0 (n=3)
    assert (r["result"], r["slot"], r["evicted"]) == ("pf_load", 0, 3)
    assert sim.counters[0]["pf_load"] == 2 and sim.counters[0]["evictions"] == 3


def test_cache_slow_memory_accounting():
    sim = mc.CacheSim(alloc=4)
    sim.process(mc.msg("CONFIG", 0, arg=0))
    sim.process(mc.msg("EMBED", 0, arg=3))
    r = sim.process(tile0("ACT", 1, 4))
    c = sim.counters[0]
    assert r["sm_addr"] == 3 * 130 and r["sm_words"] == 130
    assert sim.trace[0][0]["sm_addr"] == 0x0FFC and sim.trace[0][0]["sm_words"] == 4
    assert c["words_read"] == c["sm_words"] == 4 + 16 + 130
    assert (c["words_index"], c["words_embed"], c["words_records"]) == (4, 16, 130)
    assert c["sm_transactions"] == 3 and c["sm_cycles"] == (25 + 8 * 4) + (25 + 8 * 16) + (25 + 8 * 130)
    assert sim.trace[0][1]["sm_addr"] == 0x1000 + 16 * 3
    assert c["rx_bytes"] == 2 + 2 + 19 and c["tx_bytes"] == 1 + 18 + 19
    assert c["rx_msgs"] == {"CONFIG": 1, "EMBED": 1, "ACT": 1}
    assert c["tx_msgs"] == {"ACK": 1, "ROW": 1, "RES": 1}


def test_cache_default_precision_is_8_without_config_words():
    sim = mc.CacheSim()
    sim.process(tile0("ACT", 0, 0))
    assert sim.counters[0]["sm_words"] == 258


class MruBitCache:
    """An independent transcription of note 4.4: valid bits, tags and one mru bit."""

    def __init__(self):
        self.valid, self.tag, self.mru = [False, False], [0, 0], 0

    def access(self, n):
        for s in (0, 1):
            if self.valid[s] and self.tag[s] == n:
                self.mru = s
                return True, s, None
        victim = 0 if not self.valid[0] else 1 if not self.valid[1] else 1 - self.mru
        evicted = self.tag[victim] if self.valid[victim] else None
        self.valid[victim], self.tag[victim], self.mru = True, n, victim
        return False, victim, evicted


def test_two_slot_cache_equals_mru_bit_implementation():
    rng = random.Random(11)
    for _ in range(50):
        a, b = mc.TileCache(2), MruBitCache()
        for _ in range(200):
            if rng.random() < 0.02:
                a.config()
                b.valid, b.mru = [False, False], 0
                continue
            n = rng.randrange(4)
            assert a.lookup(n) == b.access(n)


def test_larger_cache_is_lru():
    c = mc.TileCache(3)
    for n in (0, 1, 2):
        assert c.lookup(n)[0] is False
    assert c.lookup(0) == (True, 0, None)
    assert c.lookup(3) == (False, 1, 1)               # 1 is least recently used
    assert c.lookup(4) == (False, 2, 2)
    assert c.lookup(0)[0] is True


def route_msgs(routes, **kw):
    return mc.protocol_messages(routes, **kw)


def kinds(msgs):
    return [(m.kind, m.tile, m.layer, m.expert) for m in msgs]


def test_prefetch_rules_hand_trace():
    ctl = mc.Control()
    assert [(m.kind, m.tile) for m in ctl.start(8)] == [("CONFIG", t) for t in range(4)]
    # first token, layer 0: nothing remembered for layer 1: no PREFETCH
    assert kinds(ctl.route(0, 1, 2)) == [("ACT", 1, 0, 1), ("ACT", 2, 0, 2)]
    # layer 1 (3, 6): layer 0 remembered (1, 2): PREFETCH to both owners, also tile 2 that just got an ACT; a first
    assert kinds(ctl.route(1, 3, 6)) == [("ACT", 3, 1, 3), ("ACT", 2, 1, 6), ("PREFETCH", 1, 0, 1), ("PREFETCH", 2, 0, 2)]
    # next token layer 0 (7, 0): layer 1 remembered (3, 6)
    assert kinds(ctl.route(0, 7, 0)) == [("ACT", 3, 0, 7), ("ACT", 0, 0, 0), ("PREFETCH", 3, 1, 3), ("PREFETCH", 2, 1, 6)]
    # last[0] is updated at the decision: layer 1 now predicts layer 0 = (7, 0)
    assert kinds(ctl.route(1, 5, 4)) == [("ACT", 1, 1, 5), ("ACT", 0, 1, 4), ("PREFETCH", 3, 0, 7), ("PREFETCH", 0, 0, 0)]
    # both picks on one tile: that tile gets two ACTs; start() forgets the prediction
    ctl.start(8)
    assert [(m.kind, m.tile) for m in ctl.route(0, 0, 4)] == [("ACT", 0), ("ACT", 0)]
    ctl.start(4)
    assert ctl.last == [None, None]
    # exploration option: the first version of the rule skipped the tiles that just got an ACT
    ex = mc.Control(skip_busy=True)
    ex.route(0, 1, 2)
    assert kinds(ex.route(1, 3, 6)) == [("ACT", 3, 1, 3), ("ACT", 2, 1, 6), ("PREFETCH", 1, 0, 1)]


def test_prefetch_follows_the_act_on_the_same_tile():
    """Per tile the order is ACT(s) of layer l, then PREFETCH last[l'].a, then last[l'].bb (note 4.4)."""
    routes = [[(0, 1), (4, 1)], [(0, 1), (4, 1)]]
    msgs = route_msgs(routes)
    per_tile = [[(m.kind, m.layer, m.expert) for m in msgs if m.tile == t and m.kind in ("ACT", "PREFETCH")] for t in range(4)]
    assert per_tile[0][:3] == [("ACT", 0, 0), ("ACT", 1, 4), ("PREFETCH", 0, 0)]


def test_prefetch_disabled_sends_none():
    msgs = route_msgs([[(1, 2), (3, 6)]] * 4, prefetch=False)
    assert "PREFETCH" not in {m.kind for m in msgs}
    assert "PREFETCH" in {m.kind for m in route_msgs([[(1, 2), (3, 6)]] * 4)}
    m = model(1, 8, "uniform")
    assert not any(x.kind == "PREFETCH" for x in m.run(mm.gen_tokens(1, 4), prefetch=False)["messages"])
    assert any(x.kind == "PREFETCH" for x in m.run(mm.gen_tokens(1, 4))["messages"])
    assert not any(x.kind == "PREFETCH" for x in mm.Model(1, 8, "uniform", prefetch=False).run(mm.gen_tokens(1, 4))["messages"])


def test_message_sizes():
    assert mc.NBYTES == {"ACT": 19, "PREFETCH": 3, "CONFIG": 2, "RES": 19, "EMBED": 2, "ROW": 18, "ACK": 1}
    assert mc.TYPE == {"ACT": 1, "PREFETCH": 2, "CONFIG": 3, "RES": 4, "EMBED": 5, "ROW": 6, "ACK": 7}


def test_prefetch_loads_and_the_skip_rule_never_does():
    """Finding of the first version (docs/moe-tile.md 2.1): if PREFETCH skips the tiles that just got an ACT, every
    PREFETCH finds its record resident (pf_load 0, no gain). Sending to every owner (the note's rule) loads."""
    for dist in ("uniform", "zipf:1.0", "zipf:3.0"):
        routes = mc.synthetic_routes(400, dist, 3)
        skip = mc.simulate_routes(routes, 8, True, skip_busy=True).totals()
        base = mc.simulate_routes(routes, 8, False).totals()
        assert skip["pf_load"] == 0 and (skip["act_hit"], skip["sm_words"]) == (base["act_hit"], base["sm_words"])
        full = mc.simulate_routes(routes, 8, True).totals()
        assert full["pf_load"] > 0 and full["pf_hit"] > 0
        assert full["act_hit"] != base["act_hit"]


# ---- synthetic traces ---------------------------------------------------------------------------------------------
def test_synthetic_routes_valid_and_reproducible():
    for dist in ("uniform", "zipf:0.5", ("zipf", 2.0)):
        routes = mc.synthetic_routes(300, dist, 4)
        assert routes == mc.synthetic_routes(300, dist, 4) and routes != mc.synthetic_routes(300, dist, 5)
        assert len(routes) == 300 and all(len(r) == 2 for r in routes)
        assert all(0 <= a < 8 and 0 <= b < 8 and a != b for r in routes for a, b in r)
    assert mc.synthetic_routes(10, "zipf:0", 1) == mc.synthetic_routes(10, "uniform", 1)
    with pytest.raises(ValueError):
        mc.synthetic_routes(1, "pareto:1")


def test_synthetic_distributions_have_the_right_shape():
    def hist(dist):
        h = [0] * 8
        for r in mc.synthetic_routes(4000, dist, 2):
            for a, b in r[:1]:
                h[a] += 1
        return h
    u, z = hist("uniform"), hist("zipf:2.0")
    assert max(u) < 1.3 * 500 and min(u) > 0.7 * 500
    assert z[0] > 0.5 * sum(z) and z[0] > z[1] > z[7]


def test_hit_rate_rises_with_skew_and_slots():
    rows = mc.hit_rate_table(skews=(0.0, 1.0, 3.0), slots_list=(2, 4), ntokens=600, seed=1)
    by = {(r["zipf_s"], r["slots"]): r for r in rows}
    assert by[(0.0, 2)]["hit_no_prefetch"] < by[(1.0, 2)]["hit_no_prefetch"] < by[(3.0, 2)]["hit_no_prefetch"]
    for s in (0.0, 1.0, 3.0):
        assert by[(s, 4)]["hit_no_prefetch"] > by[(s, 2)]["hit_no_prefetch"]
        assert by[(s, 4)]["hit_no_prefetch"] > 0.98          # 4 records per tile and 4 slots: only first-use misses


def test_all_slots_means_only_compulsory_misses():
    routes = mc.synthetic_routes(500, "uniform", 8)
    t = mc.simulate_routes(routes, 8, True, slots=4).totals()
    assert t["evictions"] == 0 and t["act_miss"] <= 16


# ---- the whole model ----------------------------------------------------------------------------------------------
def reference_token(m, token):
    """Note 4.2 written once more with direct integer weights (no planes, no packed record)."""
    x = list(m.embed[token])
    recs = []
    for l in range(2):
        ss = sum(v * v for v in x)
        ms = max(ss >> 4, 1)
        n = ms.bit_length()
        q = max(0, (n - 5) >> 1)
        r = min(255, math.floor(256 / math.sqrt(max(ms >> (2 * q), 1)) + 0.5))
        xn = [max(-128, min(127, (v * r + (1 << (2 + q))) >> (3 + q))) for v in x]
        logits = [max(-128, min(127, (sum(w * a for w, a in zip(row, xn)) + 256) >> 9)) for row in m.router_rows[l]]
        order = sorted(range(8), key=lambda i: (-logits[i], i))
        a, bb = order[0], order[1]
        dlt = logits[a] - logits[bb]
        ga = math.floor(256 / (1 + math.exp(-min(dlt, 31) / 4)) + 0.5)
        gb = 256 - ga

        def expert(e):
            ex = m.experts[l][e]
            h = [max(-128, min(127, (sum(w * v for w, v in zip(row, xn)) + (1 << ex.sh1 >> 1)) >> ex.sh1)) for row in ex.W1]
            s = []
            for hv in h:
                v = (hv >> 2) + 32
                vv = (v - 32) / 4
                s.append(max(-128, min(127, math.floor(16 * (vv / (1 + math.exp(-vv))) + 0.5))))
            return [max(-128, min(127, (sum(w * v for w, v in zip(row, s)) + (1 << ex.sh2 >> 1)) >> ex.sh2)) for row in ex.W2]
        ya, yb = expert(a), expert(bb)
        o = [max(-128, min(127, ((u * ga + 128) >> 8) + ((w * gb + 128) >> 8))) for u, w in zip(ya, yb)]
        x = [max(-128, min(127, u + w)) for u, w in zip(x, o)]
        recs.append((a, bb, ga, x))
    return recs


@pytest.mark.parametrize("bits", ops.BITS)
@pytest.mark.parametrize("pattern", mm.PATTERNS)
def test_run_token_matches_direct_reference(bits, pattern):
    m = model(2, bits, pattern)
    for token in range(16):
        res = m.run_token(token)
        ref = reference_token(m, token)
        assert [(r["a"], r["bb"], r["ga"], r["x"]) for r in res["layers"]] == ref
        assert res["x"] == ref[-1][3]
        for r in res["layers"]:
            assert r["ga"] + r["gb"] == 256 and r["a"] != r["bb"]
            assert all(-128 <= v <= 127 for k in ("xn", "logits", "ya", "yb", "x") for v in r[k])


def test_model_is_deterministic_and_seeded():
    a, b = mm.Model(5, 4, "skewed"), mm.Model(5, 4, "skewed")
    toks = mm.gen_tokens(5, 6)
    assert [a.run_token(t)["x"] for t in toks] == [b.run_token(t)["x"] for t in toks]
    assert a.router_image() == b.router_image() and a.slow_image(0) == b.slow_image(0)
    c = mm.Model(6, 4, "skewed")
    assert c.router_image() != a.router_image() and c.embed != a.embed
    assert [c.run_token(t)["x"] for t in toks] != [a.run_token(t)["x"] for t in toks]
    assert mm.gen_tokens(5, 6) == mm.gen_tokens(5, 20)[:6] and mm.gen_tokens(5, 6) != mm.gen_tokens(6, 6)


def test_patterns_share_everything_but_the_router():
    u, s = model(1, 8, "uniform"), model(1, 8, "skewed")
    assert u.embed == s.embed and u.experts == s.experts
    assert u.router_image() != s.router_image()
    diff = [(l, e) for l in range(2) for e in range(8) if u.router_rows[l][e] != s.router_rows[l][e]]
    assert sorted(diff) == sorted((l, e) for l in range(2) for e in mm.hot_experts(1, l))


def test_router_uniform_rows_are_zero_sum_and_int8():
    for seed in (1, 2, 3):
        for l in range(2):
            for row in mm.gen_router(seed, "uniform", l):
                assert sum(row) == 0 and all(-128 <= v <= 127 for v in row)
    with pytest.raises(ValueError):
        mm.gen_router(1, "flat", 0)


def test_weight_ranges_and_distributions():
    for b in ops.BITS:
        lo, hi = ops.wrange(b)
        m = model(1, b)
        ws = [w for l in range(2) for e in range(8) for W in (m.experts[l][e].W1, m.experts[l][e].W2) for row in W for w in row]
        assert min(ws) >= lo and max(ws) <= hi and len(ws) == 16 * 256
        assert 0.7 * 2 ** (b - 3) < statistics.pstdev(ws) < 1.3 * 2 ** (b - 3)
        if b == 2:
            assert set(ws) == {-2, -1, 0, 1}
    emb = [v for row in model().embed for v in row]
    assert min(emb) >= -128 and max(emb) <= 127 and 25 < statistics.pstdev(emb) < 40 and statistics.mean(emb) > 10
    rw = [v for l in range(2) for row in mm.gen_router(1, "uniform", l) for v in row]
    assert 25 < statistics.pstdev(rw) < 40


@pytest.mark.parametrize("bits", ops.BITS)
def test_calibrated_shifts_are_minimal_and_below_two_percent(bits):
    cal = mm.calibration_inputs(1)
    assert len(cal) == mm.CAL_N and all(len(v) == 16 for v in cal)
    assert 28 < math.sqrt(sum(v * v for x in cal for v in x) / (16 * len(cal))) < 36
    m = model(1, bits)
    for l in range(2):
        for e in range(8):
            ex = m.experts[l][e]
            assert ex.words[:2] == [ex.sh1 | {2: 0, 4: 1, 8: 2}[bits] << 5, ex.sh2] and ex.sh1 < 32 and ex.sh2 < 32
            acc1 = [sum(w * x for w, x in zip(row, xv)) for xv in cal for row in ex.W1]
            sat = lambda accs, sh: sum(1 for a in accs if not -128 <= ops.rs(a, sh) <= 127)
            assert sat(acc1, ex.sh1) * 50 < len(acc1)
            assert ex.sh1 == 0 or sat(acc1, ex.sh1 - 1) * 50 >= len(acc1)
            acc2 = []
            for xv in cal:
                s = ops.lut(ops.SILU, [ops.requant(sum(w * x for w, x in zip(row, xv)), ex.sh1) for row in ex.W1])
                acc2 += [sum(w * v for w, v in zip(row, s)) for row in ex.W2]
            assert sat(acc2, ex.sh2) * 50 < len(acc2)
            assert ex.sh2 == 0 or sat(acc2, ex.sh2 - 1) * 50 >= len(acc2)


def test_calibrate_shift_hand_cases():
    assert mm.calibrate_shift([0] * 100) == 0
    assert mm.calibrate_shift([1000] * 100) == 3                  # 1000 >> 3 = 125 fits, >> 2 = 250 does not
    accs = [1000] * 1 + [0] * 99                                   # 1 % saturate: allowed at shift 0
    assert mm.calibrate_shift(accs) == 0
    accs = [1000] * 2 + [0] * 98                                   # 2 % is not "fewer than 2 %"
    assert mm.calibrate_shift(accs) == 3


def usage(seed, bits, pattern, ntokens=128):
    return mm.usage_histogram(model(seed, bits, pattern), mm.gen_tokens(seed, ntokens))


def test_skewed_is_clearly_skewed_and_uniform_is_not():
    for seed in (1, 2, 3):
        for l in range(2):
            sk = usage(seed, 8, "skewed")[l]
            un = usage(seed, 8, "uniform")[l]
            assert sum(sk) == sum(un) == 2 * 128
            assert mm.top2_share(sk) >= 0.55
            assert mm.top2_share(un) <= 0.55 and mm.top2_share(sk) > mm.top2_share(un) + 0.15
            assert max(un) < 0.34 * sum(un) and sum(1 for c in un if c) >= 5
            hot = mm.hot_experts(seed, l)
            assert sum(sk[e] for e in hot) >= 0.5 * sum(sk)


# ---- files for the testbenches ------------------------------------------------------------------------------------
def test_slow_images():
    for b in ops.BITS:
        m = model(1, b)
        rw = ops.record_words(b)
        for t in range(4):
            img = m.slow_image(t)
            assert len(img) == (0x1100 if t == 0 else 0x1000) and all(0 <= v < 256 for v in img)
            for n in range(4):
                l, e = n // 2, t + 4 * (n % 2)
                assert img[n * rw:(n + 1) * rw] == m.record(l, e) and ops.tag_of(l, e) == n
            assert not any(img[4 * rw:0x0FFC])
            assert img[0x0FFC:0x1000] == [{2: 0, 4: 1, 8: 2}[b]] * 4
        t0 = m.slow_image(0)
        for v in range(16):
            assert [(x + 128) % 256 - 128 for x in t0[0x1000 + 16 * v:0x1010 + 16 * v]] == m.embed[v]


def test_generated_files_equal_committed():
    files = mm.generate(1, 8)
    assert {p.name for p in DATA.iterdir()} == set(files), "run: uv run python chip/examples/moe_tile/model/moe_model.py gen --seed 1 --out chip/examples/moe_tile/data"
    for name, text in files.items():
        assert (DATA / name).read_text() == text, name
    assert sum(len(t) for t in files.values()) < 600_000


def test_generated_rom_equals_committed():
    assert ROM.read_text() == mm.rom_verilog(), "run: uv run python chip/examples/moe_tile/model/moe_model.py rom"


def test_rom_structure_and_contents():
    text = ROM.read_text()
    lut, sig = ops.tables()
    want = {"moe_rom_silu": (6, 8, lut[0]), "moe_rom_exp": (6, 8, lut[1]), "moe_rom_rsq": (6, 8, lut[2]),
            "moe_rom_sig": (5, 9, sig)}
    mods = re.findall(r"module (\w+) \(input \[(\d+):0\] idx, output reg \[(\d+):0\] q\);(.*?)endmodule", text, re.S)
    assert {m[0] for m in mods} == set(want)
    for name, ib, qb, body in mods:
        idx_bits, width, values = want[name]
        assert (int(ib) + 1, int(qb) + 1) == (idx_bits, width)
        assert "always @*" in body and re.search(r"default: q = \d+'h[0-9a-f]+;", body)
        entries = re.findall(rf"{idx_bits}'d(\d+): q = {width}'h([0-9a-f]+);", body)
        assert [int(i) for i, _ in entries] == list(range(len(values)))
        got = [int(v, 16) for _, v in entries]
        assert got == [v & ((1 << width) - 1) for v in values]


def test_data_file_formats():
    for p in DATA.glob("*.hex"):
        lines = p.read_text().split("\n")
        assert lines[-1] == "" and all(re.fullmatch(r"[0-9a-f]{2,3}", ln) for ln in lines[:-1]), p.name
    for b in ops.BITS:
        assert len((DATA / f"slow_b{b}_t0.hex").read_text().split()) == 0x1100
        assert len((DATA / f"slow_b{b}_t1.hex").read_text().split()) == 0x1000
        for pat in mm.PATTERNS:
            assert len((DATA / f"expect_b{b}_{pat}.hex").read_text().split()) == 16 * 8
    assert len((DATA / "router_uniform.hex").read_text().split()) == 256
    assert len((DATA / "tokens.hex").read_text().split()) == 8


def test_expected_outputs_match_model_run():
    toks = mm.gen_tokens(1, 8)
    for b in ops.BITS:
        for pat in mm.PATTERNS:
            m = model(1, b, pat)
            run = m.run(toks)
            want = [v & 0xFF for r in run["tokens"] for v in r["x"]]
            assert [int(x, 16) for x in (DATA / f"expect_b{b}_{pat}.hex").read_text().split()] == want
            # the message trace and the cache simulator agree with the control die's sends
            assert [(mm_.kind, mm_.tile) for mm_ in run["messages"][:4]] == [("CONFIG", t) for t in range(4)]
            c = run["cache"]
            total_acts = sum(x["acts"] for x in c.counters)
            assert total_acts == 2 * 2 * len(toks)
            for pf in (0, 1):
                cj = json.loads((DATA / f"cache_b{b}_{pat}_pf{pf}.json").read_text())
                tj = json.loads((DATA / f"trace_b{b}_{pat}_pf{pf}.json").read_text())
                other = m.run(toks, prefetch=bool(pf))
                assert cj["pf_en"] == tj["pf_en"] == pf and cj["totals"] == other["cache"].totals()
                assert tj["messages"] == [x.as_dict() for x in other["messages"]]
                assert (any(x["kind"] == "PREFETCH" for x in tj["messages"])) == bool(pf)
                assert [r["x"] for r in other["tokens"]] == [r["x"] for r in run["tokens"]]
            assert sum(x["embeds"] for x in c.counters) == len(toks) and c.counters[0]["embeds"] == len(toks)
            for x in c.counters:
                assert x["act_hit"] + x["act_miss"] == x["acts"]
                assert x["pf_load"] + x["pf_hit"] == x["rx_msgs"].get("PREFETCH", 0)
                assert x["evictions"] <= x["act_miss"] + x["pf_load"]


# ---- width of the compute unit (note 3.5): P lanes, G = ceil(VL / P) groups per row, layout unchanged ----

@pytest.mark.parametrize("lanes", (8, 16, 32, 128))
@pytest.mark.parametrize("G", (1, 2, 3))
@pytest.mark.parametrize("b", ops.BITS)
def test_planes_equal_direct_product_for_any_lane_count(lanes, G, b):
    rng = random.Random(lanes * 100 + G * 10 + b)
    lo, hi = ops.wrange(b)
    vl = min(G * lanes, 128)                         # the vector length the unit serves; the last group may be partial
    for R in (1, 3):
        for _ in range(4):
            W = [[rng.randint(lo, hi) for _ in range(vl)] for _ in range(R)]
            A = rand_i8(rng, vl)
            words = ops.pack_matrix(W, R, G, b, lanes=lanes)
            assert len(words) == R * G * b
            for sh in (0, 5, 12):
                assert ops.matvec_planes(words, 0, R, G, b, sh, A, lanes=lanes) == ops.matvec_direct(W, sh, A)
            full = ops.unpack_matrix(words, R, G, b, lanes=lanes)
            assert [row[:vl] for row in full] == W and all(not any(row[vl:]) for row in full)


@pytest.mark.parametrize("lanes", (8, 32, 128))
def test_extreme_weights_at_any_lane_count(lanes):
    b = 8
    vl = min(2 * lanes, 128)
    G = -(-vl // lanes)
    for w in (-128, 127):
        for a in (-128, 127):
            W = [[w] * vl]
            words = ops.pack_matrix(W, 1, G, b, lanes=lanes)
            assert ops.matvec_planes(words, 0, 1, G, b, 0, [a] * vl, lanes=lanes) == [ops.sat8(vl * w * a)]


@pytest.mark.parametrize("lanes", (8, 16, 32, 128))
def test_layout_index_formula_at_any_lane_count(lanes):
    for b in ops.BITS:
        for R, G in ((4, 1), (4, 3)):
            W = [[0] * (G * lanes) for _ in range(R)]
            r, g, lane, j = R - 1, G - 1, lanes - 3, b - 1
            W[r][g * lanes + lane] = -(1 << (b - 1))                 # only the sign bit is set
            words = ops.pack_matrix(W, R, G, b, lanes=lanes)
            nonzero = [i for i, w in enumerate(words) if w]
            assert nonzero == [(r * G + g) * b + j] == [ops.word_addr(0, r, g, j, G, b)]
            assert words[nonzero[0]] == 1 << lane


def test_default_lane_count_is_unchanged():
    rng = random.Random(3)
    W = [[rng.randint(-8, 7) for _ in range(16)] for _ in range(4)]
    assert ops.pack_matrix(W, 4, 2, 4) == ops.pack_matrix(W, 4, 2, 4, lanes=8)
    assert ops.unpack_matrix(ops.pack_matrix(W, 4, 2, 4), 4, 2, 4) == W


def test_accumulator_width_formula():
    assert [ops.acc_width(v) for v in (1, 16, 64, 128)] == [24] * 4
    assert ops.acc_width(129) == 24 and ops.acc_width(255) == 24 and ops.acc_width(256) == 25
    for vl in (16, 128, 256, 1024):
        w = ops.acc_width(vl)
        top = max(256, 2 * vl) * (1 << 14)           # the longest chain of -128 * -128, or a row of VL products plus rounding
        assert top < (1 << (w - 1))                  # fits in w bits signed
        assert top >= (1 << (w - 2))                 # and one bit less would not
