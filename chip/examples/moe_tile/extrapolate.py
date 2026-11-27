"""Cost-constrained sizing of the product from the demonstrator's measurements (docs/moe-tile.md, section 12).

    uv run python chip/examples/moe_tile/extrapolate.py            # prints the markdown tables of section 12
    uv run python chip/examples/moe_tile/extrapolate.py --json     # the same numbers as JSON

Every input has a tag:
  MEASURED  read from chip/examples/moe_tile/measurements/*.json (built by collect_measure.py from real builds), or
            computed by the golden model's cache simulator (moe_cache.py) in this run
  USER      a figure given by the product person (2026-11-26); not verified here
  EST       an estimate of the orchestrator with the source named next to it; not verified here
The script does arithmetic only. It decides nothing about the product.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "model"))

# ---------------------------------------------------------------- inputs
USER = {
    # reference model, DeepSeek-V3 class (user's figures)
    "params_total": 671e9, "params_active": 37e9, "layers": 61,
    # HBM (user's starting figures): capacity GB, bandwidth TB/s, price USD per stack
    "hbm3e": {"gb": 36, "tbs": 1.18, "usd": (400, 450, 500)},
    "hbm4": {"gb": 36, "tbs": 2.05, "usd": (600, 600, 600)},
    "package_usd": (500, 800, 1100),      # user: 500 to 1100 (published figures are for datacenter-size packages); 800 = midpoint, ours
    "other_usd": 400,                     # user: board, power, flash, enclosure, assembly
    "bw_use": 0.8,                        # user: 80 % of the bandwidth
    "budget_usd": 3500,
    "avg_bits_ref": 2.5,                  # user: published per-expert allocation on Mixtral, a reference, not ours
}
EST = {
    # source of each value is in the note, section 12
    "flash_gbs": 14.0,                    # one PCIe 5.0 x4 NVMe SSD, large sequential reads (vendor data sheets); the experts are large chunks
    "node_density_gain": 129.0,           # 3.7536 um2 (sky130_fd_sc_hd nand2_1, MEASURED from the PDK liberty) over 0.029 um2 (N5-class: about 138 million transistors per mm2, 4 per NAND2)
    "node_clock_ghz": 1.0,                # no measurement supports a number: the demonstrator's paths are 54 ns on 130/180 nm; 1 GHz is a design target a real implementation would have to meet
    "silicon_usd_per_mm2": 0.35,          # 17,000 USD per 300 mm wafer (public estimates for N5), about 60,000 mm2 usable, yield 0.8
    "die_overhead": 1.0 / 0.62,           # MEASURED: placed utilization 0.60 to 0.62 in the builds (die area over cell area)
}
GB = 1e9


def load_measure(name):
    p = HERE / "measurements" / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else None


def unit_area_per_pdk():
    """Cell area after synthesis (um2) per width P, per PDK, from the builds (MEASURED)."""
    out = {}
    for pdk in ("sky130A", "gf180mcuD"):
        row = {}
        for proj, p in (("moe_unit", 8), ("moe_unit_p32", 32), ("moe_unit_p128", 128)):
            m = load_measure(f"{proj}_{pdk}")
            if m:
                row[p] = {"area_um2": m["stages"]["synth"]["metrics"]["area_um2"], "cells": m["stages"]["synth"]["metrics"]["cell_count"],
                          "period_ns": m["clock_period_ns"], "ff": m.get("flip_flops")}
        out[pdk] = row
    return out


def hit_rate_curve(ntokens=2000, seed=1):
    """ACT hit rate against the share of the tile's records that fit (slots / 4), without prefetch, LRU, for
    uniform routing (s = 0) and zipf s = 1 and 2. MEASURED by the golden cache simulator (4 records per tile)."""
    import moe_cache
    curve = {}
    for s in (0.0, 1.0, 2.0):
        routes = moe_cache.synthetic_routes(ntokens, "uniform" if s == 0.0 else f"zipf:{s}", seed)
        pts = []
        for slots in (1, 2, 3, 4):
            r = moe_cache.simulate_routes(routes, 4, False, slots).totals()
            pts.append((slots / 4.0, r["act_hit_rate"]))
        curve[s] = pts
    return curve


def interp(pts, x):
    pts = sorted(pts)
    if x >= pts[-1][0]:
        return pts[-1][1]
    if x <= pts[0][0]:                      # below the smallest measured share: proportional to the share (a lower bound of the trend)
        return pts[0][1] * x / pts[0][0]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        if x0 <= x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


# ---------------------------------------------------------------- model
def bytes_per_token(bits):
    return USER["params_active"] * bits / 8.0


def model_bytes(bits):
    return USER["params_total"] * bits / 8.0


def lanes_needed(tps, bits, f_hz, util):
    """MACs per token = active parameters; a lane does one multiply-accumulate every `bits` cycles (bit-serial)."""
    return USER["params_active"] * bits * tps / (f_hz * util)


def configs():
    c = []
    for n in (3, 4, 5):
        c.append(("HBM3E", n, USER["hbm3e"]))
    for n in (2, 3):
        c.append(("HBM4", n, USER["hbm4"]))
    return c


def evaluate(bits, skew, unit, pdk_for_area="sky130A", p_lanes=128, f_hz=None, node_gain=None, silicon_usd=None, price_idx=1,
             pkg_idx=1, flash_gbs=None, curve=None, tile_overhead_um2=0.0):
    f_hz = f_hz or EST["node_clock_ghz"] * 1e9
    node_gain = node_gain or EST["node_density_gain"]
    silicon_usd = silicon_usd or EST["silicon_usd_per_mm2"]
    flash = (flash_gbs or EST["flash_gbs"]) * GB
    util = 32 / 32.0 * (32 * 4 / (32 * 4 + 10)) if False else 0.93   # MEASURED: expert of 256 MAC takes 32b+10 busy cycles (unit README) -> 128/138 at 4 bits
    rows = []
    for fam, n, h in configs():
        cap = n * h["gb"] * GB
        bw = n * h["tbs"] * 1e12
        mb = model_bytes(bits)
        share = min(1.0, cap / mb)
        hit = 1.0 if share >= 1.0 else interp(curve[skew], share)
        B = bytes_per_token(bits)
        t_hbm = hit * B / (USER["bw_use"] * bw)
        t_flash = (1 - hit) * B / flash
        t_all_hbm = B / (USER["bw_use"] * bw)                    # speed if everything were in HBM
        t_tok = max(t_hbm, t_flash)
        tps = 1.0 / t_tok
        lanes = lanes_needed(tps, bits, f_hz, util)
        a = unit[pdk_for_area][p_lanes]["area_um2"] / p_lanes + tile_overhead_um2 / p_lanes     # um2 per lane at the measured node
        si_mm2 = lanes * a * EST["die_overhead"] / node_gain / 1e6
        cost_hbm = n * h["usd"][price_idx]
        cost = cost_hbm + USER["package_usd"][pkg_idx] + USER["other_usd"] + si_mm2 * silicon_usd
        rows.append({"cfg": f"{fam} x{n}", "stacks": n, "cap_gb": cap / GB, "bw_tbs": bw / 1e12, "share_model": share, "hit_rate": hit,
                     "tps_memory_only": 1.0 / t_all_hbm, "tps": tps, "limit": "flash/hit rate" if t_flash > t_hbm else "HBM bandwidth",
                     "lanes": lanes, "si_mm2": si_mm2, "cost_usd": cost, "cost_hbm": cost_hbm,
                     "tps_hbm_resident": 1.0 / max(t_all_hbm, 0), "fits_budget": cost <= USER["budget_usd"]})
    return rows


def fmt(x, nd=1):
    if x >= 1e6:
        return f"{x/1e6:.2f} M"
    if x >= 1e4:
        return f"{x/1e3:.0f} k"
    return f"{x:.{nd}f}"


def tables(unit, curve, tile_overhead_um2):
    out = []
    out.append("**Inputs that come from builds or simulation (MEASURED):**\n")
    out.append("| width P (VL) | PDK | cell area um2 (synth) | area per lane um2 | flip-flops |\n|---|---|---|---|---|")
    for pdk in unit:
        for p, d in sorted(unit[pdk].items()):
            out.append(f"| {p} | {pdk} | {d['area_um2']:.0f} | {d['area_um2']/p:.0f} | {d['ff']} |")
    out.append("")
    out.append("Hit rate against the share of records that fit (4 records per tile; LRU, no prefetch, 2000 tokens, seed 1):\n")
    out.append("| share of records resident | uniform | zipf 1 | zipf 2 |\n|---|---|---|---|")
    for i, (x, _) in enumerate(curve[0.0]):
        out.append(f"| {x:.2f} | " + " | ".join(f"{curve[s][i][1]:.3f}" for s in (0.0, 1.0, 2.0)) + " |")
    out.append("")
    for bits, label in ((4.0, "4 bits for every expert"), (4.5, "the measured mixed allocation (4.5 bits per expert on average)"),
                        (USER["avg_bits_ref"], "2.5 bits on average (the user's reference from published results, not our measurement)")):
        for skew, sl in ((0.0, "uniform routing"), (1.0, "zipf 1 routing")):
            rows = evaluate(bits, skew, unit, curve=curve, tile_overhead_um2=tile_overhead_um2)
            out.append(f"**{label}, {sl}** (model {model_bytes(bits)/GB:.0f} GB, {bytes_per_token(bits)/GB:.1f} GB read per token; P = 128 lanes per unit, sky130A areas scaled to the assumed node, {EST['node_clock_ghz']:.1f} GHz)\n")
            out.append("| configuration | capacity GB | bandwidth TB/s | share of model in HBM | hit rate | token/s if all weights were in HBM | token/s (HBM and flash) | limited by | lanes | logic silicon mm2 | total cost USD |\n|---|---|---|---|---|---|---|---|---|---|---|")
            for r in rows:
                out.append(f"| {r['cfg']} | {r['cap_gb']:.0f} | {r['bw_tbs']:.2f} | {r['share_model']:.2f} | {r['hit_rate']:.2f} | {r['tps_memory_only']:.0f} | {r['tps']:.1f} | {r['limit']} | {fmt(r['lanes'])} | {r['si_mm2']:.0f} | {r['cost_usd']:.0f}{'' if r['fits_budget'] else ' (over)'} |")
            out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--tile-overhead-um2", type=float, default=0.0, help="per tile, sky130A: controller and glue amortized over P lanes")
    a = ap.parse_args()
    unit = unit_area_per_pdk()
    curve = hit_rate_curve()
    if a.json:
        print(json.dumps({"unit": unit, "curve": {str(k): v for k, v in curve.items()}}, indent=1))
    else:
        print(tables(unit, curve, a.tile_overhead_um2))


if __name__ == "__main__":
    main()
