"""Analytic model of the product of docs/moe-product.md: DeepSeek-V4.1-Flash on 5 x HBM3E 36 GB, 2.5 bits on average.

    python3 product_model.py                     # prints every table of the note
    python3 product_model.py --json              # the same tables and the key values as JSON
    python3 product_model.py --sync-note FILE    # rewrites the blocks <!-- table:NAME --> ... <!-- /table:NAME --> of FILE

Dependency-free (standard library only). The cost, lane, clock and bandwidth-use constants come from
chip/examples/moe_tile/extrapolate.py (docs/moe-tile.md, section 12); they are imported, not copied.

Every input has a tag, as in the note: USER (product person), PRIMARY (config.json or the paper), THIRD-PARTY,
ESTIMATE (this model's author; the source or the reasoning is in the comment), MEASURED (the demonstrator).
The script does arithmetic only. It decides nothing about the product.
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / "moe_tile"))
import extrapolate as X  # noqa: E402  (USER, EST, UTIL_4BIT, unit_area_per_pdk: cost, lane and clock constants of section 12)

GB = 1e9
MB = 1e6
KB = 1e3

# ------------------------------------------------------------------------------------------------ model (PRIMARY)
M = {
    "d": 5120, "layers": 40, "enc_layers": 20, "vocab": 129280,                  # config.json, arXiv 4.2.1
    "n_exp": 384, "k": 6, "inter": 2304,                                         # config.json
    "heads": 64, "head_dim": 512, "q_lora": 1280, "o_lora": 1024, "o_groups": 8,  # config.json
    "idx_heads": 32, "idx_dim": 128, "idx_topk": 512, "cand_blocks": 2048, "block": 8,  # config.json
    "swa": 128, "idx_layers": 8, "hc": 4, "sinkhorn": 20,                        # config.json
    "kv_ch": 512,                                                                # KV latent channels, arXiv 2.4.4
    "kv_bytes_per_token": 890,                                                   # global KV, all layers, FP4 (model card, arXiv 6)
    "no_csa_layers": 2,                                                          # layers 0 and 1: sliding window only (config compress_ratios 0)
    "engram_layers": (1, 14), "engram_rows": (384006168, 384016682), "engram_row_bytes": 256,  # FP8, 256 per head
    "engram_lookups": 2 * 3 * 8,                                                 # layers x orders x heads (derived)
    "max_ctx": 1048576,
}
M["expert_params"] = 3 * M["d"] * M["inter"]                                     # 35,389,440 (SwiGLU: gate, up, down)
M["routed_params"] = M["layers"] * M["n_exp"] * M["expert_params"]               # 543.58 G (derived)
M["head_params"] = M["vocab"] * M["d"]                                           # 661.9 M, embedding and output head each
M["engram_params"] = sum(M["engram_rows"]) * M["engram_row_bytes"]               # 196.6 G at one byte per parameter
DENSE_G = 7.4e9          # THIRD-PARTY (vLLM storage table): attention, routers, shared experts, mHC; not in the sources split further
BACKBONE_G = X.USER["params_total"]        # 552 G (USER / model card)
AVG_BITS = X.USER["avg_bits_ref"]          # 2.5 bits on average (USER)
BW_USE = X.USER["bw_use"]                  # 0.8 (USER)

# ------------------------------------------------------------------------------------------------ hardware inputs
HBM = {
    "stacks": 5, "gb_per_stack": 36, "dq": 1024, "channels": 16, "pc_per_channel": 2,    # PRIMARY/vendor (research_hbm.md)
    "rate_gbps": 9.2,                                                                    # nominal; 9.6 sensitivity; 8.4 = licensable PHY ceiling (Cadence, GUC)
    "tRC_ns": 45.0, "tCCD_L_ns": 2.5,                                                    # THIRD-PARTY (ISCA 2025 paper, HBM3)
    "pj_per_bit": (2.5, 3.44, 4.0), "idle_w_per_stack": (2.0, 3.0), "tj_max_c": 105.0,   # THIRD-PARTY
    "row_bytes_per_pc": 1024,                                                            # ESTIMATE: 1 KiB page per pseudo-channel (HBM2 value; JESD238 not read)
    "banks_per_bg": 4, "bank_groups": 4,                                                 # ESTIMATE (JESD238A preview: 16 to 64 banks per channel, 4 to 16 groups)
}
HBM["pcs"] = HBM["stacks"] * HBM["channels"] * HBM["pc_per_channel"]                     # 160
PC_BITS = HBM["dq"] // (HBM["channels"] * HBM["pc_per_channel"])                         # 32 DQ per pseudo-channel
CLOCK_HZ = X.EST["node_clock_ghz"] * 1e9                                                 # 1 GHz (ESTIMATE of section 12)
UTIL = X.UTIL_4BIT                                                                       # 0.9275 (MEASURED)
SCALE_GROUP = 128                                                                        # ESTIMATE: weights per 8-bit scale in a record
SCALE_BITS = 8
FLASH_GBS = X.EST["flash_gbs"]                                                           # 14 GB/s (ESTIMATE of section 12)

DIE = {"stack_mm": 11.0, "gap_mm": 1.0, "margin_mm": 0.5, "phy_depth_mm": 0.0,           # 11 mm: vendor; gap, margin: ESTIMATE; PHY depth: not known
       "interposer_margin_mm": 2.0, "wafer_usd_per_mm2": X.EST["silicon_usd_per_mm2"]}


def bw_bytes(rate_gbps=None, stacks=None):
    """HBM peak bandwidth in bytes/s: stacks x 1024 DQ x rate / 8."""
    r = rate_gbps or HBM["rate_gbps"]
    return (stacks or HBM["stacks"]) * HBM["dq"] * r * 1e9 / 8


BW_SEC12 = HBM["stacks"] * X.USER["hbm3e"]["tbs"] * 1e12                                 # 5.90 TB/s: the figure of section 12


def reference_tps(avg_bits=AVG_BITS, bw=BW_SEC12, active=X.USER["params_active"], use=BW_USE):
    """Section 12.4.1: 0.8 x 5.9 TB/s / (16 G x 2.5 / 8) = 944 token/s. All active parameters at the same width, nothing else read."""
    return use * bw / (active * avg_bits / 8)


# ------------------------------------------------------------------------------------------------ the matrices (ESTIMATE of the split)
def matrices():
    """Per-layer weight matrices as (name, rows, cols, kind, count of layers). A matrix is rows x cols (rows = outputs)."""
    d, h, hd = M["d"], M["heads"], M["head_dim"]
    return [
        ("q_down", M["q_lora"], d, "dense", 40),
        ("q_up", h * hd, M["q_lora"], "dense", 40),
        ("kv_down", M["kv_ch"], d, "dense", 40),
        ("o_down (8 groups)", M["o_groups"] * M["o_lora"], h * hd // M["o_groups"], "dense", 40),
        ("o_up", d, M["o_groups"] * M["o_lora"], "dense", 40),
        ("indexer q", M["idx_heads"] * M["idx_dim"], M["q_lora"], "dense", M["idx_layers"]),
        ("indexer k", M["idx_dim"], d, "dense", M["idx_layers"]),
        ("indexer weights", M["idx_heads"], d, "dense", M["idx_layers"]),
        ("router", M["n_exp"], d, "dense", 40),
        ("mHC mixing (2 per layer)", 2 * (M["hc"] ** 2 + 2 * M["hc"]), M["hc"] * d, "dense", 40),
        ("shared expert gate+up", 2 * M["inter"], d, "dense", 40),
        ("shared expert down", d, M["inter"], "dense", 40),
        ("expert gate+up", 2 * M["inter"], d, "expert", 40),
        ("expert down", d, M["inter"], "expert", 40),
    ]


def listed_dense_params():
    return sum(r * c * n for (_, r, c, k, n) in matrices() if k == "dense")


def stripe_units(rows, cols):
    """Row-striped when a matrix has 1280 rows or more (8 or more rows per pseudo-channel): the unit is a row.
    Otherwise K-split: the unit is a row x 256-column block, and the partial sums are reduced across clusters."""
    if rows >= 8 * HBM["pcs"]:
        return rows, False
    return rows * math.ceil(cols / 256), True


def stripe_eff(rows, cols):
    u, _ = stripe_units(rows, cols)
    return u / (HBM["pcs"] * math.ceil(u / HBM["pcs"]))


# ------------------------------------------------------------------------------------------------ precision budget
def eff_bits(payload, group=None):
    """Effective bits per weight of a record: payload planes plus one 8-bit scale per `group` weights."""
    return payload + SCALE_BITS / (group or SCALE_GROUP)


def mix(b_dense, avg=AVG_BITS, group=None, dense_g=DENSE_G, head_bits=8):
    """Routed-expert average (effective bits) that keeps the backbone at `avg` bits x 552 G, and the share of experts at 4 bits.
    Embedding and output head at `head_bits`, the dense block at `b_dense` (scale overhead of the 8-bit formats ignored: block of 32 x 32)."""
    total_bits = BACKBONE_G * avg
    rest = dense_g * b_dense + 2 * M["head_params"] * head_bits
    b_r = (total_bits - rest) / M["routed_params"]
    e2, e4 = eff_bits(2, group), eff_bits(4, group)
    if not e2 <= b_r <= e4:
        raise ValueError(f"routed average {b_r:.3f} outside [{e2}, {e4}]")
    f4 = (b_r - e2) / (e4 - e2)
    return {"b_dense": b_dense, "b_routed": b_r, "f4": f4, "f2": 1 - f4, "e2": e2, "e4": e4,
            "routed_gb": M["routed_params"] * b_r / 8 / GB, "dense_gb": dense_g * b_dense / 8 / GB,
            "head_gb": 2 * M["head_params"] * head_bits / 8 / GB, "total_gb": BACKBONE_G * avg / 8 / GB}


def zipf_mass(frac, s, n=None):
    """Share of the picks that land on the `frac` most popular experts of a layer, Zipf exponent s over n experts (s = 0: uniform)."""
    n = n or M["n_exp"]
    k = round(frac * n)
    w = [1.0 / (i ** s) for i in range(1, n + 1)]
    return sum(w[:k]) / sum(w)


def read_bits(mx, skew, zipf_s=1.0):
    """Average effective bits per routed weight READ (hot experts are the 4-bit ones). Uniform: the stored average."""
    if skew == "uniform":
        return mx["b_routed"]
    return mx["e2"] + (mx["e4"] - mx["e2"]) * zipf_mass(mx["f4"], zipf_s)


# ------------------------------------------------------------------------------------------------ bytes and lane-cycles per token
def layer_set(layers_case):
    """(layers run, layers with top-k attention, layers with an indexer, share of dense block)."""
    if layers_case == "all40":
        return 40, 38, 8, 1.0
    return 20, 20, 5, 0.5     # decoder layers 20..39 only: index layers 20, 24, 28, 32, 36


def kv_entry_bytes():
    return M["kv_ch"] * 4 / 8 + M["kv_ch"] / 16          # FP4 plus one E4M3 scale per 16 channels = 288 B


def attention_terms(layers_case, ctx, scan_factor=1.0):
    """Bytes read from HBM and lane-cycles of attention and indexer per token (ESTIMATE: the paper gives the dimensions, not the schedule)."""
    nl, nk, ni, _ = layer_set(layers_case)
    hd, h = M["head_dim"], M["heads"]
    swa_b = nl * M["swa"] * hd                                         # sliding-window KV is FP8, 512 B per entry
    top_b = nk * M["idx_topk"] * kv_entry_bytes()
    scan_b = M["kv_bytes_per_token"] * ctx * scan_factor * (nl / 40)   # indexer scan bound: the whole global KV once
    swa_lc = 2 * h * hd * M["swa"] * nl * 8                            # QK and PV: MACs x 8 plane-cycles
    top_lc = 2 * h * hd * M["idx_topk"] * nk * 4
    n_cand = ctx / M["block"] + min(ctx, M["cand_blocks"] * M["block"])   # stage 1: block summaries; stage 2: candidate tokens
    idx_lc = M["idx_heads"] * M["idx_dim"] * n_cand * ni * 4
    return {"swa_bytes": swa_b, "topk_bytes": top_b, "scan_bytes": scan_b, "swa_lc": swa_lc, "topk_lc": top_lc, "idx_lc": idx_lc}


def elementwise_ops(layers_case):
    """Element operations per token outside the lanes (ESTIMATE: counted per layer, see the note 7.4)."""
    nl = layer_set(layers_case)[0]
    d, hc = M["d"], M["hc"]
    per_layer = (2 * hc * d * 6                         # two mHC blocks: mix of 4 streams (about 6 operations per stream element)
                 + 3 * d * 3                            # three RMS norms
                 + (M["k"] + 1) * M["inter"] * 4        # SwiGLU of 7 experts
                 + M["heads"] * (M["swa"] + M["idx_topk"]) * 3   # softmax over 640 keys per head
                 + M["heads"] * 64 * 4)                 # RoPE
    return nl * per_layer + M["vocab"] * 4              # plus sampling over the logits


def decode(b_dense=4, layers_case="all40", skew="uniform", zipf_s=1.0, ctx=131072, rate=None, bw=None, stripe=True,
           engram_hit=0.0, scan_factor=1.0, group=None, avg=AVG_BITS):
    """Bytes per token by component, HBM time, lane need. Returns a dict."""
    mx = mix(b_dense, avg=avg, group=group)
    nl, nk, ni, dshare = layer_set(layers_case)
    rb = read_bits(mx, skew, zipf_s)
    routed_p = M["k"] * M["expert_params"] * nl
    dense_p = DENSE_G * dshare
    routed_b = routed_p * rb / 8
    dense_b = dense_p * b_dense / 8
    head_b = M["head_params"] * 8 / 8
    emb_b = M["d"]
    at = attention_terms(layers_case, ctx, scan_factor)
    kv_b = at["swa_bytes"] + at["topk_bytes"] + at["scan_bytes"]
    kvw_b = M["kv_bytes_per_token"] + nl * M["head_dim"]          # append global KV (all layers) and one SWA entry per layer
    eng_b = M["engram_lookups"] * M["engram_row_bytes"] * engram_hit   # hit rows come from the HBM cache
    bw = bw or bw_bytes(rate)
    # stripe efficiency of the weight bytes (busiest pseudo-channel against the mean)
    if stripe:
        num = den = 0.0
        for (_, r, c, k, n) in matrices():
            wb = r * c * (rb if k == "expert" else b_dense) / 8
            w = wb * (M["k"] if k == "expert" else 1)
            num += w
            den += w / stripe_eff(r, c)
        eff = num / den
    else:
        eff = 1.0
    wbytes = routed_b + dense_b + head_b
    bytes_total = wbytes / eff + emb_b + kv_b + kvw_b + eng_b
    t_mem = bytes_total / (BW_USE * bw)
    # lane-cycles: one weight bit-plane per lane per cycle
    lc_routed = routed_p * (rb - SCALE_BITS / (group or SCALE_GROUP))
    lc_dense = dense_p * b_dense
    lc_head = M["head_params"] * 8
    lc_att = at["swa_lc"] + at["topk_lc"] + at["idx_lc"]
    lc_total = lc_routed + lc_dense + lc_head + lc_att
    lanes_bw = BW_USE * bw * 8 / CLOCK_HZ / UTIL                  # lanes that keep up with 0.8 x bandwidth
    lanes_nl = lc_total / (t_mem * CLOCK_HZ * UTIL)               # lanes that also absorb attention and indexer work
    return {"mix": mx, "read_bits": rb, "stripe_eff": eff, "bytes": {"routed experts": routed_b, "dense block": dense_b, "output head": head_b,
            "embedding row": emb_b, "KV read (SWA + top-k + indexer scan)": kv_b, "KV write": kvw_b, "Engram rows from the HBM cache": eng_b},
            "weight_bytes": wbytes, "bytes_total": bytes_total, "bytes_total_ideal_stripe": wbytes + emb_b + kv_b + kvw_b + eng_b,
            "t_mem": t_mem, "tps_mem": 1.0 / t_mem, "lc": {"routed": lc_routed, "dense": lc_dense, "head": lc_head, "attention and indexer": lc_att},
            "lc_total": lc_total, "lanes_bw": lanes_bw, "lanes_nl": lanes_nl, "att": at, "nl": nl}


DESIGN_LANES_PER_PC = None


def design_lanes():
    """One lane count for all headline cases: the largest `lanes_nl` of the cases, rounded up to a multiple of 64 lanes per pseudo-channel."""
    global DESIGN_LANES_PER_PC
    if DESIGN_LANES_PER_PC is None:
        need = max(decode(b, lc, sk)["lanes_nl"] for b in (4, 8) for lc in ("all40", "dec20") for sk in ("uniform", "zipf"))
        DESIGN_LANES_PER_PC = int(math.ceil(need / HBM["pcs"] / 64) * 64)
    return DESIGN_LANES_PER_PC * HBM["pcs"]


def with_engram(res, lat_us, hit, hide_layers=1, lookups=None):
    """Token time with Engram: rows are issued when the previous token is sampled, the layer-1 result is needed `hide_layers` layers
    later (the layer-14 result 14 layers later). A stall happens only if at least one of the rows misses the HBM cache."""
    lookups = lookups or M["engram_lookups"]
    t_layer = res["t_mem"] / res["nl"] if res["nl"] else 0
    lat = lat_us * 1e-6
    stall1 = max(0.0, lat - hide_layers * t_layer)
    stall14 = max(0.0, lat - (14 - 1 + hide_layers) * t_layer)
    p_miss = 1.0 - hit ** lookups
    t = res["t_mem"] + p_miss * (stall1 + stall14)
    reads = (1.0 / t) * lookups * (1.0 - hit)
    return {"t": t, "tps": 1.0 / t, "stall_us": stall1 * 1e6, "p_miss": p_miss, "reads_per_s": reads}


def limit_of(res, lanes, eng=None):
    t_lane = res["lc_total"] / (lanes * CLOCK_HZ * UTIL)
    cands = {"HBM bandwidth": res["t_mem"], "lanes": t_lane}
    if eng:
        cands["Engram latency"] = eng["t"]
    name = max(cands, key=cands.get)
    return name, max(cands.values())


# ------------------------------------------------------------------------------------------------ capacity
def capacity(b_dense=4, ctx=M["max_ctx"], act_gb=0.064, group=None):
    total = HBM["stacks"] * HBM["gb_per_stack"] * GB
    mx = mix(b_dense, group=group)
    swa = M["layers"] * M["swa"] * M["head_dim"]
    rows = [("routed experts", mx["routed_gb"] * GB), ("dense block", mx["dense_gb"] * GB), ("embedding and output head", mx["head_gb"] * GB),
            (f"global KV ({ctx} tokens x 890 B)", M["kv_bytes_per_token"] * ctx), ("sliding-window KV (40 x 128 x 512 B, FP8)", swa),
            ("activations, state, indexer scratch (ESTIMATE reserve)", act_gb * GB)]
    used = sum(v for _, v in rows)
    return rows, total, total - used


def engram_cache(spare_bytes):
    rows = spare_bytes / M["engram_row_bytes"]
    return rows, rows / sum(M["engram_rows"])


# ------------------------------------------------------------------------------------------------ die, power, cost, prefill
def floorplan(gap=None, phy_depth=None):
    s, g, m = DIE["stack_mm"], gap if gap is not None else DIE["gap_mm"], DIE["margin_mm"]
    pd = DIE["phy_depth_mm"] if phy_depth is None else phy_depth
    h = 2 * s + g + pd                    # left and right edges hold two stacks each; the top stack's PHY strip adds its depth
    w = s + 2 * m
    die = h * w
    iw = s + g + w + g + s + 2 * DIE["interposer_margin_mm"]
    ih = h + g + s + 2 * DIE["interposer_margin_mm"]
    return {"die_h": h, "die_w": w, "die_mm2": die, "interposer_w": iw, "interposer_h": ih, "interposer_mm2": iw * ih,
            "die_usd": die * DIE["wafer_usd_per_mm2"], "stack_mm2": HBM["stacks"] * s * s}


def lane_area_mm2(lanes):
    unit = X.unit_area_per_pdk()
    a = unit["sky130A"][128]["area_um2"] / 128                       # 2332 um2 per lane at 130 nm (MEASURED)
    return lanes * a * X.EST["die_overhead"] / X.EST["node_density_gain"] / 1e6


V_SKY, V_NODE = 1.8, 0.75     # sky130 core supply (PDK); 0.75 V for the assumed 5 nm class node (ESTIMATE)


def power(bw_used_bytes, pj=None, logic_factor=1.0, lanes=None):
    bits = bw_used_bytes * 8
    lo, mid, hi = (bits * p * 1e-12 for p in HBM["pj_per_bit"])
    idle = tuple(HBM["stacks"] * w for w in HBM["idle_w_per_stack"])
    unit = X.load_measure("moe_unit_sky130A")
    per_lane_w_per_hz = unit["stages"]["sta"]["metrics"]["power_total_w"] / 8 / (1e9 / unit["clock_period_ns"])   # OpenSTA, default activity: weak
    lanes = lanes or design_lanes()
    lane_w = per_lane_w_per_hz * CLOCK_HZ * lanes                                          # at 130 nm and 1.8 V: an upper bound, not a prediction
    node = (V_NODE / V_SKY) ** 2 / math.sqrt(X.EST["node_density_gain"])                 # CV^2: supply squared, capacitance with the linear dimension
    return {"hbm_lo": lo, "hbm_mid": mid, "hbm_hi": hi, "idle_lo": idle[0], "idle_hi": idle[1], "logic_unscaled_w": lane_w,
            "logic_w": lane_w * node * logic_factor, "node_factor": node}


def thermal(p_w, t_amb=35.0, stack_rise=15.0):
    """Allowed junction-to-ambient resistance of the cooler, for a DRAM limit of 105 C. `stack_rise` is the rise inside the stack (not known)."""
    return (HBM["tj_max_c"] - stack_rise - t_amb) / p_w


def bill(price_idx=1, pkg_idx=1, logic_mm2=None):
    fp = floorplan()
    die = logic_mm2 if logic_mm2 is not None else fp["die_mm2"]
    hbm = HBM["stacks"] * X.USER["hbm3e"]["usd"][price_idx]
    pkg = X.USER["package_usd"][pkg_idx]
    oth = X.USER["other_usd"]
    si = die * DIE["wafer_usd_per_mm2"]
    return {"hbm": hbm, "package": pkg, "other": oth, "die": si, "total": hbm + pkg + oth + si}


def prefill(b_dense=4, lanes=None, rep=1, ctx=1000, layers=20, replay=128, skew="uniform", dense_prefill_share=0.5, avg=AVG_BITS):
    """Prefill token/s of the lane array when each weight bit-plane is applied to `rep` tokens at once (token replication of the lanes).
    Compute bound: a lane does one bit x one activation per cycle, so lane-cycles per token do not fall with the chunk size."""
    mx = mix(b_dense, avg=avg)
    lanes = lanes or design_lanes()
    rb = read_bits(mx, skew)
    routed = M["k"] * M["expert_params"] * layers * (rb - SCALE_BITS / SCALE_GROUP)
    dense = DENSE_G * dense_prefill_share * b_dense
    # attention of the encoder layers at the mean position ctx/2 (SWA: 20 layers; top-k: layers 2..19; indexer: layers 2, 8, 14)
    p = ctx / 2
    att = 2 * M["heads"] * M["head_dim"] * (M["swa"] * layers * 8 + M["idx_topk"] * (layers - 2) * 4)
    att += M["idx_heads"] * M["idx_dim"] * (p / M["block"] + min(p, M["cand_blocks"] * M["block"])) * 3 * 4
    lc = routed + dense + att
    tps = lanes * rep * CLOCK_HZ * UTIL / lc
    # memory check for a chunk of C tokens: distinct experts touched
    return {"lc_per_token": lc, "tps": tps, "lanes": lanes * rep, "routed_lc": routed, "dense_lc": dense, "att_lc": att}


def chunk_memory(chunk, b_dense=4, layers=20, bw=None):
    mx = mix(b_dense)
    uniq = M["n_exp"] * (1 - (1 - M["k"] / M["n_exp"]) ** chunk)
    byt = layers * uniq * M["expert_params"] * mx["b_routed"] / 8 + DENSE_G * 0.5 * b_dense / 8
    return uniq, byt, byt / (BW_USE * (bw or bw_bytes()))


def ttft(prompt, b_dense=4, rep=1, ctx_hint=None, replay=128):
    pf = prefill(b_dense, rep=rep, ctx=prompt)
    t = prompt / pf["tps"]
    # bounded replay of the last 128 tokens through the decoder half (about the same lane-cycles per token as the encoder half)
    t_replay = replay / pf["tps"]
    return t, t_replay, pf


# ------------------------------------------------------------------------------------------------ tables
def fmt_g(x, nd=2):
    return f"{x / GB:.{nd}f}"


def tbl(header, rows):
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


CASES = [(b, lc, sk) for b in (4, 8) for lc in ("all40", "dec20") for sk in ("uniform", "zipf")]
CASE_NAME = {"all40": "all 40 layers", "dec20": "decoder 20 layers", "uniform": "uniform", "zipf": "Zipf 1"}
NOMINAL = (4, "all40", "uniform")


def t_params():
    rows = [("routed experts", f"40 x 384 x 3 x 5120 x 2304", f"{M['routed_params'] / GB:.2f}", "derived from config.json (the third-party card gives 543.6)"),
            ("dense block (attention, indexer, routers, shared experts, mHC)", "vLLM storage table", f"{DENSE_G / GB:.2f}", "THIRD-PARTY"),
            ("embedding", "129,280 x 5,120", f"{M['head_params'] / GB:.3f}", "derived"),
            ("output head (untied)", "129,280 x 5,120", f"{M['head_params'] / GB:.3f}", "derived"),
            ("sum of the three groups", "", f"{(M['routed_params'] + DENSE_G + 2 * M['head_params']) / GB:.2f}", f"against the published backbone of {BACKBONE_G / GB:.0f}"),
            ("Engram (two tables, FP8)", "(384,006,168 + 384,016,682) x 256", f"{M['engram_params'] / GB:.2f}", "derived; 196 in the card"),
            ("one routed expert", "3 x 5120 x 2304", f"{M['expert_params'] / 1e6:.2f} M", "derived"),
            ("routed parameters read per token, 40 layers", "6 x 35.39 M x 40", f"{M['k'] * M['expert_params'] * 40 / GB:.2f}", "derived"),
            ("routed parameters read per token, 20 layers", "6 x 35.39 M x 20", f"{M['k'] * M['expert_params'] * 20 / GB:.2f}", "derived")]
    return ["item", "arithmetic or source", "G parameters", "tag"], rows


def t_dense_split():
    rows = []
    tot = 0
    for (name, r, c, k, n) in matrices():
        if k != "dense":
            continue
        p = r * c * n
        tot += p
        u, ks = stripe_units(r, c)
        rows.append((name, f"{r} x {c}", n, f"{p / 1e6:.1f}", f"{stripe_eff(r, c):.3f}", "K-split" if ks else "row"))
    rows.append(("listed dense total", "", "", f"{tot / 1e6:.1f}", "", ""))
    rows.append(("not listed (7.4 G minus listed)", "", "", f"{(DENSE_G - tot) / 1e6:.1f}", "", "unexplained: not in the sources"))
    for (name, r, c, k, n) in matrices():
        if k == "expert":
            rows.append((name + " (one expert)", f"{r} x {c}", "6 per layer", f"{r * c / 1e6:.1f}", f"{stripe_eff(r, c):.3f}", "row"))
    return ["matrix (ESTIMATE of the split)", "rows x columns", "layers", "M parameters (all layers)", "stripe efficiency", "striping"], rows


def t_mix():
    rows = []
    for g in (128, 32):
        for b in (4, 8):
            m = mix(b, group=g)
            rows.append((g, b, f"{m['b_routed']:.3f}", f"{100 * m['f2']:.1f} %", f"{100 * m['f4']:.1f} %", f"{m['routed_gb']:.1f}", f"{m['dense_gb']:.2f}",
                         f"{m['head_gb']:.2f}", f"{m['routed_gb'] + m['dense_gb'] + m['head_gb']:.1f}"))
    return ["scale group (weights)", "b_dense", "routed average, effective bits", "experts at 2 bits", "experts at 4 bits", "routed GB", "dense GB", "embedding + head GB", "sum GB"], rows


def t_capacity():
    rows = []
    for ctx, name in ((M["max_ctx"], "1,048,576"), (131072, "131,072")):
        for b in (4, 8):
            items, total, spare = capacity(b, ctx)
            r_, frac = engram_cache(spare)
            rows.append((name, b, *[f"{v / GB:.2f}" for _, v in items], f"{total / GB:.0f}", f"{spare / GB:.2f}", f"{r_ / 1e6:.1f} M", f"{100 * frac:.2f} %"))
    h = ["context", "b_dense", "routed GB", "dense GB", "emb + head GB", "global KV GB", "SWA KV GB", "reserve GB", "HBM GB", "spare GB",
         "Engram rows that fit", "share of the 768 M rows"]
    return h, rows


def t_headline():
    lanes = design_lanes()
    rows = []
    for (b, lc, sk) in CASES:
        r = decode(b, lc, sk)
        lim, t = limit_of(r, lanes)
        rows.append((b, CASE_NAME[lc], CASE_NAME[sk], f"{r['read_bits']:.3f}", f"{r['bytes_total'] / GB:.2f}", f"{1 / t:.0f}", lim,
                     f"{r['lanes_nl'] / 1e3:.1f} k"))
    return ["b_dense", "decode layers", "routing", "average read bits (routed)", "GB per token", "token/s (128 k context, Engram not included)", "limit", "lanes needed"], rows


def t_bytes():
    rows = []
    comps = None
    for (b, lc, sk) in CASES:
        r = decode(b, lc, sk)
        comps = list(r["bytes"].keys())
        rows.append((b, CASE_NAME[lc], CASE_NAME[sk], *[f"{r['bytes'][c] / MB:.1f}" for c in comps], f"{r['weight_bytes'] / MB:.1f}",
                     f"{r['stripe_eff']:.3f}", f"{r['bytes_total'] / MB:.1f}"))
    return ["b_dense", "decode layers", "routing", *[c + " MB" for c in comps], "weights MB", "stripe efficiency", "total MB (with stripe loss)"], rows


def t_context():
    rows = []
    for ctx in (1024, 16384, 131072, M["max_ctx"]):
        for sf in (1.0, 0.0):
            r = decode(*NOMINAL, ctx=ctx, scan_factor=sf)
            rows.append((ctx, "whole global KV scanned once" if sf else "no scan (top-k only)", f"{r['bytes']['KV read (SWA + top-k + indexer scan)'] / MB:.1f}",
                         f"{r['bytes_total'] / GB:.3f}", f"{r['tps_mem']:.0f}"))
    return ["context tokens", "indexer scan bound", "KV read MB per token", "GB per token", "token/s (HBM)"], rows


def t_rate():
    rows = []
    for rate in (8.4, 9.2, 9.6):
        r = decode(*NOMINAL, rate=rate)
        lanes = BW_USE * bw_bytes(rate) * 8 / CLOCK_HZ / UTIL
        rows.append((rate, f"{bw_bytes(rate) / 1e12:.3f}", f"{BW_USE * bw_bytes(rate) / 1e12:.3f}", f"{r['tps_mem']:.0f}", f"{lanes / 1e3:.1f} k",
                     f"{reference_tps(bw=bw_bytes(rate)):.0f}"))
    return ["Gb/s per pin", "TB/s peak", "TB/s at 80 %", "token/s, nominal case (HBM)", "lanes for the weight stream", "reference case (16 G at 2.5 bits)"], rows


def t_steps():
    """Per-token dataflow of the nominal case (b_dense 4, all 40 layers, uniform): bytes and lane-cycles per step."""
    b = NOMINAL[0]
    r = decode(*NOMINAL)
    rb = r["read_bits"]
    at = r["att"]
    rows = []
    n = 0

    def add(step, count, bytes_, lc, note=""):
        nonlocal n
        n += 1
        rows.append((n, step, count, f"{bytes_ / MB:.3f}", f"{lc / 1e6:.2f}", note))

    add("embedding row (one row of the 129,280 x 5,120 table, 8 bits)", "1", M["d"], 0, "read by the sequencer, no lanes")
    for (name, rr, cc, k, cnt) in matrices():
        if k == "dense":
            p = rr * cc * cnt
            add(f"{name}: matrix-vector", f"{cnt} layers", p * b / 8, p * b)
        elif name == "expert gate+up":
            p = rr * cc * M["k"] * cnt
            add("routed experts, gate and up (6 per layer)", "40 layers", p * rb / 8, p * (rb - SCALE_BITS / SCALE_GROUP), "router picks 6 of 384")
        else:
            p = rr * cc * M["k"] * cnt
            add("routed experts, down (6 per layer)", "40 layers", p * rb / 8, p * (rb - SCALE_BITS / SCALE_GROUP))
    add("dense block not listed above (7.4 G minus listed)", "-", (DENSE_G - listed_dense_params()) * b / 8, (DENSE_G - listed_dense_params()) * b, "unexplained part of the 7.4 G")
    add("sliding-window attention, QK and PV, 64 heads x 512 x 128 entries (FP8 KV)", "40 layers", at["swa_bytes"], at["swa_lc"], "ESTIMATE")
    add("top-k attention, 512 selected entries (FP4 KV)", "38 layers", at["topk_bytes"], at["topk_lc"], "ESTIMATE")
    add("indexer: 32 heads x 128, two stages, scan of the global KV (128 k context)", "8 layers", at["scan_bytes"], at["idx_lc"], "ESTIMATE; bytes are the upper bound")
    add("KV append (global 890 B plus one SWA entry per layer)", "40 layers", r["bytes"]["KV write"], 0, "HBM write")
    add("output head: 129,280 x 5,120 at 8 bits", "1", M["head_params"], M["head_params"] * 8)
    add("Engram: 48 rows of 256 B from flash (not HBM at hit rate 0)", "layers 1, 14", 0, 0, "latency, see 8")
    tot_b = sum(float(x[3]) for x in rows)
    tot_lc = sum(float(x[4]) for x in rows)
    rows.append(("", "total (before stripe loss)", "", f"{tot_b:.1f}", f"{tot_lc:.1f}", ""))
    rows.append(("", "elementwise operations outside the lanes (norm, mHC, SwiGLU, softmax, RoPE, sampling)", "", "0", f"{elementwise_ops('all40') / 1e6:.1f} M ops", "ESTIMATE, vector unit"))
    return ["#", "step", "repeats", "MB read from HBM", "M lane-cycles", "note"], rows


def t_open():
    """Cost of opening rows: streaming a record from one pseudo-channel."""
    pcs = HBM["pcs"]
    rate = PC_BITS / 8 * HBM["rate_gbps"]                              # bytes per ns per pseudo-channel at peak: 36.8
    row_b = HBM["row_bytes_per_pc"]
    t_row = row_b / rate
    sup = row_b * HBM["bank_groups"]
    t_sup = sup / rate
    mx = mix(4)
    recs = [("expert gate+up, 2-bit", 2 * M["inter"] * M["d"], 2.0625), ("expert gate+up, 4-bit", 2 * M["inter"] * M["d"], 4.0625),
            ("expert down, 2-bit", M["inter"] * M["d"], 2.0625), ("expert down, 4-bit", M["inter"] * M["d"], 4.0625),
            ("q_down, 4-bit", M["q_lora"] * M["d"], 4.0), ("router, 8-bit", M["n_exp"] * M["d"], 8.0), ("kv_down, 4-bit", M["kv_ch"] * M["d"], 4.0)]
    rows = []
    for name, w, bits in recs:
        per_pc = w * bits / 8 / pcs
        rows.append((name, f"{w * bits / 8 / 1e6:.2f}", f"{per_pc / 1e3:.1f}", f"{per_pc / sup:.1f}", f"{per_pc / rate / 1e3:.2f}",
                     f"{HBM['tRC_ns'] / (per_pc / rate) * 100:.2f} %"))
    h = ["record", "MB", "KB per pseudo-channel", "superrows (4 banks x 1 KiB) per pseudo-channel", "stream time us at 36.8 GB/s per pseudo-channel",
         "one exposed tRC as a share of the stream time"]
    return h, rows, {"t_row_ns": t_row, "t_sup_ns": t_sup, "rate_B_per_ns": rate}


def t_open_main():
    h, rows, _ = t_open()
    return h, rows


def t_open_facts():
    _, _, f = t_open()
    rows = [("pseudo-channel peak", f"32 DQ x {HBM['rate_gbps']} Gb/s / 8", f"{f['rate_B_per_ns']:.1f} GB/s"),
            ("one 32 B access", "32 / 36.8", f"{32 / f['rate_B_per_ns']:.2f} ns"),
            ("one 1 KiB row streams in", "1024 / 36.8", f"{f['t_row_ns']:.1f} ns"),
            ("tRC", "THIRD-PARTY", f"{HBM['tRC_ns']:.0f} ns"),
            ("one bank alone: share of peak", "27.8 / 45", f"{f['t_row_ns'] / HBM['tRC_ns']:.2f}"),
            ("banks needed open in turn to hide tRC", "ceil(45 / 27.8)", f"{math.ceil(HBM['tRC_ns'] / f['t_row_ns'])}"),
            ("tCCD_L, same bank group", "THIRD-PARTY", f"{HBM['tCCD_L_ns']} ns"),
            ("bank groups read in turn", "ceil(2.5 / 0.87)", f"{math.ceil(HBM['tCCD_L_ns'] / (32 / f['rate_B_per_ns']))}; 4 used"),
            ("one superrow (4 groups x 1 KiB) streams in", "4096 / 36.8", f"{f['t_sup_ns']:.0f} ns"),
            ("ACT commands per pseudo-channel and us, next bank opened ahead", "1000 / 111", f"{1000 / f['t_sup_ns'] * 4:.0f}")]
    return ["quantity", "arithmetic", "value"], rows


def t_engram():
    nom = decode(*NOMINAL)
    rows = []
    for lat in (40, 80, 160):
        for hit in (0.0, 0.5, 0.9, 0.99):
            for hide in (1, 2):
                e = with_engram(nom, lat, hit, hide)
                rows.append((lat, f"{hit:.2f}", hide, f"{e['p_miss'] * 100:.1f} %", f"{e['stall_us']:.0f}", f"{e['tps']:.0f}",
                             f"{100 * (e['tps'] / nom['tps_mem'] - 1):+.1f} %", f"{e['reads_per_s'] / 1e3:.1f} k"))
    return ["flash latency us", "row hit rate", "layers of compute before the layer-1 result is needed", "token that waits (at least one miss of 48)",
            "stall per waiting token us", "token/s", "against no Engram", "flash reads per s"], rows


def t_engram_facts():
    nom = decode(*NOMINAL)
    tl = nom["t_mem"] / nom["nl"]
    rows = [("rows per token", "2 layers x 3 orders x 8 heads", f"{M['engram_lookups']}"),
            ("bytes per row", "256 per head, FP8", f"{M['engram_row_bytes']}"),
            ("bytes per token if all rows are read", "48 x 256", f"{M['engram_lookups'] * M['engram_row_bytes']}"),
            ("flash read unit", "NVMe 4 KiB page (ESTIMATE)", "4096 B, 16 x amplification"),
            ("rows in both tables", "384,006,168 + 384,016,682", f"{sum(M['engram_rows']):,}"),
            ("time of one layer, nominal case", f"{nom['t_mem'] * 1e6:.0f} us / 40", f"{tl * 1e6:.1f} us"),
            ("flash reads per s at hit rate 0, nominal token/s", "48 x token/s", f"{48 * nom['tps_mem'] / 1e3:.1f} k (a drive does about 1.0 M/s, ESTIMATE of section 12)")]
    return ["quantity", "arithmetic", "value"], rows


def t_lanes():
    lanes = design_lanes()
    rows = [("lanes that keep up with 0.8 x bandwidth (weight stream)", "0.8 x 5.888 TB/s x 8 / (1 GHz x 0.9275)", f"{BW_USE * bw_bytes() * 8 / CLOCK_HZ / UTIL / 1e3:.1f} k"),
            ("lanes per pseudo-channel in the design", f"rounded up to a multiple of 64 from the largest need", f"{DESIGN_LANES_PER_PC}"),
            ("lanes in the design", f"160 x {DESIGN_LANES_PER_PC}", f"{lanes / 1e3:.1f} k"),
            ("cell area at the assumed node", "lanes x 2332 um2 / 0.62 / 129", f"{lane_area_mm2(lanes):.2f} mm2")]
    for (b, lc, sk) in ((4, "all40", "uniform"), (8, "all40", "uniform"), (4, "dec20", "uniform")):
        r = decode(b, lc, sk)
        rows.append((f"lanes needed, b_dense {b}, {CASE_NAME[lc]}, {CASE_NAME[sk]}", "lane-cycles / (token time x 1 GHz x 0.9275)", f"{r['lanes_nl'] / 1e3:.1f} k"))
    return ["quantity", "arithmetic", "value"], rows


def t_lanecycles():
    rows = []
    for (b, lc, sk) in ((4, "all40", "uniform"), (8, "all40", "uniform"), (4, "dec20", "uniform")):
        r = decode(b, lc, sk)
        rows.append((b, CASE_NAME[lc], *[f"{v / 1e9:.2f}" for v in r["lc"].values()], f"{r['lc_total'] / 1e9:.2f}",
                     f"{100 * r['lc']['attention and indexer'] / r['lc_total']:.1f} %"))
    return ["b_dense", "decode layers", "routed G lane-cycles", "dense G", "head G", "attention and indexer G", "total G", "attention share"], rows


def t_die():
    fp = floorplan()
    fp3 = floorplan(phy_depth=3.0)
    lanes = design_lanes()
    rows = [("left edge: stacks S1, S2", "2 x 11 + 1 gap", f"{fp['die_h']:.0f} mm edge"),
            ("right edge: stacks S3, S4", "2 x 11 + 1 gap", f"{fp['die_h']:.0f} mm edge"),
            ("top edge: stack S5", "11 + 2 x 0.5 margin", f"{fp['die_w']:.0f} mm edge"),
            ("bottom edge", "flash, host, power", "no stack"),
            ("die, beachfront minimum (PHY depth not known, 0 here)", f"{fp['die_h']:.0f} x {fp['die_w']:.0f}", f"{fp['die_mm2']:.0f} mm2"),
            ("die if the top PHY strip is 3 mm deep (illustration only)", f"{fp3['die_h']:.0f} x {fp3['die_w']:.0f}", f"{fp3['die_mm2']:.0f} mm2"),
            ("lane array", f"{lanes / 1e3:.1f} k lanes", f"{lane_area_mm2(lanes):.2f} mm2"),
            ("lanes as a share of the die", "", f"{100 * lane_area_mm2(lanes) / fp['die_mm2']:.2f} %"),
            ("five stacks", "5 x 11 x 11", f"{fp['stack_mm2']:.0f} mm2"),
            ("interposer (die, stacks, 1 mm gaps, 2 mm margin)", f"{fp['interposer_w']:.0f} x {fp['interposer_h']:.0f}", f"{fp['interposer_mm2']:.0f} mm2"),
            ("interposer limit of CoWoS-S, THIRD-PARTY", "3.3 x reticle", "about 2700 mm2"),
            ("die cost at the section-12 price", f"{fp['die_mm2']:.0f} x 0.35", f"{fp['die_usd']:.0f} USD"),
            ("data bumps, 5 x 1024 DQ", "", "5120"),
            ("area of the data bumps alone at 55 um pitch", "5120 x 0.055^2", f"{5120 * 0.055 ** 2:.1f} mm2"),
            ("data-bump rows of one stack along an 11 mm edge", "1024 / (11 / 0.055)", f"{1024 / (11 / 0.055):.1f} rows at least")]
    return ["item", "arithmetic", "value"], rows


def t_power():
    rows = []
    for name, used in (("0.8 x peak (every headline case is HBM-limited, so this is the bandwidth in use)", BW_USE * bw_bytes()),):
        p = power(used)
        for label, lw in (("scaled x1", p["logic_w"]), ("scaled x3", 3 * p["logic_w"]), ("not scaled (130 nm, 1.8 V)", p["logic_unscaled_w"])):
            tot = [p["hbm_lo"] + p["idle_lo"] + lw, p["hbm_mid"] + p["idle_lo"] + lw, p["hbm_hi"] + p["idle_hi"] + lw]
            rows.append((name, f"{used / 1e12:.2f}", f"{p['hbm_lo']:.0f} / {p['hbm_mid']:.0f} / {p['hbm_hi']:.0f}", f"{p['idle_lo']:.0f} to {p['idle_hi']:.0f}",
                         f"{lw:.1f} ({label})", f"{tot[0]:.0f} / {tot[1]:.0f} / {tot[2]:.0f}", f"{thermal(tot[1]):.2f}"))
    return ["bandwidth used", "TB/s", "HBM read W at 2.5 / 3.44 / 4 pJ per bit", "HBM idle W", "logic W",
            "total W (low / mid / high)", "cooler resistance allowed, K/W (mid; 35 C ambient, 15 C rise in the stack)"], rows


def t_power_facts():
    p = power(1.0)
    rows = [("demonstrator power per lane and Hz", "1.79 mW / 8 lanes / 16.1 MHz (OpenSTA, default activity)", f"{p['logic_unscaled_w'] / design_lanes() / CLOCK_HZ * 1e12:.1f} pW/Hz"),
            ("lanes at 1 GHz, no node scaling", f"{design_lanes() / 1e3:.1f} k lanes", f"{p['logic_unscaled_w']:.0f} W"),
            ("node factor", "(0.75 / 1.8)^2 / sqrt(129)", f"{p['node_factor']:.4f}"),
            ("lanes at 1 GHz, scaled", "", f"{p['logic_w']:.1f} W")]
    return ["quantity", "arithmetic", "value"], rows


def t_prefill():
    rows = []
    for b in (4, 8):
        for rep in (1, 2, 4, 8):
            lanes = design_lanes() * rep
            p1k = ttft(1000, b, rep)
            p100k = ttft(100000, b, rep)
            pf = p1k[2]
            rows.append((b, rep, f"{lanes / 1e3:.0f} k", f"{lane_area_mm2(lanes):.1f}", f"{pf['lc_per_token'] / 1e9:.1f}", f"{pf['tps']:.0f}",
                         f"{p1k[0] + p1k[1]:.2f}", f"{p100k[0] + p100k[1]:.1f}"))
    return ["b_dense", "token replication of the lanes", "lanes", "lane area mm2", "G lane-cycles per token", "prefill token/s", "time to first token, 1 k prompt, s",
            "100 k prompt, s"], rows


def t_prefill_mem():
    rows = []
    for c in (32, 128, 512, 2048):
        u, byt, t = chunk_memory(c)
        pf = prefill(4)
        rows.append((c, f"{u:.0f}", f"{byt / GB:.1f}", f"{t * 1e3:.1f}", f"{c / pf['tps'] * 1e3:.0f}", "lanes" if c / pf["tps"] > t else "HBM"))
    return ["chunk tokens", "distinct experts per layer (of 384)", "GB read per chunk (20 encoder layers)", "HBM time ms", "lane time ms (1 x lanes)", "limit"], rows


def t_start():
    mx = mix(4)
    t_load = mx["total_gb"] / FLASH_GBS
    rows = [("backbone to load", "552 G x 2.5 / 8", f"{mx['total_gb']:.1f} GB"),
            ("flash rate", "ESTIMATE of section 12", f"{FLASH_GBS:.0f} GB/s"),
            ("load time", "172.5 / 14", f"{t_load:.1f} s"),
            ("Engram on flash, not loaded", "196.6 GB FP8", "0 s"),
            ("flash capacity needed (backbone + Engram, one copy each)", "172.5 + 196.6", f"{mx['total_gb'] + M['engram_params'] / GB:.0f} GB"),
            ("PCIe 5.0 x4 raw, one direction", "4 x 32 GT/s / 8 x 128/130", f"{4 * 32 / 8 * 128 / 130:.1f} GB/s (the 14 GB/s of the drive is below it)")]
    return ["quantity", "arithmetic", "value"], rows


def t_cost():
    rows = []
    for name, pi, gi in (("low", 0, 0), ("mid", 1, 1), ("high", 2, 2)):
        b = bill(pi, gi)
        rows.append((name, f"{b['hbm']:.0f}", f"{b['package']:.0f}", f"{b['other']:.0f}", f"{b['die']:.0f}", f"{b['total']:.0f}", f"{b['total'] - X.USER['budget_usd']:+.0f}"))
    b0 = bill(1, 1, logic_mm2=lane_area_mm2(design_lanes()))
    rows.append(("mid, die as small as the lanes (not buildable: no beachfront)", f"{b0['hbm']:.0f}", f"{b0['package']:.0f}", f"{b0['other']:.0f}", f"{b0['die']:.2f}",
                 f"{b0['total']:.0f}", f"{b0['total'] - X.USER['budget_usd']:+.0f}"))
    return ["price case", "5 HBM3E USD", "package USD", "board, flash, power, enclosure USD", "logic die USD", "total USD", "against 3,500"], rows


def t_gap():
    rows = []
    for g in (0.5, 1.0, 2.0):
        fp = floorplan(gap=g)
        b = fp["die_usd"] + 2250 + 800 + 400
        rows.append((g, f"{fp['die_mm2']:.0f}", f"{fp['interposer_mm2']:.0f}", f"{fp['die_usd']:.0f}", f"{b:.0f}"))
    return ["stack-to-stack gap mm (ESTIMATE)", "die mm2", "interposer mm2", "die USD", "mid total USD"], rows


def t_ident():
    rows = [("reference case", "0.8 x 5.9 TB/s / (16 G x 2.5 / 8 = 5.0 GB)", f"{reference_tps():.1f}"),
            ("same with the 9.2 Gb/s bandwidth", "0.8 x 5.888 TB/s / 5.0 GB", f"{reference_tps(bw=bw_bytes()):.1f}"),
            ("nominal case of this note", "see the headline table", f"{decode(*NOMINAL)['tps_mem']:.0f}")]
    return ["case", "arithmetic", "token/s"], rows


TABLES = {
    "params": ("Model parameters", t_params), "dense_split": ("Dense block split", t_dense_split), "mix": ("Precision mix", t_mix),
    "capacity": ("Capacity map", t_capacity), "headline": ("Headline decode token/s", t_headline), "bytes": ("Bytes per token by component", t_bytes),
    "context": ("Context length", t_context), "rate": ("Pin rate", t_rate), "steps": ("Per-token dataflow", t_steps),
    "open_facts": ("Row opening, quantities", t_open_facts), "open": ("Row opening, records", t_open_main),
    "engram_facts": ("Engram quantities", t_engram_facts), "engram": ("Engram sensitivity", t_engram),
    "lanes": ("Lanes", t_lanes), "lanecycles": ("Lane-cycles", t_lanecycles), "die": ("Die and package", t_die), "gap": ("Stack gap", t_gap),
    "power_facts": ("Logic power scaling", t_power_facts), "power": ("Power", t_power), "prefill": ("Prefill", t_prefill), "prefill_mem": ("Prefill chunk", t_prefill_mem), "start": ("Start-up", t_start),
    "cost": ("Cost", t_cost), "ident": ("Identity check", t_ident),
}


def render(name):
    h, rows = TABLES[name][1]()[:2]
    return tbl(h, rows)


def key_values():
    nom = decode(*NOMINAL)
    lanes = design_lanes()
    return {"nominal_tps_hbm": nom["tps_mem"], "nominal_gb_per_token": nom["bytes_total"] / GB, "reference_tps": reference_tps(),
            "design_lanes": lanes, "headline": {f"b{b}_{lc}_{sk}": decode(b, lc, sk)["tps_mem"] for (b, lc, sk) in CASES}}


BLOCK = re.compile(r"<!-- table:(\w+) -->\n(.*?)\n?<!-- /table:\1 -->", re.S)


def sync_note(path):
    text = Path(path).read_text()
    out = BLOCK.sub(lambda m: f"<!-- table:{m.group(1)} -->\n{render(m.group(1))}\n<!-- /table:{m.group(1)} -->", text)
    Path(path).write_text(out)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--sync-note", metavar="FILE")
    a = ap.parse_args()
    if a.sync_note:
        sync_note(a.sync_note)
        return
    if a.json:
        out = {"values": key_values(), "tables": {}}
        for n, (title, fn) in TABLES.items():
            h, rows = fn()[:2]
            out["tables"][n] = {"title": title, "header": h, "rows": rows}
        print(json.dumps(out, indent=1))
        return
    for n, (title, fn) in TABLES.items():
        print(f"### {title} ({n})\n")
        print(render(n))
        print()


if __name__ == "__main__":
    main()
