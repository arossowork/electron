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
UTIL_4BIT = 128 / 138.0     # MEASURED (note 3.6): an expert of 256 MACs takes 138 busy cycles at 4 bits on P = 8 lanes; ideal is 4 x 256 / 8 = 128
EXPERT_CYCLES = {2: 74, 4: 138, 8: 266}     # MEASURED busy cycles of an expert on the unit (note 3.6)
EXPERT_MACS = 256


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
    util = UTIL_4BIT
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
        a = unit[pdk_for_area][p_lanes]["area_um2"] / p_lanes + tile_overhead_um2 / p_lanes     # um2 per lane at the measured node
        lanes = lanes_needed(tps, bits, f_hz, util)
        lanes_mem = lanes_needed(1.0 / t_all_hbm, bits, f_hz, util)      # lanes to keep up with the HBM if every weight were in HBM
        # hit rate needed for 10 / 30 / 100 token/s: (1 - h) * B / flash <= 1 / S  ->  h >= 1 - flash / (S * B), and the HBM must keep up
        need = {S: (1 - flash / (S * B)) if S <= 1.0 / t_all_hbm else None for S in (10, 30, 100)}
        resident_gparams = cap / (bits / 8.0) / 1e9
        si_mm2 = lanes * a * EST["die_overhead"] / node_gain / 1e6
        cost_hbm = n * h["usd"][price_idx]
        a_mem = lanes_mem * a * EST["die_overhead"] / node_gain / 1e6
        cost = cost_hbm + USER["package_usd"][pkg_idx] + USER["other_usd"] + a_mem * silicon_usd     # logic silicon sized for the HBM speed
        rows.append({"cfg": f"{fam} x{n}", "stacks": n, "cap_gb": cap / GB, "bw_tbs": bw / 1e12, "share_model": share, "hit_rate": hit,
                     "tps_memory_only": 1.0 / t_all_hbm, "tps": tps, "limit": "flash/hit rate" if t_flash > t_hbm else "HBM bandwidth",
                     "lanes": lanes, "lanes_mem": lanes_mem, "si_mm2": si_mm2,
                     "si_mem_mm2": lanes_mem * a * EST["die_overhead"] / node_gain / 1e6, "need_hit": need, "resident_gparams": resident_gparams, "cost_usd": cost, "cost_hbm": cost_hbm,
                     "tps_hbm_resident": 1.0 / max(t_all_hbm, 0), "fits_budget": cost <= USER["budget_usd"]})
    return rows


def fmt(x, nd=1):
    if x >= 1e6:
        return f"{x/1e6:.2f} M"
    if x >= 1e4:
        return f"{x/1e3:.0f} k"
    return f"{x:.{nd}f}"


def cost_range(bits, skew, unit, curve, tile_overhead_um2):
    lo = {r["cfg"]: r["cost_usd"] for r in evaluate(bits, skew, unit, curve=curve, tile_overhead_um2=tile_overhead_um2, price_idx=0, pkg_idx=0)}
    hi = {r["cfg"]: r["cost_usd"] for r in evaluate(bits, skew, unit, curve=curve, tile_overhead_um2=tile_overhead_um2, price_idx=2, pkg_idx=2)}
    return lo, hi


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
            lo, hi = cost_range(bits, skew, unit, curve, tile_overhead_um2)
            out.append(f"**{label}, {sl}** (model {model_bytes(bits)/GB:.0f} GB, {bytes_per_token(bits)/GB:.1f} GB read per token; lanes of the P = 128 unit, sky130A areas scaled to the assumed node, {EST['node_clock_ghz']:.1f} GHz)\n")
            out.append("| configuration | capacity GB | bandwidth TB/s | share of model in HBM | hit rate | token/s if all weights were in HBM | token/s (HBM and flash) | limited by | lanes to keep up with the HBM | logic silicon mm2 | hit rate needed for 10 / 30 / 100 token/s | total cost USD (mid; low to high) |\n|---|---|---|---|---|---|---|---|---|---|---|---|")
            for r in rows:
                nh = " / ".join("-" if v is None else f"{v:.4f}" for v in r["need_hit"].values())
                out.append(f"| {r['cfg']} | {r['cap_gb']:.0f} | {r['bw_tbs']:.2f} | {r['share_model']:.2f} | {r['hit_rate']:.2f} | {r['tps_memory_only']:.0f} | {r['tps']:.1f} | {r['limit']} | {fmt(r['lanes_mem'])} | {r['si_mem_mm2']:.2f} | {nh} | {r['cost_usd']:.0f}{'' if r['fits_budget'] else ' (over)'} ({lo[r['cfg']]:.0f} to {hi[r['cfg']]:.0f}) |")
            out.append("")
    return "\n".join(out)


def measured_tables():
    """Section 11.1 and 11.2 from measurements/*.json (collect_measure.py)."""
    out = []
    names = [("moe_unit", "unit P=8"), ("moe_tile", "tile"), ("moe_ctrl", "control die"), ("moe_unit_p32", "unit P=32"), ("moe_unit_p128", "unit P=128")]
    out.append("| block | PDK | period ns of the build | verdict | stages run | synth cell area um2 | cells | flip-flops | die area um2 | instances | power mW | setup slack ns | hold slack ns | DRC / LVS / antenna / XOR | max-slew / max-cap violations (not gated) | build wall time min |")
    out.append("|" + "---|" * 16)
    for proj, label in names:
        for pdk in ("sky130A", "gf180mcuD"):
            m = load_measure(f"{proj}_{pdk}")
            if not m:
                out.append(f"| {label} | {pdk} | not built | | | | | | | | | | | | | |")
                continue
            st = m["stages"]
            ran = [k for k in ("check", "sim", "synth", "pnr", "sta", "signoff", "gds") if st.get(k, {}).get("status") == "pass"]
            sy, pn, sa, sg = (st.get(k, {}).get("metrics", {}) for k in ("synth", "pnr", "sta", "signoff"))
            wall = sum((v.get("wall_s") or 0) for v in st.values()) / 60
            full = m["verdict_ok"]
            drc = f"{sg.get('drc_violations', '-')} / {sg.get('lvs_mismatches', '-')} / {sg.get('antenna_violations', '-')} / {sg.get('xor_differences', '-')}" if sg else "-"
            out.append(f"| {label} | {pdk} | {m['clock_period_ns']:g} | {'PASS' if full else 'not a pass'} | {len(ran)}/7 | {sy.get('area_um2', 0):.0f} | {sy.get('cell_count', '-')} | {m.get('flip_flops', '-')} | "
                       f"{pn.get('die_area_um2', '-')} | {pn.get('instance_count', '-')} | {sa['power_total_w']*1e3:.2f} | {sa['setup_slack_ns']:.2f} | {sa['hold_slack_ns']:.3f} | {drc} | "
                       f"{sa.get('max_slew_violations', '-')} / {sa.get('max_cap_violations', '-')} | {wall:.0f} |" if sa else
                       f"| {label} | {pdk} | {m['clock_period_ns']:g} (placeholder) | {'PASS' if full else 'not a pass'} | {len(ran)}/7 | {sy.get('area_um2', 0):.0f} | {sy.get('cell_count', '-')} | {m.get('flip_flops', '-')} | - | - | - | - | - | - | - | {wall:.0f} |")
    out.append("")
    out.append("Throughput of the demonstrator at the closing clock (MEASURED busy cycles of an expert: 74, 138, 266 at 2, 4, 8 bits for 256 MACs, note 3.6; "
               "power is the OpenSTA estimate of the final netlist with the tool's default switching activity, not a measurement of a chip):\n")
    out.append("| block | PDK | clock MHz | bits | MAC/s | MAC/s per mm2 of die | MAC/s per W |\n|---|---|---|---|---|---|---|")
    for proj, label in (("moe_unit", "unit P=8"), ("moe_tile", "tile (its unit, ACT hit not included)")):
        for pdk in ("sky130A", "gf180mcuD"):
            m = load_measure(f"{proj}_{pdk}")
            if not m or not m["verdict_ok"]:
                continue
            f = 1e3 / m["clock_period_ns"]
            area = m["stages"]["pnr"]["metrics"]["die_area_um2"] / 1e6
            pw = m["stages"]["sta"]["metrics"]["power_total_w"]
            for b, c in EXPERT_CYCLES.items():
                macs = EXPERT_MACS * f * 1e6 / c
                out.append(f"| {label} | {pdk} | {f:.1f} | {b} | {macs/1e6:.2f} M | {macs/area/1e6:.2f} M | {macs/pw/1e6:.1f} M |")
    out.append("")
    out.append("Width sweep (synthesis only; MEASURED cell area; MAC/s of the ideal lanes at the clock of the P = 8 unit is not given: P = 32 and 128 have no closing period):\n")
    return "\n".join(out)


def demo_lanes_table(unit):
    """Lanes needed at the measured clock of the P = 8 unit (a demonstrator-level statement, no node assumption)."""
    out = ["| PDK | clock MHz (unit P=8) | token/s target | bits | lanes needed | cell area at the measured node mm2 (P = 128 area per lane) |\n|---|---|---|---|---|---|"]
    for pdk in ("sky130A", "gf180mcuD"):
        m = load_measure(f"moe_unit_{pdk}")
        if not m:
            continue
        f = 1e9 / m["clock_period_ns"]
        a = unit[pdk][128]["area_um2"] / 128
        for tps in (1, 300):
            for b in (4,):
                n = lanes_needed(tps, b, f, UTIL_4BIT)
                out.append(f"| {pdk} | {f/1e6:.1f} | {tps} | {b} | {fmt(n)} | {n*a/1e6:.0f} |")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--measured", action="store_true", help="print the measured tables of section 11.1 and 11.2 only")
    ap.add_argument("--tile-overhead-um2", type=float, default=0.0, help="per tile, sky130A: controller and glue amortized over P lanes")
    a = ap.parse_args()
    unit = unit_area_per_pdk()
    if a.measured:
        print(measured_tables())
        return
    curve = hit_rate_curve()
    if a.json:
        print(json.dumps({"unit": unit, "curve": {str(k): v for k, v in curve.items()}}, indent=1))
    else:
        print(tables(unit, curve, a.tile_overhead_um2))
        print("**Lanes at the measured clock of the demonstrator (no node assumption):**\n")
        print(demo_lanes_table(unit))


if __name__ == "__main__":
    main()
