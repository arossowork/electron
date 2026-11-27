"""Product model of docs/moe-product.md: capacity sums, the identity with section 12, monotonic behaviour, and that every table
block of the note equals the table the script prints (fast, no hardware, no build)."""

import re
import sys

import pytest
from conftest import EXAMPLES

sys.path.insert(0, str(EXAMPLES / "moe_product" / "model"))

import product_model as pm  # noqa: E402

NOTE = EXAMPLES.parents[1] / "docs" / "moe-product.md"


def test_identity_with_section_12():
    assert pm.reference_tps() == pytest.approx(944.0, abs=1e-9)          # 0.8 x 5.9 TB/s / 5.0 GB
    assert pm.reference_tps(bw=pm.bw_bytes()) == pytest.approx(942.08, abs=0.01)


def test_bandwidth_of_five_stacks():
    assert pm.bw_bytes(9.2) == pytest.approx(5.8880e12, rel=1e-9)
    assert pm.bw_bytes(9.2, 1) == pytest.approx(1.1776e12, rel=1e-9)
    assert pm.HBM["pcs"] == 160 and pm.HBM["pcs"] * 32 == 5 * 1024


@pytest.mark.parametrize("b_dense", [4, 8])
def test_mix_keeps_the_backbone_at_172_5_gb(b_dense):
    m = pm.mix(b_dense)
    assert m["routed_gb"] + m["dense_gb"] + m["head_gb"] == pytest.approx(172.5, abs=1e-6)
    assert m["f2"] + m["f4"] == pytest.approx(1.0)
    assert 0 < m["f4"] < 1


def test_capacity_sums_to_the_hbm():
    for b in (4, 8):
        for ctx in (131072, pm.M["max_ctx"]):
            items, total, spare = pm.capacity(b, ctx)
            assert sum(v for _, v in items) + spare == pytest.approx(total)
            assert total == 180e9
            assert spare > 5e9                                           # something is left for the Engram cache


def test_model_parameters():
    assert pm.M["expert_params"] == 35389440
    assert pm.M["routed_params"] / 1e9 == pytest.approx(543.58, abs=0.01)
    assert pm.M["engram_params"] / 1e9 == pytest.approx(196.6, abs=0.1)
    assert pm.M["engram_lookups"] == 48
    # published 16 G and 8 G decode and prefill, reconstructed (section 2.2)
    assert (6 * pm.M["expert_params"] * 40 + 7.4e9) / 1e9 == pytest.approx(15.9, abs=0.05)
    assert (6 * pm.M["expert_params"] * 20 + 3.7e9) / 1e9 == pytest.approx(7.95, abs=0.05)


def test_all_16g_at_2_5_bits_gives_944_in_the_model():
    """With the 16 G active parameters at 2.5 bits and nothing else read, the model's arithmetic is the identity."""
    assert pm.BW_USE * pm.BW_SEC12 / (16e9 * 2.5 / 8) == pytest.approx(944.0)


def test_headline_ordering_and_limit():
    h = {c: pm.decode(*c)["tps_mem"] for c in pm.CASES}
    assert h[(4, "all40", "uniform")] > h[(8, "all40", "uniform")]           # a wider dense block is slower
    assert h[(4, "all40", "uniform")] > h[(4, "all40", "zipf")]               # hot experts at 4 bits read more
    assert h[(4, "dec20", "uniform")] > h[(4, "all40", "uniform")]            # fewer layers, fewer bytes
    assert h[(4, "all40", "uniform")] < pm.reference_tps()                    # a real token reads more than 16 G x 2.5 bits
    for c in pm.CASES:
        r = pm.decode(*c)
        assert pm.limit_of(r, pm.design_lanes())[0] == "HBM bandwidth"


def test_monotonic_in_bandwidth_context_and_hit_rate():
    a = [pm.decode(*pm.NOMINAL, rate=r)["tps_mem"] for r in (8.4, 9.2, 9.6)]
    assert a == sorted(a)
    c = [pm.decode(*pm.NOMINAL, ctx=x)["tps_mem"] for x in (1024, 131072, pm.M["max_ctx"])]
    assert c == sorted(c, reverse=True)
    nom = pm.decode(*pm.NOMINAL)
    e = [pm.with_engram(nom, 80, h)["tps"] for h in (0.0, 0.5, 0.99, 1.0)]
    assert e == sorted(e)
    lat = [pm.with_engram(nom, L, 0.0)["tps"] for L in (40, 80, 160)]
    assert lat == sorted(lat, reverse=True)
    assert max(e) <= nom["tps_mem"] + 1e-9


def test_stripe_efficiency_is_a_fraction():
    for (_, r, c, _, _) in pm.matrices():
        assert 0 < pm.stripe_eff(r, c) <= 1.0


def test_zipf_mass_between_share_and_one():
    f = pm.mix(4)["f4"]
    assert f < pm.zipf_mass(f, 1.0) < 1.0
    assert pm.zipf_mass(f, 0.0) == pytest.approx(f, abs=0.003)


def test_prefill_scales_with_replication():
    a, b = pm.prefill(4, rep=1)["tps"], pm.prefill(4, rep=4)["tps"]
    assert b == pytest.approx(4 * a)


def test_cost_over_budget_at_mid_by_the_die():
    mid = pm.bill(1, 1)
    assert mid["total"] == pytest.approx(2250 + 800 + 400 + mid["die"])
    assert pm.bill(0, 0)["total"] < pm.bill(1, 1)["total"] < pm.bill(2, 2)["total"]


def test_tables_have_a_row_per_header_cell():
    for name, (_, fn) in pm.TABLES.items():
        h, rows = fn()[:2]
        assert rows and all(len(r) == len(h) for r in rows), name


def test_every_table_of_the_note_equals_the_script():
    text = NOTE.read_text()
    blocks = pm.BLOCK.findall(text)
    assert blocks
    names = [m[0] for m in blocks]
    assert set(names) == set(pm.TABLES), set(pm.TABLES) ^ set(names)
    for name, body in blocks:
        assert body.strip() == pm.render(name).strip(), f"table {name} of docs/moe-product.md differs from product_model.py (run --sync-note)"


def test_the_numbers_quoted_in_the_note_text():
    text = NOTE.read_text()
    nom = pm.decode(*pm.NOMINAL)["tps_mem"]
    assert f"{nom:.0f} token/s" in text
    assert re.search(r"3,547 USD", text) and round(pm.bill(1, 1)["total"]) == 3547
