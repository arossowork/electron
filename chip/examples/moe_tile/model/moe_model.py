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
import functools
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
SLOW_LEN = {0: 0x1100, 1: 0x1000, 2: 0x1000, 3: 0x1000}  # lines of the slow-memory image per tile (see gen)
EMBED_BASE = ops.EMBED_BASE
ALLOCS = ("b2", "b4", "b8", "mixed")                      # the allocations of the generated data
MIXED_BITS = (2, 4, 8, 4)                                 # preset `mixed`: precision of local record n = l*2 + (e >> 2)
USAGE_TOKENS = 256                                        # tokens of the calibration run of the `usage_*` allocations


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
    words: list                 # the packed record, 2 + 32b words, word 0 = sh1 | pc << 5
    bits: int = 8


@functools.lru_cache(maxsize=None)
def _calibration(seed):
    return calibration_inputs(seed)


@functools.lru_cache(maxsize=None)
def make_record(seed, b, layer, e):
    """The expert (layer, e) at b bits. Its weights come from the PRNG stream (seed, "expert", b, layer, e) whatever
    the other experts' precisions are, so an allocation is a per-expert pick from the uniform models."""
    W1, W2, sh1, sh2 = make_expert(seed, b, layer, e, _calibration(seed))
    return Expert(W1, W2, sh1, sh2, ops.pack_expert(W1, W2, sh1, sh2, b), b)


def usage_calibration_tokens(seed):
    """The tokens of the calibration run of the `usage_*` allocations: stream (seed, "usage"), USAGE_TOKENS ids."""
    rng = Rng(seed, "usage")
    return [rng.below(V) for _ in range(USAGE_TOKENS)]


def alloc_from_usage(hist):
    """Allocation from usage histograms hist[layer][expert]: per layer the experts are ranked by picks, most first, a tie
    going to the lower expert number; the first N/4 get 8 bits, the last N/4 get 2 bits, the rest 4 bits."""
    grid = []
    for l in range(L):
        order = sorted(range(N), key=lambda e: (-hist[l][e], e))
        row = [4] * N
        for e in order[:N // 4]:
            row[e] = 8
        for e in order[N - N // 4:]:
            row[e] = 2
        grid.append(tuple(row))
    return tuple(grid)


@functools.lru_cache(maxsize=None)
def usage_alloc(seed, pattern):
    """Data-driven allocation: run the uniform 8-bit model of `pattern` on the calibration tokens, count the picks (as a or
    bb) of every expert per layer, and give the allocation of alloc_from_usage."""
    return alloc_from_usage(usage_histogram(Model(seed, 8, pattern), usage_calibration_tokens(seed)))


def resolve_alloc(seed, alloc, pattern="uniform"):
    """(name, grid) of an allocation: an int 2, 4, 8 or the names b2, b4, b8 (every record at that precision), `mixed`
    (precision MIXED_BITS[n] for local record n = l*2 + (e >> 2): every tile has records of 2, 4 and 8 bits),
    `usage_uniform` / `usage_skewed` / `usage` (= the model's own pattern), or an explicit grid alloc[layer][expert]."""
    if isinstance(alloc, int):
        alloc = f"b{alloc}"
    if isinstance(alloc, str):
        if alloc in ("b2", "b4", "b8"):
            grid = [[int(alloc[1:])] * N for _ in range(L)]
        elif alloc == "mixed":
            grid = [[MIXED_BITS[ops.tag_of(l, e)] for e in range(N)] for l in range(L)]
        elif alloc == "usage" or alloc.startswith("usage_"):
            pat = pattern if alloc == "usage" else alloc[len("usage_"):]
            if pat not in PATTERNS:
                raise ValueError(f"allocation {alloc!r}: unknown pattern {pat!r}")
            grid = [list(r) for r in usage_alloc(seed, pat)]
            alloc = f"usage_{pat}"
        else:
            raise ValueError(f"allocation {alloc!r}: expected b2, b4, b8, mixed, usage_<pattern> or a grid")
        return alloc, grid
    grid = [list(r) for r in alloc]
    if len(grid) != L or any(len(r) != N or any(b not in ops.BITS for b in r) for r in grid):
        raise ValueError(f"an explicit allocation is {L} lists of {N} precisions from {ops.BITS}")
    return "custom", grid


class Model:
    """The tiny model with a precision per expert record (`alloc`, see resolve_alloc) and router `pattern`.
    `run_token` follows note 4.2 step by step. `bits` is the common precision of a uniform allocation (None if mixed)."""

    def __init__(self, seed, alloc=8, pattern="uniform", prefetch=True):
        self.prefetch = prefetch                  # default of run(): the host input pf_en (note 9)
        self.seed, self.pattern = seed, pattern
        self.alloc_name, self.alloc = resolve_alloc(seed, alloc, pattern)
        flat = {b for row in self.alloc for b in row}
        self.bits = flat.pop() if len(flat) == 1 else None
        self.embed = gen_embed(seed)
        self.experts = [[make_record(seed, self.alloc[l][e], l, e) for e in range(N)] for l in range(L)]
        self.router_rows = [gen_router(seed, pattern, layer) for layer in range(L)]
        self.router_words = [ops.pack_router(rows) for rows in self.router_rows]
        self.start()

    def avg_bits(self):
        """Average precision per expert record."""
        return sum(b for row in self.alloc for b in row) / (L * N)

    # -- images --
    def router_image(self):
        """256 words: layer 0 words 0..127, then layer 1 (b = 8 layout)."""
        return [w for words in self.router_words for w in words]

    def record(self, layer, e):
        return self.experts[layer][e].words

    def tile_bits(self, tile):
        """Precision of the local records n = 0..3 of a tile."""
        return [self.alloc[l][e] for l, e in (ops.expert_of(tile, n) for n in range(L * N // T))]

    def index_words(self, tile):
        """The four index words of a tile (word addresses 0x0FFC + n): the precision code of record n."""
        return [ops.PC[b] for b in self.tile_bits(tile)]

    def slow_image(self, tile):
        """Slow-memory image of a tile (note 4.3, decision A): the four records packed back to back from word 0 (record
        n at the sum of the lengths of the records before it), the index table at 0x0FFC + n, tile 0 also the embedding
        table at 0x1000 (16 words per row, int8 as a byte). All other words are 0. Length SLOW_LEN[tile] words."""
        img = [0] * SLOW_LEN[tile]
        bits = self.tile_bits(tile)
        for n, off in enumerate(ops.record_offsets(bits)):
            l, e = ops.expert_of(tile, n)
            rec = self.record(l, e)
            img[off:off + len(rec)] = rec
        img[ops.INDEX_BASE:ops.INDEX_BASE + ops.INDEX_WORDS] = self.index_words(tile)
        if tile == 0:
            for v, row in enumerate(self.embed):
                img[EMBED_BASE + D * v:EMBED_BASE + D * (v + 1)] = [x & 0xFF for x in row]
        return img

    # -- running --
    def start(self, prefetch=None):
        """Start of a run (the `start` pulse): clears the prediction memory; returns the CONFIG(0) messages."""
        self.ctl = Control(prefetch=self.prefetch if prefetch is None else prefetch)
        return self.ctl.start()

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
            ha, sa, ya = ops.expert_forward(self.record(l, a), self.alloc[l][a], xn)       # step 9, expert a
            hb, sb, yb = ops.expert_forward(self.record(l, bb), self.alloc[l][bb], xn)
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
        return {"tokens": results, "messages": messages, "cache": simulate(messages, slots, policy=policy, alloc=self.alloc)}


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


def generate(seed=1, ntokens=8, prefetch=(0, 1), allocs=ALLOCS):
    """All testbench files as {name: text}. Deterministic in (seed, ntokens, prefetch, allocs). Names, with <a> an
    allocation (b2, b4, b8, mixed), <p> a router pattern (uniform, skewed), <t> a tile, <pf> the host input pf_en:

    slow_<a>_t<t>.hex          slow-memory image of tile t (depends on the allocation only)
    router_<p>.hex             256 router words
    tokens.hex                 token ids
    expect_<a>_<p>.hex         final x of every token, 16 bytes per token, one byte per line (independent of pf_en)
    layers_<a>_<p>.json        every intermediate vector (debugging)
    cache_<a>_<p>_pf<pf>.json  per-tile counters and totals
    trace_<a>_<p>_pf<pf>.json  control-die message sequence and per-tile ordered traces
    tables.json, rom_*.hex     the tables; meta.json: tokens, allocations, shifts, offsets, usage histograms."""
    files = dict(table_files())
    tokens = gen_tokens(seed, ntokens)
    files["tokens.hex"] = hex_lines(tokens)
    meta = {"seed": seed, "tokens": tokens, "ntokens": ntokens, "slots": S, "policy": "lru",
            "embed_mean": EMBED_MEAN, "skew_bias": SKEW_BIAS, "calibration_inputs": CAL_N,
            "hot_experts": {str(l): list(hot_experts(seed, l)) for l in range(L)}, "alloc": {}, "usage": {}}
    for pattern in PATTERNS:
        files[f"router_{pattern}.hex"] = hex_lines(Model(seed, 8, pattern).router_image())
    for a in allocs:
        m0 = Model(seed, a, PATTERNS[0])
        for t in range(T):
            files[f"slow_{a}_t{t}.hex"] = hex_lines(m0.slow_image(t))
        meta["alloc"][a] = {
            "bits": m0.alloc, "avg_bits": m0.avg_bits(),
            "tile_bits": [m0.tile_bits(t) for t in range(T)],
            "index_words": [m0.index_words(t) for t in range(T)],
            "record_offsets": [ops.record_offsets(m0.tile_bits(t)) for t in range(T)],
            "shifts": [[[ex.sh1, ex.sh2] for ex in row] for row in m0.experts]}
        for pattern in PATTERNS:
            m = Model(seed, a, pattern)
            assert m.slow_image(0) == m0.slow_image(0)
            prev = None
            for pf in prefetch:
                run = m.run(tokens, prefetch=bool(pf))
                if prev is None:
                    files[f"expect_{a}_{pattern}.hex"] = hex_lines([v for r in run["tokens"] for v in r["x"]])
                    files[f"layers_{a}_{pattern}.json"] = dump_json({
                        "seed": seed, "alloc": a, "pattern": pattern,
                        "tokens": [{k: r[k] for k in ("token", "embed", "layers", "x")} for r in run["tokens"]]}) + "\n"
                else:
                    assert [r["x"] for r in run["tokens"]] == [r["x"] for r in prev["tokens"]]
                prev = run
                cache = run["cache"]
                head = {"seed": seed, "alloc": a, "pattern": pattern, "pf_en": pf, "slots": S}
                files[f"cache_{a}_{pattern}_pf{pf}.json"] = dump_json(
                    {**head, "totals": cache.totals(), "tiles": cache.summary()}) + "\n"
                files[f"trace_{a}_{pattern}_pf{pf}.json"] = dump_json(
                    {**head, "messages": [mm.as_dict() for mm in run["messages"]], "tiles": cache.trace}) + "\n"
            meta["usage"][f"{a}_{pattern}"] = usage_histogram(m, tokens)
    for pattern in PATTERNS:
        meta["alloc"][f"usage_{pattern}"] = {"bits": [list(r) for r in usage_alloc(seed, pattern)],
                                             "note": "not generated as files; see MIXED_RESULTS.md"}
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


def verdict_lists(me, base, higher_is_better):
    """Compare two lists of per-seed values. "better" only if the mean beats the base mean by more than the larger of the
    two half-ranges ((max - min) / 2 over the seeds) AND it wins on a strict majority of the seeds (paired by seed);
    "worse" is the mirror image; otherwise "=" (a difference inside the spread). For lower-is-better metrics "better"
    is reported as "less" and "worse" as "more" by mixed_report."""
    sign = 1 if higher_is_better else -1
    mean_p, lo_p, hi_p = _stats(me)
    mean_b, lo_b, hi_b = _stats(base)
    spread = max(hi_p - lo_p, hi_b - lo_b) / 2
    d = sign * (mean_p - mean_b)
    wins = sum(1 for x, y in zip(me, base) if sign * (x - y) > 0)
    losses = sum(1 for x, y in zip(me, base) if sign * (x - y) < 0)
    if d > spread and wins * 2 > len(me):
        return "better" if higher_is_better else "less"
    if d < -spread and losses * 2 > len(me):
        return "worse" if higher_is_better else "more"
    return "="


def verdict(cells, key, metric, higher_is_better):
    """Compare policy `key[-1]` with lru in the same cell group (see verdict_lists)."""
    v = verdict_lists([x[metric] for x in cells[key]], [x[metric] for x in cells[key[:-1] + ("lru",)]], higher_is_better)
    return {"less": "better", "more": "worse"}.get(v, v)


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


# ---- mixed precision measurement (note 4.3, decision A) -----------------------------------------------------------
def mixed_cells(seeds, ntokens, slots=2):
    """{(router, alloc, pf): [metrics per seed]} for b2, b4, b8, mixed and usage_<router>. Words per token are the
    words read from the slow memory over the whole run minus the CONFIG index words (16 in all), divided by the tokens:
    records loaded (misses and prefetch loads) plus the 16 words of the embedding row."""
    cells = {}
    for seed in seeds:
        tokens = gen_tokens(seed, ntokens)
        for pattern in PATTERNS:
            for a in ("b2", "b4", "b8", "mixed", f"usage_{pattern}"):
                m = Model(seed, a, pattern)
                routes = route_trace(m, tokens)
                picks = [m.alloc[l][e] for row in routes for l, (x, y) in enumerate(row) for e in (x, y)]
                for pf in (0, 1):
                    t = simulate_routes(routes, m.alloc, bool(pf), slots, tokens).totals()
                    cells.setdefault((pattern, a, pf), []).append({
                        "seed": seed, "hit": t["act_hit_rate"], "avg_bits": m.avg_bits(),
                        "pick_bits": sum(picks) / len(picks),
                        "words": (t["words_read"] - t["words_index"]) / ntokens, "records": t["words_records"] / ntokens,
                        "evictions": t["evictions"], "pf_load": t["pf_load"]})
    return cells


def mixed_report(seeds, ntokens):
    """The markdown of MIXED_RESULTS.md."""
    seeds = list(seeds)
    n = len(seeds)
    cells = mixed_cells(seeds, ntokens)
    out = ["# Mixed precision per expert record: results (generated, do not edit)", "",
           f"Generated by `uv run python chip/examples/moe_tile/model/moe_model.py mixed-report --seeds {n} --tokens {ntokens}`; "
           "reproducible. What a precision per record changes against uniform 4 and uniform 8 bits (docs/moe-tile.md 4.3, "
           "decision A).", "",
           "- Allocations: `b2`, `b4`, `b8` (every record at that precision); `mixed` (local record n = l*2 + (e >> 2) has "
           "2, 4, 8, 4 bits: every tile has records of all three precisions); `usage_<router>` (data-driven: the uniform "
           "8-bit model of the router is run on 256 calibration tokens, per layer the 2 most picked experts get 8 bits, the "
           "2 least picked 2 bits, the other 4 bits, ties to the lower expert number).",
           f"- Seeds 1..{n} (a different model instance each), {ntokens} tokens, policy `lru`, 2 slots, 4 tiles. `bits/expert` "
           "is the average precision over the 16 expert records; `bits/pick` the average precision of the experts that were "
           "actually picked (an allocation that gives the often used experts more bits raises it). `words/token` = words read "
           "from the slow memory per token in steady state: records loaded (misses and prefetch loads) plus the 16-word "
           "embedding row; the 4 index words per tile at CONFIG (16 per run) are left out. `records` is the same without the "
           "embedding row. Cells show mean (min..max over seeds).",
           "- `words vs b4` and `words vs b8`: the ratio of the mean words per token to that of uniform 4 / 8 bits, with the "
           "verdict of POLICY_RESULTS.md (the mean differs by more than the larger half-range over seeds AND the allocation "
           "is lower on a strict majority of seeds, paired by seed): `less`, `more` or `=`.",
           "- **Limit, stated plainly:** a tile owns only 4 records and the routing of the tiny model depends only on the token "
           "id, so this shows the mechanism and its order of magnitude, not a real model. The hit rate depends on the "
           "allocation only through the routing (weights change layer 1's input); a slot is 258 words whatever the precision, "
           "so the cache holds as many records at 2 bits as at 8.", ""]

    def mean(c, k):
        return sum(x[k] for x in c) / len(c)

    def rng(c, k, f):
        v = [x[k] for x in c]
        return f"{sum(v) / len(v):{f}} ({min(v):{f}}..{max(v):{f}})"

    def cmp(me, base):
        return verdict_lists([x["words"] for x in me], [x["words"] for x in base], False)

    for pattern in PATTERNS:
        out += [f"## router {pattern}", "",
                "| alloc | pf | bits/expert | bits/pick | hit | words/token | records | evictions | words vs b4 | words vs b8 |",
                "|---|---|---|---|---|---|---|---|---|---|"]
        for a in ("b2", "b4", "b8", "mixed", f"usage_{pattern}"):
            for pf in (0, 1):
                c = cells[(pattern, a, pf)]
                vs = []
                for ref in ("b4", "b8"):
                    base = cells[(pattern, ref, pf)]
                    word = {"less": "less", "more": "more", "=": "="}[cmp(c, base)] if a != ref else "-"
                    vs.append("-" if a == ref else f"{mean(c, 'words') / mean(base, 'words'):.2f} ({word})")
                out.append(f"| {a} | {'on' if pf else 'off'} | {mean(c, 'avg_bits'):.2f} | {mean(c, 'pick_bits'):.2f} | "
                           f"{rng(c, 'hit', '.3f')} | {rng(c, 'words', '.0f')} | {mean(c, 'records'):.0f} | "
                           f"{mean(c, 'evictions'):.0f} | {vs[0]} | {vs[1]} |")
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
    x = sub.add_parser("mixed-report", help="measure the precision allocations over seeds, write MIXED_RESULTS.md")
    x.add_argument("--seeds", type=int, default=8, help="seeds 1..N")
    x.add_argument("--tokens", type=int, default=256)
    x.add_argument("--out", default=str(HERE / "MIXED_RESULTS.md"))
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
    elif a.cmd == "mixed-report":
        Path(a.out).write_text(mixed_report(range(1, a.seeds + 1), a.tokens))
        print(f"wrote {a.out}")
    elif a.cmd == "policy-report":
        Path(a.out).write_text(policy_report(range(1, a.seeds + 1), a.tokens))
        print(f"wrote {a.out}")
    else:
        report(a.seed, a.tokens, a.policy)
    return 0


if __name__ == "__main__":
    sys.exit(main())
