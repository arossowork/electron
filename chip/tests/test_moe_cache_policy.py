"""Replacement policies of the moe-tile tile cache (docs/moe-tile.md 4.4, decision B): hand-written traces for lru, lfu,
lfu_age and perlayer, an independent reference on random traces, the policy parameter through the simulator and the
model, and the policy-report machinery (all fast)."""

import random
import sys

import pytest
from conftest import EXAMPLES

sys.path.insert(0, str(EXAMPLES / "moe_tile" / "model"))

import moe_cache as mc  # noqa: E402
import moe_model as mm  # noqa: E402


def run(cache, seq):
    """seq: list of ('A'|'P', n). Returns [(hit, slot, evicted)] of every lookup."""
    return [cache.lookup(n, act=(k == "A")) for k, n in seq]


def A(*ns):
    return [("A", n) for n in ns]


def P(*ns):
    return [("P", n) for n in ns]


# ---- lru is the default and unchanged -----------------------------------------------------------------------------
def test_lru_is_the_default_everywhere():
    assert mc.TileCache().policy == "lru" and mc.CacheSim().policy == "lru"
    routes = mc.synthetic_routes(200, "zipf:1.0", 2)
    a = mc.simulate_routes(routes, 8, True).summary()
    b = mc.simulate_routes(routes, 8, True, policy="lru").summary()
    assert a == b
    m = mm.Model(1, 4, "uniform")
    toks = mm.gen_tokens(1, 12)
    assert m.run(toks)["cache"].summary() == m.run(toks, policy="lru")["cache"].summary()


def test_lru_lookup_ignores_the_act_flag():
    c1, c2 = mc.TileCache(2), mc.TileCache(2)
    seq = A(0, 1, 0, 2, 3) + P(0, 3, 1)
    assert run(c1, seq) == [c2.lookup(n, act=True) for _, n in seq]
    assert c1.count == {}                       # lru keeps no counters


def test_unknown_policy_and_perlayer_slot_rule():
    with pytest.raises(ValueError):
        mc.TileCache(2, "mru")
    with pytest.raises(ValueError):
        mc.TileCache(3, "perlayer")             # 3 slots, 2 layers
    with pytest.raises(ValueError):
        mc.CacheSim(slots=3, policy="perlayer")
    mc.TileCache(2, "perlayer")
    mc.TileCache(4, "perlayer")
    mc.TileCache(3, "perlayer", layers=3, per_layer=1)
    assert mc.POLICIES == ("lru", "lfu", "lfu_age", "perlayer")


# ---- lfu ----------------------------------------------------------------------------------------------------------
def test_lfu_evicts_the_least_used_where_lru_evicts_the_least_recent():
    seq = A(0, 0, 0, 1, 2)
    lfu, lru = mc.TileCache(2, "lfu"), mc.TileCache(2, "lru")
    assert run(lfu, seq)[-1] == (False, 1, 1)   # counters 0:3, 1:1 -> evicts n=1 from slot 1
    assert run(lru, seq)[-1] == (False, 0, 0)   # n=0 is the least recently used
    assert lfu.count == {0: 3, 1: 1, 2: 1}


def test_lfu_tie_goes_to_the_least_recently_used():
    c = mc.TileCache(2, "lfu")
    r = run(c, A(0, 1, 2))                      # counters 0:1, 1:1: tied, n=0 is older
    assert r[-1] == (False, 0, 0)
    c = mc.TileCache(2, "lfu")
    r = run(c, A(0, 1, 0, 1, 2))                # 0:2, 1:2 tied; n=0 touched before n=1 -> evict n=0
    assert r[-1] == (False, 0, 0)
    c = mc.TileCache(2, "lfu")
    r = run(c, A(0, 1, 1, 0, 2))                # 0:2, 1:2 tied; n=1 touched before n=0 -> evict n=1
    assert r[-1] == (False, 1, 1)


def test_lfu_invalid_slot_first_whatever_the_counters():
    c = mc.TileCache(2, "lfu")
    r = run(c, A(0, 0, 0, 0) + A(1))
    assert r[-1] == (False, 1, None)            # lowest invalid slot, nothing evicted
    c = mc.TileCache(4, "lfu")
    assert [x[1] for x in run(c, A(3, 3, 1, 0, 2))] == [0, 0, 1, 2, 3]


def test_lfu_prefetch_is_not_counted_but_is_a_recency_touch():
    c = mc.TileCache(2, "lfu")
    run(c, A(0, 1) + P(1, 1, 1))
    assert c.count == {0: 1, 1: 1}              # prefetch hits do not count
    assert c.lookup(2) == (False, 0, 0)         # tie 1:1, 0:1; PREFETCH touched n=1, so n=0 is the least recently used
    c = mc.TileCache(2, "lfu")
    run(c, P(5, 6))
    assert c.count == {}                        # prefetch loads do not count either
    c = mc.TileCache(2, "lfu")
    run(c, A(0, 0, 0, 1))
    assert c.lookup(2, act=False) == (False, 1, 1)   # a PREFETCH picks its victim with the policy too (n=1: count 1)
    assert c.count == {0: 3, 1: 1}                   # and counts nothing


def test_lfu_counters_survive_eviction():
    c = mc.TileCache(2, "lfu")
    r = run(c, A(3, 0, 1))
    assert r[-1] == (False, 0, 3) and c.count == {3: 1, 0: 1, 1: 1}      # tie 3:1 0:1 -> LRU n=3 goes
    r = run(c, A(3))
    assert c.count[3] == 2                                                # kept while not resident, counted on the miss
    assert r[-1][2] in (0, 1)
    c.config()
    assert c.count == {}


def test_lfu_counter_saturates_at_255():
    c = mc.TileCache(2, "lfu")
    run(c, A(*([0] * 300)))
    assert c.count[0] == 255
    run(c, A(1))
    assert c.count == {0: 255, 1: 1}            # no ageing in lfu
    run(c, A(*([1] * 400)))
    assert c.count == {0: 255, 1: 255}
    # two saturated counters tie: the least recently used goes
    assert c.lookup(2) == (False, 0, 0)


# ---- lfu_age ------------------------------------------------------------------------------------------------------
def test_lfu_age_halves_everything_before_the_increment_that_passes_255():
    c = mc.TileCache(2, "lfu_age")
    run(c, A(*([0] * 255)) + A(1, 1, 1))
    assert c.count == {0: 255, 1: 3}
    run(c, A(0))                                # would pass 255: halve all (floor), then add 1
    assert c.count == {0: 128, 1: 1}
    run(c, A(*([0] * 127)))                     # up to 255 again
    assert c.count[0] == 255 and c.count[1] == 1
    run(c, A(1))
    assert c.count == {0: 255, 1: 2}
    run(c, A(0))
    assert c.count == {0: 128, 1: 1}


def test_lfu_age_counts_of_non_resident_records_are_halved_too():
    c = mc.TileCache(2, "lfu_age")
    run(c, A(*([5] * 255), 6, 7))               # n=7 evicts n=6 (count 1 against 255)
    assert c.count == {5: 255, 6: 1, 7: 1} and 6 not in c.tag
    run(c, A(5))
    assert c.count == {5: 128, 6: 0, 7: 0}      # 1 >> 1 = 0 (floor)


def test_lfu_age_changes_the_victim_after_ageing():
    lfu, age = mc.TileCache(2, "lfu"), mc.TileCache(2, "lfu_age")
    seq = A(*([0] * 255)) + A(1, 1) + A(0) + A(*([1] * 130)) + A(2)
    # lfu: 0 stays at 255, 1 reaches 132 -> evicts n=1. lfu_age: 0 halved to 128 at the 256th use, 1 at 132 -> evicts n=0.
    assert run(lfu, seq)[-1] == (False, 1, 1)
    assert run(age, seq)[-1] == (False, 0, 0)


# ---- perlayer -----------------------------------------------------------------------------------------------------
def test_perlayer_two_slots_one_slot_per_layer():
    c = mc.TileCache(2, "perlayer")             # slot 0 serves layer 0 (n=0,1), slot 1 layer 1 (n=2,3)
    assert run(c, A(0, 1)) == [(False, 0, None), (False, 0, 0)]       # lru would have used slot 1 for n=1
    assert run(c, A(2, 3)) == [(False, 1, None), (False, 1, 2)]
    assert run(c, A(0))[-1] == (False, 0, 1) and run(c, A(3))[-1][0] is True
    lru = mc.TileCache(2, "lru")
    assert run(lru, A(0, 1, 0))[-1][0] is True


def test_perlayer_four_slots_partitions_and_lru_inside():
    c = mc.TileCache(4, "perlayer", layers=2, per_layer=3)    # slots 0,1 serve layer 0 (n 0..2), slots 2,3 layer 1 (n 3..5)
    r = run(c, A(3, 4, 0, 1))
    assert [x[1] for x in r] == [2, 3, 0, 1]                  # the lowest invalid slot of the partition
    assert run(c, A(2))[-1] == (False, 0, 0)                  # layer 0: LRU of slots 0,1 is slot 0 (n=0), not the older n=3
    assert run(c, A(5))[-1] == (False, 2, 3)                  # layer 1: LRU of slots 2,3 is slot 2 (n=3)
    assert run(c, A(1, 4))[0][0] is True
    assert run(c, A(0))[-1] == (False, 0, 2)                  # layer 0 again: LRU of slots 0,1 is slot 0 (n=2)


def test_perlayer_prefetch_uses_the_partition_too():
    c = mc.TileCache(2, "perlayer")
    run(c, A(0, 2))
    assert c.lookup(1, act=False) == (False, 0, 0)            # layer 0 has one slot
    assert c.lookup(2, act=False) == (True, 1, None)


# ---- config -------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("policy", mc.POLICIES)
def test_config_clears_counters_validity_and_recency(policy):
    c = mc.TileCache(2, policy)
    run(c, A(0, 0, 0, 0, 0, 2))
    c.config()
    assert c.count == {} and c.tag == [None, None]
    assert [x[1:] for x in run(c, A(0, 2))] == [(0, None), (1, None)]     # invalid slots first, lowest number first
    # counters and recency start again: n=0 (layer 0) and n=2 (layer 1) have equal counters, n=0 is the older
    assert run(c, A(1))[-1] == (False, 0, 0)


def test_config_through_the_simulator_resets_the_counters():
    sim = mc.CacheSim(slots=2, policy="lfu")
    for _ in range(5):
        sim.process(mc.msg("ACT", 0, 0, 0))                    # n=0, count 5
    sim.process(mc.msg("ACT", 0, 0, 4))                        # n=1
    sim.process(mc.msg("CONFIG", 0, arg=8))
    assert sim.cache[0].count == {}
    r = [sim.process(mc.msg("ACT", 0, 1, e)) for e in (0, 4)]  # n=2, 3 into slots 0, 1
    assert [x["slot"] for x in r] == [0, 1]
    assert sim.process(mc.msg("ACT", 0, 0, 0))["evicted"] == 2   # 2:1, 3:1 tie -> LRU n=2


# ---- an independent reference -------------------------------------------------------------------------------------
class Reference:
    """A different transcription of the rules: recency by time stamps, counters in a list, policies as plain code."""

    def __init__(self, slots, policy, layers, per_layer):
        self.slots, self.policy, self.layers, self.per_layer = slots, policy, layers, per_layer
        self.reset()

    def reset(self):
        self.tag = [None] * self.slots
        self.stamp = [0] * self.slots
        self.clock = 0
        self.cnt = [0] * (self.layers * self.per_layer)

    def access(self, n, act):
        if act and self.policy in ("lfu", "lfu_age"):
            if self.cnt[n] == 255 and self.policy == "lfu_age":
                self.cnt = [c // 2 for c in self.cnt]
            self.cnt[n] = min(255, self.cnt[n] + 1)
        self.clock += 1
        if n in self.tag:
            s = self.tag.index(n)
            self.stamp[s] = self.clock
            return True, s, None
        if self.policy == "perlayer":
            part = [s for s in range(self.slots) if s * self.layers // self.slots == n // self.per_layer]
        else:
            part = list(range(self.slots))
        free = [s for s in part if self.tag[s] is None]
        if free:
            v = free[0]
        elif self.policy in ("lfu", "lfu_age"):
            v = sorted(part, key=lambda s: (self.cnt[self.tag[s]], self.stamp[s]))[0]
        else:
            v = sorted(part, key=lambda s: self.stamp[s])[0]
        ev = self.tag[v]
        self.tag[v] = n
        self.stamp[v] = self.clock
        return False, v, ev


@pytest.mark.parametrize("policy", mc.POLICIES)
@pytest.mark.parametrize("slots,layers,per_layer", [(2, 2, 2), (4, 2, 3), (4, 2, 2), (6, 3, 3)])
def test_equals_the_reference_on_random_traces(policy, slots, layers, per_layer):
    rng = random.Random(slots * 100 + layers)
    for trial in range(30):
        a = mc.TileCache(slots, policy, layers, per_layer)
        b = Reference(slots, policy, layers, per_layer)
        hot = rng.randrange(layers * per_layer)
        for _ in range(700):
            r = rng.random()
            if r < 0.01:
                a.config()
                b.reset()
                continue
            n = hot if rng.random() < 0.3 else rng.randrange(layers * per_layer)
            act = rng.random() < 0.7
            assert a.lookup(n, act) == b.access(n, act)


def test_saturation_is_reached_in_the_random_traces():
    """The ageing path of lfu_age is exercised by the reference comparison (long hot streaks)."""
    a = mc.TileCache(2, "lfu_age")
    b = Reference(2, "lfu_age", 2, 2)
    for i in range(2000):
        n = 0 if i % 5 else (i // 5) % 4
        assert a.lookup(n) == b.access(n, True)
    assert max(a.count.values()) <= 255 and a.count[0] > 100


# ---- through the simulator and the model --------------------------------------------------------------------------
def test_simulator_counters_per_policy_hand_trace():
    sim = mc.CacheSim(slots=2, policy="lfu")
    seq = [(0, 0), (0, 0), (0, 0), (0, 4), (1, 0)]              # n = 0, 0, 0, 1, 2 on tile 0
    out = [sim.process(mc.msg("ACT", 0, l, e)) for l, e in seq]
    assert [o["result"] for o in out] == ["act_miss", "act_hit", "act_hit", "act_miss", "act_miss"]
    assert out[-1]["evicted"] == 1
    c = sim.counters[0]
    assert (c["act_hit"], c["act_miss"], c["evictions"]) == (2, 3, 1)
    out = sim.process(mc.msg("PREFETCH", 0, 0, 4))              # n=1 not resident: loads, evicting n=2 (count 1) or n=0 (3)
    assert out["result"] == "pf_load" and out["evicted"] == 2 and sim.cache[0].count[2] == 1


def test_perlayer_through_the_simulator_needs_a_multiple():
    routes = mc.synthetic_routes(50, "uniform", 1)
    with pytest.raises(ValueError):
        mc.simulate_routes(routes, 8, True, slots=3, policy="perlayer")
    assert mc.simulate_routes(routes, 8, True, slots=4, policy="perlayer").totals()["acts"] == 200


def test_everything_fits_at_four_slots_so_all_policies_agree():
    routes = mc.synthetic_routes(300, "zipf:1.0", 5)
    tot = {p: mc.simulate_routes(routes, 8, True, slots=4, policy=p).totals() for p in mc.POLICIES}
    assert len({(t["act_hit"], t["sm_words"], t["evictions"]) for t in tot.values()}) == 1
    assert tot["lru"]["evictions"] == 0


def test_policies_differ_at_two_slots_and_keep_the_invariants():
    routes = mc.synthetic_routes(400, "zipf:2.0", 6)
    seen = set()
    for p in mc.POLICIES:
        sim = mc.simulate_routes(routes, 8, True, slots=2, policy=p)
        t = sim.totals()
        assert t["act_hit"] + sum(c["act_miss"] for c in sim.counters) == t["acts"] == 4 * 400
        for c in sim.counters:
            assert c["evictions"] <= c["act_miss"] + c["pf_load"]
        seen.add(t["act_hit"])
    assert len(seen) > 1


def test_model_run_takes_the_policy_and_outputs_do_not_depend_on_it():
    m = mm.Model(2, 8, "skewed")
    toks = mm.gen_tokens(2, 20)
    base = m.run(toks)
    for p in mc.POLICIES:
        r = m.run(toks, policy=p)
        assert [t["x"] for t in r["tokens"]] == [t["x"] for t in base["tokens"]]
        assert r["messages"] == base["messages"]
        assert r["cache"].policy == p


# ---- policy report ------------------------------------------------------------------------------------------------
def test_verdict_rule():
    def cells(base, other):
        return {("g", "lru"): [{"hit": h} for h in base], ("g", "x"): [{"hit": h} for h in other]}
    # mean +0.10, ranges 0.02: better
    assert mm.verdict(cells([0.50, 0.52, 0.51], [0.60, 0.62, 0.61]), ("g", "x"), "hit", True) == "better"
    # larger mean but inside the spread (half-range 0.05)
    assert mm.verdict(cells([0.40, 0.50, 0.45], [0.44, 0.53, 0.48]), ("g", "x"), "hit", True) == "="
    # mean beats by more than the spread but wins only 1 of 3 seeds: not better
    assert mm.verdict(cells([0.50, 0.50, 0.50], [0.49, 0.495, 0.80]), ("g", "x"), "hit", True) == "="
    # lower is better for words
    assert mm.verdict(cells([100, 102, 101], [80, 82, 81]), ("g", "x"), "hit", False) == "better"
    assert mm.verdict(cells([0.60, 0.62, 0.61], [0.50, 0.52, 0.51]), ("g", "x"), "hit", True) == "worse"
    assert mm.verdict(cells([0.5, 0.5], [0.5, 0.5]), ("g", "x"), "hit", True) == "="


def test_policy_report_is_reproducible_and_complete():
    a = mm.policy_report(range(1, 3), 12)
    assert a == mm.policy_report(range(1, 3), 12)
    assert "owns only 4 records" in a and "mechanism and the method" in a
    for p in mc.POLICIES:
        assert f"| {p} |" in a
    assert "## model" in a and "## zipf 0" in a and "## zipf 2" in a
    cells = mm.policy_cells(range(1, 3), 12)
    assert len({k[:-1] for k in cells}) == 28 and all(len(v) == 2 for v in cells.values())
