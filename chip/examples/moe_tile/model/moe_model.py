"""Golden model of the tiny quantized mixture-of-experts of docs/moe-tile.md, bit exact at 2, 4 and 8 bits.

Pure Python 3, standard library only, no floating point in the model arithmetic (floats only in the table generators of
moe_ops and in the synthetic routing trace of moe_cache). Usage:

    uv run python chip/examples/moe_tile/model/moe_model.py gen --seed 1 --out chip/examples/moe_tile/data
    uv run python chip/examples/moe_tile/model/moe_model.py rom            # chip/examples/moe_unit/rtl/moe_tables.v
    uv run python chip/examples/moe_tile/model/moe_model.py report --seed 1 # usage histograms and cache numbers

From Python: add this folder to sys.path and `import moe_model`.

How the numbers are made (everything derives from the seed with the integer PRNG of moe_rng, one independent stream per
purpose, so a change in one place never moves the others):

- Integer weights of b bits (experts): the sum of twelve uniform 16-bit integers minus its mean is an integer with a
  standard deviation of 2^16 (Irwin-Hall); a right shift with round half up by 19-b gives a standard deviation of
  2^(b-3) (8 bits: 32, 4 bits: 2, 2 bits: 0.5); the result is clamped to the b-bit signed range (b = 2: -2..1; about 68 %
  of the 2-bit weights are 0). Stream (seed, "expert", b, layer, expert): W1 row-major (8 x 16), then W2 (16 x 8).
- Embedding rows and router weights: the same sum shifted by 11 (standard deviation 32), clamped to int8. The embedding
  table gets the mean EMBED_MEAN added (positive: the common direction the skewed router uses, see ROUTER). Stream
  (seed, "embed"), rows in order. It does not depend on the pattern or on b.
- Router, pattern `uniform`: eight rows of 16 per layer from stream (seed, "router", layer, expert), each row made
  exactly zero-sum (the remainder of sum/16 is subtracted spread over the first elements), so the component of the
  normalized activation along the common direction (all ones) cannot change a logit. Pattern `skewed`: the same rows;
  then the two "hot" experts of the layer (the first two of a PRNG shuffle of 0..7, stream (seed, "hot", layer)) get
  SKEW_BIAS added to every weight of their row (clamped to int8): their logits rise by about SKEW_BIAS * sum(xn) / 2^9,
  and sum(xn) is large because the embedding table has a positive mean. Nothing else differs between the patterns.
- Tokens: stream (seed, "tokens"), uniform over 0..15 (a prefix of a longer list is the shorter list).
- Shift calibration: see `calibrate_shift`.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import moe_ops as ops  # noqa: E402
from moe_cache import POLICIES, Control, hit_rate_table, simulate, simulate_routes, synthetic_routes  # noqa: E402
from moe_ops import D, F, L, N, S, T, V  # noqa: E402
from moe_rng import Rng  # noqa: E402

EMBED_MEAN = 32            # mean of the embedding table (int8), added to the standard-deviation-32 draw
SKEW_BIAS = 22             # added to every weight of the router row of a hot expert, pattern `skewed`
CAL_N = 128                # number of calibration input vectors
SAT_LIMIT_PERCENT = 2      # calibration: fewer than this percentage of outputs may saturate
PATTERNS = ("uniform", "skewed")
SLOW_LEN = {0: 0x1100, 1: 0x408, 2: 0x408, 3: 0x408}     # lines of the slow-memory image per tile (see gen)
EMBED_BASE = 0x1000


# ---- generators ---------------------------------------------------------------------------------------------------
def weight_matrix(rng, rows, cols, b):
    lo, hi = ops.wrange(b)
    return [[min(hi, max(lo, rng.normal(19 - b))) for _ in range(cols)] for _ in range(rows)]


def gen_embed(seed):
    rng = Rng(seed, "embed")
    return [[ops.clamp8(EMBED_MEAN + rng.normal(11)) for _ in range(D)] for _ in range(V)]


def gen_tokens(seed, n):
    rng = Rng(seed, "tokens")
    return [rng.below(V) for _ in range(n)]


def calibration_inputs(seed, n=CAL_N):
    """Fixed calibration inputs: n vectors of 16 int8 with mean 0 and standard deviation 32 (RMS 32, like the
    normalized activations xn of note 4.2 step 3). Stream (seed, "calib"); the same set serves every expert and b."""
    rng = Rng(seed, "calib")
    return [[ops.clamp8(rng.normal(11)) for _ in range(D)] for _ in range(n)]


def calibrate_shift(accs):
    """The smallest shift 0..31 such that fewer than SAT_LIMIT_PERCENT percent of the outputs saturate, i.e.
    RS(acc, sh) is outside [-128, 127] for fewer than 2 % of the accumulators `accs`."""
    for sh in range(32):
        sat = sum(1 for a in accs if ops.sat8(ops.rs(a, sh)) != ops.rs(a, sh))
        if sat * 100 < SAT_LIMIT_PERCENT * len(accs):
            return sh
    return 31


def make_expert(seed, b, layer, e, cal):
    """W1, W2 and the calibrated shifts of one expert. sh1: accumulators of W1 on the calibration inputs; sh2:
    accumulators of W2 on the SILU outputs (through sh1 and the SILU table) of that expert's W1 on the same inputs."""
    rng = Rng(seed, "expert", b, layer, e)
    W1 = weight_matrix(rng, F, D, b)
    W2 = weight_matrix(rng, D, F, b)
    acc1 = [[sum(w * x for w, x in zip(row, xv)) for row in W1] for xv in cal]
    sh1 = calibrate_shift([a for v in acc1 for a in v])
    acc2 = []
    for v in acc1:
        s = ops.lut(ops.SILU, [ops.requant(a, sh1) for a in v])
        acc2 += [sum(w * x for w, x in zip(row, s)) for row in W2]
    sh2 = calibrate_shift(acc2)
    return W1, W2, sh1, sh2


def _zero_sum_row(rng):
    """16 int8 weights (standard deviation 32) with an exactly zero sum; redrawn in the rare case that the correction
    pushes one outside int8."""
    while True:
        row = [rng.normal(11) for _ in range(D)]
        s = sum(row)
        base, rem = divmod(s, D)                        # floor division: rem in 0..15
        row = [v - base - (1 if i < rem else 0) for i, v in enumerate(row)]
        assert sum(row) == 0
        if all(-128 <= v <= 127 for v in row):
            return row


def hot_experts(seed, layer):
    """The two hot experts of a layer for the skewed pattern: the first two of a PRNG shuffle of 0..N-1."""
    rng = Rng(seed, "hot", layer)
    perm = list(range(N))
    for i in range(N - 1, 0, -1):
        j = rng.below(i + 1)
        perm[i], perm[j] = perm[j], perm[i]
    return perm[0], perm[1]


def gen_router(seed, pattern, layer):
    """Router rows of one layer: N rows of D int8 (the b = 8 layout packs them in 128 words)."""
    if pattern not in PATTERNS:
        raise ValueError(f"pattern {pattern!r}: expected one of {PATTERNS}")
    rows = [_zero_sum_row(Rng(seed, "router", layer, e)) for e in range(N)]
    if pattern == "skewed":
        for e in hot_experts(seed, layer):
            rows[e] = [ops.clamp8(v + SKEW_BIAS) for v in rows[e]]
    return rows


# ---- the model ----------------------------------------------------------------------------------------------------
class Expert(NamedTuple):
    W1: list
    W2: list
    sh1: int
    sh2: int
    words: list                 # the packed record, 2 + 32b words


class Model:
    """The tiny model at `bits` bits with router `pattern`. `run_token` follows note 4.2 step by step."""

    def __init__(self, seed, bits, pattern="uniform", prefetch=True):
        self.prefetch = prefetch                  # default of run(): the host input pf_en (note 9)
        if bits not in ops.BITS:
            raise ValueError(f"bits {bits}: expected one of {ops.BITS}")
        self.seed, self.bits, self.pattern = seed, bits, pattern
        self.embed = gen_embed(seed)
        cal = calibration_inputs(seed)
        self.experts = []
        for layer in range(L):
            row = []
            for e in range(N):
                W1, W2, sh1, sh2 = make_expert(seed, bits, layer, e, cal)
                row.append(Expert(W1, W2, sh1, sh2, ops.pack_expert(W1, W2, sh1, sh2, bits)))
            self.experts.append(row)
        self.router_rows = [gen_router(seed, pattern, layer) for layer in range(L)]
        self.router_words = [ops.pack_router(rows) for rows in self.router_rows]
        self.start()

    # -- images --
    def router_image(self):
        """256 words: layer 0 words 0..127, then layer 1 (b = 8 layout)."""
        return [w for words in self.router_words for w in words]

    def record(self, layer, e):
        return self.experts[layer][e].words

    def slow_image(self, tile):
        """Slow-memory image of a tile (note 4.3): the record n = l*2 + (e >> 2) at n * (2 + 32b); tile 0 also holds
        the embedding table at 0x1000 (16 words per row). All other words are 0. Length SLOW_LEN[tile] words."""
        img = [0] * SLOW_LEN[tile]
        rw = ops.record_words(self.bits)
        for layer in range(L):
            for e in range(tile, N, T):
                n = ops.tag_of(layer, e)
                img[n * rw:(n + 1) * rw] = self.record(layer, e)
        if tile == 0:
            for v, row in enumerate(self.embed):
                img[EMBED_BASE + D * v:EMBED_BASE + D * (v + 1)] = [x & 0xFF for x in row]
        return img

    # -- running --
    def start(self, prefetch=None):
        """Start of a run (the `start` pulse): clears the prediction memory; returns the CONFIG messages."""
        self.ctl = Control(prefetch=self.prefetch if prefetch is None else prefetch)
        return self.ctl.start(self.bits)

    def run_token(self, token_id):
        """One token (note 4.2). Returns a dict: token, embed, layers (one record per layer with every intermediate
        vector), x (the output), messages (the control die's sends for this token, in order)."""
        if not 0 <= token_id < V:
            raise ValueError(f"token id {token_id} outside 0..{V - 1}")
        x = list(self.embed[token_id])
        messages = list(self.ctl.embed(token_id))
        layers = []
        for l in range(L):
            rec = {"layer": l, "x_in": x}
            xn, ss, p = ops.rmsnorm(x)                                              # steps 1 to 3
            rec.update(ss=ss, **p, xn=xn)
            logits = ops.matvec_planes(self.router_words[l], 0, N, 2, 8, 9, xn)     # step 4
            a, bb, dlt = ops.top2(logits)                                           # step 5
            ga, gb = ops.gate(dlt)                                                  # step 6
            rec.update(logits=logits, a=a, bb=bb, dlt=dlt, ga=ga, gb=gb)
            messages += self.ctl.route(l, a, bb)                                    # steps 7 and 8 (and last[l])
            ha, sa, ya = ops.expert_forward(self.record(l, a), self.bits, xn)       # step 9, expert a
            hb, sb, yb = ops.expert_forward(self.record(l, bb), self.bits, xn)
            ta = ops.scale(ya, ga, 8)                                               # step 10
            tb = ops.scale(yb, gb, 8)
            o = ops.vadd(ta, tb)
            x = ops.vadd(x, o)
            rec.update(ha=ha, sa=sa, ya=ya, hb=hb, sb=sb, yb=yb, ta=ta, tb=tb, o=o, x=x)
            layers.append(rec)
        return {"token": token_id, "embed": list(self.embed[token_id]), "layers": layers, "x": x,
                "messages": messages}

    def run(self, tokens, prefetch=None, slots=S, policy="lru"):
        """A whole run: CONFIG, then the tokens in order. Returns a dict: tokens (run_token results), messages (all
        control-to-tile messages in send order), cache (CacheSim with per-tile counters and traces)."""
        messages = self.start(prefetch)
        results = []
        for t in tokens:
            r = self.run_token(t)
            results.append(r)
            messages += r["messages"]
        return {"tokens": results, "messages": messages, "cache": simulate(messages, slots, policy=policy)}


# ---- measurements -------------------------------------------------------------------------------------------------
def usage_histogram(model, tokens):
    """hist[l][e] = number of times expert e of layer l was picked (as a or bb) over the token list."""
    hist = [[0] * N for _ in range(L)]
    for t in tokens:
        for rec in model.run_token(t)["layers"]:
            hist[rec["layer"]][rec["a"]] += 1
            hist[rec["layer"]][rec["bb"]] += 1
    return hist


def top2_share(counts):
    """Share of all picks taken by the two most picked experts."""
    return sum(sorted(counts, reverse=True)[:2]) / sum(counts)


# ---- files for the testbenches ------------------------------------------------------------------------------------
def hex_lines(values, width=2):
    return "".join(f"{v & ((1 << (4 * width)) - 1):0{width}x}\n" for v in values)


def _scalar(x):
    return not isinstance(x, (list, dict))


def dump_json(obj, indent=0):
    """JSON with one line per dict entry or per list of structures, lists of scalars on one line (small files that
    still diff well)."""
    pad = " " * (indent + 1)
    if isinstance(obj, dict):
        if not obj:
            return "{}"
        items = [f'{pad}{json.dumps(k)}: {dump_json(v, indent + 1)}' for k, v in obj.items()]
        return "{\n" + ",\n".join(items) + "\n" + " " * indent + "}"
    if isinstance(obj, list):
        if all(_scalar(x) for x in obj):
            return json.dumps(obj, separators=(",", ":"))
        if all(isinstance(x, list) and all(_scalar(y) for y in x) for x in obj) or all(
                isinstance(x, dict) and all(_scalar(v) for v in x.values()) for x in obj):
            return "[\n" + ",\n".join(pad + json.dumps(x, separators=(",", ":")) for x in obj) + "\n" + " " * indent + "]"
        return "[\n" + ",\n".join(pad + dump_json(x, indent + 1) for x in obj) + "\n" + " " * indent + "]"
    return json.dumps(obj)


def rom_verilog():
    """The Verilog-2001 ROM file with the four tables (note 3.4 and 4.2 step 6)."""
    lut, sig = ops.tables()

    def module(name, size, idx_bits, width, values, what):
        lines = [f"// {what}", f"module {name} (input [{idx_bits - 1}:0] idx, output reg [{width - 1}:0] q);",
                 "  always @* begin", "    case (idx)"]
        for i, v in enumerate(values):
            lines.append(f"      {idx_bits}'d{i}: q = {width}'h{v & ((1 << width) - 1):0{(width + 3) // 4}x};")
        lines += [f"      default: q = {width}'h{0:0{(width + 3) // 4}x};", "    endcase", "  end", "endmodule", ""]
        return "\n".join(lines)

    head = ("// Generated by chip/examples/moe_tile/model/moe_model.py (`rom`); do not edit by hand.\n"
            "// Tables of docs/moe-tile.md 3.4 and 4.2 step 6. Combinational ROMs, a default arm so that no latch is\n"
            "// inferred. SILU and EXP entries are int8 (two's complement), RSQ entries unsigned bytes, SIG 9 bits.\n\n")
    return head + "\n".join([
        module("moe_rom_silu", 64, 6, 8, lut[ops.SILU], "SILU: idx = (a >> 2) + 32, entry = clamp8(R(16 * silu((idx-32)/4)))"),
        module("moe_rom_exp", 64, 6, 8, lut[ops.EXP], "EXP: idx = (a >> 2) + 32, entry = R(127 * exp(min(0, (idx-32)/4)))"),
        module("moe_rom_rsq", 64, 6, 8, lut[ops.RSQ], "RSQ: idx = m6 (0..63), entry = min(255, R(256 / sqrt(max(idx, 1))))"),
        module("moe_rom_sig", 32, 5, 9, sig, "SIG: idx = min(dlt, 31), entry = R(256 / (1 + exp(-idx/4)))"),
    ])


def table_files():
    lut, sig = ops.tables()
    names = {"silu": lut[ops.SILU], "exp": lut[ops.EXP], "rsq": lut[ops.RSQ], "sig": sig}
    files = {"tables.json": dump_json({k: v for k, v in names.items()}) + "\n"}
    for k, v in names.items():
        files[f"rom_{k}.hex"] = hex_lines(v, 3 if k == "sig" else 2)
    return files


def generate(seed=1, ntokens=8, prefetch=(0, 1)):
    """All testbench files as {name: text}. Deterministic in (seed, ntokens, prefetch). The expected outputs do not
    depend on prefetch; the cache counters (`cache_*`) and the message and per-tile traces (`trace_*`) are written
    for every value of `prefetch` (the host input pf_en), as ..._pf0.json and ..._pf1.json."""
    files = dict(table_files())
    tokens = gen_tokens(seed, ntokens)
    files["tokens.hex"] = hex_lines(tokens)
    meta = {"seed": seed, "tokens": tokens, "ntokens": ntokens, "slots": S,
            "embed_mean": EMBED_MEAN, "skew_bias": SKEW_BIAS, "calibration_inputs": CAL_N,
            "hot_experts": {str(l): list(hot_experts(seed, l)) for l in range(L)}, "shifts": {}, "usage": {}}
    for pattern in PATTERNS:
        files[f"router_{pattern}.hex"] = hex_lines(Model(seed, 8, pattern).router_image())
    for b in ops.BITS:
        for pattern in PATTERNS:
            m = Model(seed, b, pattern)
            if pattern == PATTERNS[0]:
                for t in range(T):
                    files[f"slow_b{b}_t{t}.hex"] = hex_lines(m.slow_image(t))
                meta["shifts"][str(b)] = [[[ex.sh1, ex.sh2] for ex in row] for row in m.experts]
            for pf in prefetch:
                run = m.run(tokens, prefetch=bool(pf))
                if pf == prefetch[0]:
                    files[f"expect_b{b}_{pattern}.hex"] = hex_lines([v for r in run["tokens"] for v in r["x"]])
                    files[f"layers_b{b}_{pattern}.json"] = dump_json({
                        "seed": seed, "bits": b, "pattern": pattern,
                        "tokens": [{k: r[k] for k in ("token", "embed", "layers", "x")} for r in run["tokens"]]}) + "\n"
                else:
                    assert [r["x"] for r in run["tokens"]] == [r["x"] for r in prev["tokens"]]
                prev = run
                cache = run["cache"]
                head = {"seed": seed, "bits": b, "pattern": pattern, "pf_en": pf, "slots": S}
                files[f"cache_b{b}_{pattern}_pf{pf}.json"] = dump_json(
                    {**head, "totals": cache.totals(), "tiles": cache.summary()}) + "\n"
                files[f"trace_b{b}_{pattern}_pf{pf}.json"] = dump_json(
                    {**head, "messages": [mm.as_dict() for mm in run["messages"]], "tiles": cache.trace}) + "\n"
            meta["usage"][f"b{b}_{pattern}"] = usage_histogram(m, tokens)
    files["meta.json"] = dump_json(meta) + "\n"
    return files


def write_files(files, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text)
    return sorted(files)


# ---- replacement policy measurement (note 4.4, decision B) --------------------------------------------------------
def route_trace(model, tokens):
    """The routing decisions (a, bb per layer and token) of a real model run; they do not depend on the cache."""
    return [[(r["a"], r["bb"]) for r in model.run_token(t)["layers"]] for t in tokens]


def policy_cells(seeds, ntokens, policies=POLICIES):
    """{(source, bits, router, slots, prefetch, policy): [metrics per seed]}. `source` is "model" (the real model, one
    model instance per seed: weights, routers and tokens differ) or "zipf s" (a synthetic routing trace)."""
    cells = {}

    def add(key_head, routes, tokens, bits, seed):
        for slots in (2, 4):
            for pf in (0, 1):
                for pol in policies:
                    t = simulate_routes(routes, bits, bool(pf), slots, tokens, policy=pol).totals()
                    cells.setdefault(key_head + (slots, pf, pol), []).append(
                        {"seed": seed, "hit": t["act_hit_rate"], "words": t["sm_words"], "pf_load": t["pf_load"],
                         "evictions": t["evictions"]})

    for seed in seeds:
        tokens = gen_tokens(seed, ntokens)
        for bits in (4, 8):
            for pattern in PATTERNS:
                add(("model", bits, pattern), route_trace(Model(seed, bits, pattern), tokens), tokens, bits, seed)
        for s in (0.0, 1.0, 2.0):
            routes = synthetic_routes(ntokens, "uniform" if s == 0.0 else f"zipf:{s}", seed)
            add((f"zipf {s:g}", 8, "-"), routes, None, 8, seed)
    return cells


def _stats(vals):
    return sum(vals) / len(vals), min(vals), max(vals)


def verdict(cells, key, metric, higher_is_better):
    """Compare policy `key[-1]` with lru in the same cell group. "better" only if the mean beats the lru mean by more than
    the larger of the two half-ranges ((max - min) / 2 over the seeds) AND it wins on a strict majority of the seeds
    (paired by seed); "worse" is the mirror image; otherwise "=" (a difference inside the spread)."""
    me, base = cells[key], cells[key[:-1] + ("lru",)]
    sign = 1 if higher_is_better else -1
    mean_p, lo_p, hi_p = _stats([x[metric] for x in me])
    mean_b, lo_b, hi_b = _stats([x[metric] for x in base])
    spread = max(hi_p - lo_p, hi_b - lo_b) / 2
    d = sign * (mean_p - mean_b)
    wins = sum(1 for x, y in zip(me, base) if sign * (x[metric] - y[metric]) > 0)
    losses = sum(1 for x, y in zip(me, base) if sign * (x[metric] - y[metric]) < 0)
    if d > spread and wins * 2 > len(me):
        return "better"
    if d < -spread and losses * 2 > len(me):
        return "worse"
    return "="


def _signs(runs, base):
    """Mean paired difference of the hit rate to lru over the seeds, and the number of seeds on which it is higher / equal / lower."""
    d = [x["hit"] - y["hit"] for x, y in zip(runs, base)]
    return f"{sum(d) / len(d):+.3f} ({sum(v > 0 for v in d)}/{sum(v == 0 for v in d)}/{sum(v < 0 for v in d)})"


def policy_report(seeds, ntokens):
    """The markdown of POLICY_RESULTS.md."""
    seeds = list(seeds)
    cells = policy_cells(seeds, ntokens)
    n = len(seeds)
    out = ["# Replacement policy results (generated, do not edit)", "",
           f"Generated by `uv run python chip/examples/moe_tile/model/moe_model.py policy-report --seeds {n} --tokens {ntokens}`; "
           "reproducible (everything derives from the seeds). Policies of docs/moe-tile.md 4.4 (decision B): `lru`, `lfu`, "
           "`lfu_age`, `perlayer`. One cell group = source, precision, router, slots, prefetch; one row per policy.", "",
           f"- Each of the seeds 1..{n} is a different model instance (weights, routers, embeddings, token list) and a different "
           f"synthetic trace; {ntokens} tokens per run; 4 tiles; the counters are summed over the tiles. `hit` is the ACT hit "
           "rate, `words` the words read from the slow memory (sum over tiles, embedding rows included), `pf_load` and "
           "`evict` are means per run. Cells show mean (min..max over seeds); `hit - lru` is the paired difference to lru, averaged over the seeds, with the number of seeds on which the "
           "policy's hit rate is higher / equal / lower than lru's.",
           "- Verdict against `lru` in the same group, for `hit` (higher is better) and for `words` (lower is better): "
           "**better** only if the policy's mean beats the lru mean by more than the larger of the two half-ranges "
           "((max - min) / 2 over the seeds) AND it wins on a strict majority of the seeds (paired by seed); **worse** is the "
           "mirror image; `=` otherwise (a difference inside the spread).",
           "- **Limit, stated plainly:** a tile owns only 4 records, and routing depends only on the token id (16 vocabulary "
           "entries), so these numbers show the mechanism and the method, not the behaviour of a real model with hundreds "
           "of experts and a context-dependent router.", ""]
    counts = {}
    groups = {k[:-1] for k in cells}
    for key in cells:
        if key[-1] != "lru":
            for metric, hib in (("hit", True), ("words", False)):
                k = (key[-1], metric, verdict(cells, key, metric, hib))
                counts[k] = counts.get(k, 0) + 1
    out += [f"## Summary: verdicts against lru over the {len(groups)} cell groups", "",
            "| policy | metric | better | = | worse |", "|---|---|---|---|---|"]
    for pol in POLICIES[1:]:
        for metric in ("hit", "words"):
            out.append(f"| {pol} | {metric} | " + " | ".join(str(counts.get((pol, metric, v), 0)) for v in ("better", "=", "worse")) + " |")
    out.append("")
    for source in dict.fromkeys(k[0] for k in cells):
        out += [f"## {source}", "", "| bits | router | slots | prefetch | policy | hit | words | pf_load | evict | hit - lru (seeds +/=/-) | verdict hit | verdict words |",
                "|---|---|---|---|---|---|---|---|---|---|---|---|"]
        for key, runs in cells.items():
            if key[0] != source:
                continue
            _, bits, router, slots, pf, pol = key
            h, w = _stats([r["hit"] for r in runs]), _stats([r["words"] for r in runs])
            pl = sum(r["pf_load"] for r in runs) / n
            ev = sum(r["evictions"] for r in runs) / n
            if pol == "lru":
                vh = vw = pm = "(base)"
            else:
                vh, vw = verdict(cells, key, "hit", True), verdict(cells, key, "words", False)
                base = cells[key[:-1] + ("lru",)]
                pm = _signs(runs, base)
            out.append(f"| {bits} | {router} | {slots} | {'on' if pf else 'off'} | {pol} | {h[0]:.3f} ({h[1]:.3f}..{h[2]:.3f}) | "
                       f"{w[0]:.0f} ({w[1]}..{w[2]}) | {pl:.0f} | {ev:.0f} | {pm} | {vh} | {vw} |")
        out.append("")
    return "\n".join(out)


# ---- command line -------------------------------------------------------------------------------------------------
def report(seed, ntokens, policy="lru"):
    """Measured numbers: usage histograms of both patterns over `ntokens` tokens, cache counters of the real model with
    and without prefetch, hit rate versus skew on synthetic traces."""
    tokens = gen_tokens(seed, ntokens)
    print(f"seed {seed}, {ntokens} tokens, embedding mean {EMBED_MEAN}, skew bias {SKEW_BIAS}, policy {policy}")
    for pattern in PATTERNS:
        m = Model(seed, 8, pattern)
        hist = usage_histogram(m, tokens)
        for l in range(L):
            print(f"usage {pattern:8s} layer {l}: {hist[l]}  top-2 share {top2_share(hist[l]):.3f}  hot {hot_experts(seed, l)}")
    for b in ops.BITS:
        for pattern in PATTERNS:
            m = Model(seed, b, pattern)
            for prefetch in (False, True):
                for slots in (2, 4):
                    t = m.run(tokens, prefetch, slots, policy)["cache"].totals()
                    print(f"b={b} {pattern:8s} prefetch={int(prefetch)} slots={slots}: act hit rate {t['act_hit_rate']:.3f} "
                          f"hits {t['act_hit']} misses {t['act_miss']} pf_load {t['pf_load']} pf_hit {t['pf_hit']} "
                          f"evictions {t['evictions']} sm_words {t['sm_words']}")
    print("hit rate versus skew (synthetic trace, zipf exponent s, 2000 tokens, 8 bits):")
    print("   s  slots  no-prefetch  prefetch  sm_words(no)  sm_words(pf)")
    for r in hit_rate_table(seed=seed):
        print(f"{r['zipf_s']:4.1f}  {r['slots']:5d}  {r['hit_no_prefetch']:11.3f}  {r['hit_prefetch']:8.3f}  "
              f"{r['sm_words_no_prefetch']:12d}  {r['sm_words_prefetch']:12d}")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gen", help="write the testbench files")
    g.add_argument("--seed", type=int, default=1)
    g.add_argument("--tokens", type=int, default=8)
    g.add_argument("--prefetch", choices=("0", "1", "both"), default="both",
                   help="pf_en values to write cache counters and traces for (default both)")
    g.add_argument("--out", required=True)
    r = sub.add_parser("rom", help="write the Verilog ROM of the tables")
    r.add_argument("--out", default=str(HERE.parents[1] / "moe_unit" / "rtl" / "moe_tables.v"))
    p = sub.add_parser("report", help="print usage histograms and cache numbers")
    p.add_argument("--seed", type=int, default=1)
    p.add_argument("--tokens", type=int, default=256)
    p.add_argument("--policy", choices=POLICIES, default="lru")
    q = sub.add_parser("policy-report", help="measure the replacement policies over seeds, write POLICY_RESULTS.md")
    q.add_argument("--seeds", type=int, default=8, help="seeds 1..N")
    q.add_argument("--tokens", type=int, default=256)
    q.add_argument("--out", default=str(HERE / "POLICY_RESULTS.md"))
    a = ap.parse_args(argv)
    if a.cmd == "gen":
        pf = (0, 1) if a.prefetch == "both" else (int(a.prefetch),)
        names = write_files(generate(a.seed, a.tokens, pf), a.out)
        print(f"wrote {len(names)} files to {a.out}")
    elif a.cmd == "rom":
        out = Path(a.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(rom_verilog())
        print(f"wrote {out}")
    elif a.cmd == "policy-report":
        Path(a.out).write_text(policy_report(range(1, a.seeds + 1), a.tokens))
        print(f"wrote {a.out}")
    else:
        report(a.seed, a.tokens, a.policy)
    return 0


if __name__ == "__main__":
    sys.exit(main())
