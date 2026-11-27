"""Test tapes of the moe_ctrl bench (the control die of docs/moe-tile.md section 4), written from the golden model.

    uv run python chip/examples/moe_ctrl/gen_ctrl_vectors.py gen       # rewrite data/
    uv run python chip/examples/moe_ctrl/gen_ctrl_vectors.py check     # fail if data/ is stale
    uv run python chip/examples/moe_ctrl/gen_ctrl_vectors.py stats     # what the tapes cover, sizes

Files in data/ (all lines are hex, read with $readmemh):

    router_<pattern>.hex      256 lines of 2 digits: the router memory image, written through cfg_we/cfg_addr/cfg_data.
    tape_<alloc>_<pattern>.hex  lines of 4 digits {kind, byte}; one run: CONFIG(0), then the tokens (`alloc` = b2, b4, b8 or mixed).

Tape kinds (the bench splits the tape by kind before the run; the order of lines of one kind is the order that counts):

    0x00 END                    last line
    0x01 TOK                    token id, in the order the bench presents them
    0x02 XOUT                   expected output byte (16 per token, in order)
    0x10+t EXP of tile t        byte the control die must send to tile t, in send order, packets one after the other
    0x14+t EXP_PF of tile t     the same, bytes of PREFETCH packets only: the bench skips them when pf_en = 0
    0x40+t, 0x48+t MARK         no byte: `byte` = k says that the EXP (0x40+t) or the REP (0x48+t) stream of tile t has, at this
                                point, everything of CONFIG (k = 0) or of the first k tokens; the bench cuts the run to the first
                                k tokens with +tokens=k (the gate-level runs are short)
    0x20+t REP of tile t        byte the behavioral tile t answers, in the order it receives the messages (ACK for CONFIG,
                                ROW for EMBED, RES for ACT); the bench puts the tag of the message into the low nibble of
                                every header byte (header bytes of the tape carry tag 0, and so do the EXP headers: the
                                bench masks the tag nibble when it compares)

Packet bytes follow docs/moe-tile.md 8.2: ACT type 1 {layer, expert, xn x 16}, PREFETCH 2 {layer, expert}, CONFIG 3 {0},
RES 4 {layer, expert, y x 16}, EMBED 5 {token}, ROW 6 {token, row x 16}, ACK 7. CONFIG carries one reserved byte, 0 (the
precision belongs to the expert record, note 4.3 decision A). Everything but the tags comes from the
golden model (`moe_model.Model.run`: messages, layer records, expert outputs). The messages with pf_en = 0 are the ones
without PREFETCH (the generator asserts that against a second golden run with prefetch=False).

Patterns: `uniform` and `skewed` are the golden model's routers (the router image is its `router_image()`, equal to
chip/examples/moe_tile/data/router_<pattern>.hex), the 8 tokens of seed 1. `edge` is made for the control die only: the
embedding table and the router of the golden Model object are replaced (the model's arithmetic is not touched) by
    - 16 embedding rows of amplitude 0, 1, 3, 5, 6, 8, 12, 16, 24, 32, 48, 64, 80, 100, 127 and 128 (so ms = amp^2 takes
      every bit length n = 1..15 that matters, and every q = 0..5 and the ms = 0 clamp), random signs for even tokens and
      one constant sign for odd tokens (a constant row makes the +-120 router rows saturate the logits, dlt >= 31);
    - router rows: all +120, all -120, two all-zero rows (tie), a small random row and its copy (tie), a random +-6 row
      and its copy (tie): logits tie in many layers, and a tie between `a` and `bb` happens;
    all 16 tokens once. Generated for the `mixed` allocation only: the control die does not know the precision, the
    allocation changes only the values of the expert outputs `ya` and `yb` and with them the saturations of the die's
    SCALE and VADD.

System bench (tb/tb_moe_system.v: the die and four real tiles; it reads the golden folder moe_tile/data for the slow-memory
images, the router, the tokens and the expected output, and these files for the counters it compares):

    sys_<alloc>_<pattern>_pf<pf>.hex   64 lines of 8 digits: per tile 16 words (act_hit, act_miss, pf_load, words_read,
                                       sm_transactions, rx packets CONFIG, EMBED, ACT, PREFETCH, tx packets ACK, ROW, RES,
                                       rx_bytes, tx_bytes, 0, 0), taken from the golden cache_<alloc>_<pattern>_pf<pf>.json
    sys_long_tokens.hex, sys_long_expect.hex, sys_long_counters.hex
                                       the long run: LONG_TOKENS tokens of the golden token stream (its first 8 are the
                                       golden tokens) for LONG = (alloc, pattern, pf), expected output and counters from the
                                       golden model (the cache simulator)
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MODEL = HERE.parent / "moe_tile" / "model"
if str(MODEL) not in sys.path:
    sys.path.insert(0, str(MODEL))

import moe_model as mm  # noqa: E402
import moe_ops as ops  # noqa: E402
from moe_rng import Rng  # noqa: E402

SEED = 1
NTOKENS = 8
DATA = HERE / "data"
GOLDEN = HERE.parent / "moe_tile" / "data"
END, TOK, XOUT, EXP, EXP_PF, REP, MARK_E, MARK_R = 0x00, 0x01, 0x02, 0x10, 0x14, 0x20, 0x40, 0x48
TYPE = {"ACT": 1, "PREFETCH": 2, "CONFIG": 3, "RES": 4, "EMBED": 5, "ROW": 6, "ACK": 7}
ALLOCS = ("b2", "b4", "b8", "mixed")
CONFIGS = [(a, p) for p in ("uniform", "skewed") for a in ALLOCS] + [("mixed", "edge")]
LONG = ("mixed", "uniform", 1)
LONG_TOKENS = 32
EDGE_AMPS = [0, 1, 3, 5, 6, 8, 12, 16, 24, 32, 48, 64, 80, 100, 127, 128]


def tape_name(alloc, pattern):
    return f"tape_{alloc}_{pattern}.hex"


# ---- the edge pattern ---------------------------------------------------------------------------------------------
def edge_embed():
    rows = []
    for tok, amp in enumerate(EDGE_AMPS):
        rng = Rng(SEED, "ctrl_edge_embed", tok)
        if tok % 2 == 0:
            signs = [1 if rng.below(2) else -1 for _ in range(ops.D)]
        else:
            signs = [1 if (tok // 2) % 2 == 0 else -1] * ops.D
        rows.append([ops.clamp8(s * amp) for s in signs])
    return rows


def edge_router_rows(layer):
    rng = Rng(SEED, "ctrl_edge_router", layer)
    small = [rng.below(3) - 1 for _ in range(ops.D)]
    mid = [rng.below(13) - 6 for _ in range(ops.D)]
    return [[120] * ops.D, [-120] * ops.D, [0] * ops.D, [0] * ops.D, small, list(small), mid, list(mid)]


def make_model(alloc, pattern):
    if pattern != "edge":
        return mm.Model(SEED, alloc, pattern), mm.gen_tokens(SEED, NTOKENS)
    m = mm.Model(SEED, alloc, "uniform")
    m.embed = edge_embed()
    m.router_rows = [edge_router_rows(layer) for layer in range(ops.L)]
    m.router_words = [ops.pack_router(rows) for rows in m.router_rows]
    return m, list(range(ops.V))


# ---- packets ------------------------------------------------------------------------------------------------------
def hdr(kind):
    return TYPE[kind] << 4


def u8(vec):
    return [v & 0xFF for v in vec]


def tape(alloc, pattern):
    """The tape of one run as a list of (kind, byte) and the number of tokens."""
    m, tokens = make_model(alloc, pattern)
    run = m.run(tokens, prefetch=True)
    nopf = m.run(tokens, prefetch=False)
    stripped = [x for x in run["messages"] if x.kind != "PREFETCH"]
    assert stripped == nopf["messages"], "the messages without prefetch are not the ones with it minus the PREFETCH"
    words = [(TOK, t) for t in tokens]
    for r in run["tokens"]:
        words += [(XOUT, v & 0xFF) for v in r["x"]]
    exp = [[] for _ in range(ops.T)]      # (kind base, byte)
    rep = [[] for _ in range(ops.T)]

    def message(msg, payload, reply):
        exp[msg.tile] += [(EXP_PF if msg.kind == "PREFETCH" else EXP, v) for v in [hdr(msg.kind)] + payload]
        if reply is not None:
            rep[msg.tile] += [(REP, v) for v in reply]

    def mark(k):
        for t in range(ops.T):
            exp[t].append((MARK_E, k))
            rep[t].append((MARK_R, k))

    msgs, pos = run["messages"], 0

    def take():
        nonlocal pos
        pos += 1
        return msgs[pos - 1]

    for _ in range(ops.T):
        msg = take()
        assert msg.kind == "CONFIG" and msg.arg == 0
        message(msg, [0], [hdr("ACK")])
    mark(0)
    for k, r in enumerate(run["tokens"], 1):
        msg = take()
        assert msg.kind == "EMBED" and msg.arg == r["token"] and msg.tile == 0
        message(msg, [msg.arg], [hdr("ROW"), msg.arg] + u8(r["embed"]))
        for rec in r["layers"]:
            for which, key_e, key_x in (("a", "a", "ya"), ("bb", "bb", "yb")):
                msg = take()
                assert msg.kind == "ACT" and msg.layer == rec["layer"] and msg.expert == rec[key_e], (which, msg, rec["layer"])
                assert msg.tile == msg.expert % ops.T
                message(msg, [msg.layer, msg.expert] + u8(rec["xn"]), [hdr("RES"), msg.layer, msg.expert] + u8(rec[key_x]))
            while pos < len(msgs) and msgs[pos].kind == "PREFETCH":
                nxt = take()
                assert nxt.tile == nxt.expert % ops.T
                message(nxt, [nxt.layer, nxt.expert], None)
        mark(k)
    assert pos == len(msgs)
    for t in range(ops.T):
        words += [(base + t, v) for base, v in exp[t]]
    for t in range(ops.T):
        words += [(base + t, v) for base, v in rep[t]]
    words.append((END, 0))
    return words, len(tokens)


def hex_tape(words):
    return "".join(f"{k:02x}{v:02x}\n" for k, v in words)


def router_image(pattern):
    m, _ = make_model("b8", pattern)
    return [w for words in m.router_words for w in words]


def generate():
    files = {}
    for pattern in ("uniform", "skewed", "edge"):
        files[f"router_{pattern}.hex"] = "".join(f"{w:02x}\n" for w in router_image(pattern))
    for alloc, pattern in CONFIGS:
        words, _ = tape(alloc, pattern)
        files[tape_name(alloc, pattern)] = hex_tape(words)
    files.update(sys_files())
    return files


# ---- system bench counters ----------------------------------------------------------------------------------------
def counter_words(tiles):
    """The 4 x 16 words the system bench compares, from the golden per-tile summaries (cache json or CacheSim.summary())."""
    out = []
    for c in tiles:
        rx, tx = c["rx_msgs"], c["tx_msgs"]
        out += [c["act_hit"], c["act_miss"], c["pf_load"], c["words_read"], c["sm_transactions"],
                rx.get("CONFIG", 0), rx.get("EMBED", 0), rx.get("ACT", 0), rx.get("PREFETCH", 0),
                tx.get("ACK", 0), tx.get("ROW", 0), tx.get("RES", 0), c["rx_bytes"], c["tx_bytes"], 0, 0]
    return out


def hex32(words):
    return "".join(f"{w:08x}\n" for w in words)


def sys_files():
    files = {}
    for alloc in ALLOCS:
        for pattern in ("uniform", "skewed"):
            m = mm.Model(SEED, alloc, pattern)
            for pf in (0, 1):
                name = f"cache_{alloc}_{pattern}_pf{pf}.json"
                gold = counter_words(json.loads((GOLDEN / name).read_text())["tiles"])
                again = counter_words(m.run(mm.gen_tokens(SEED, NTOKENS), prefetch=bool(pf))["cache"].summary())
                assert gold == again, f"the golden model and the committed {name} disagree"
                files[f"sys_{alloc}_{pattern}_pf{pf}.hex"] = hex32(gold)
    alloc, pattern, pf = LONG
    m = mm.Model(SEED, alloc, pattern)
    tokens = mm.gen_tokens(SEED, LONG_TOKENS)
    assert tokens[:NTOKENS] == mm.gen_tokens(SEED, NTOKENS)
    run = m.run(tokens, prefetch=bool(pf))
    files["sys_long_tokens.hex"] = mm.hex_lines(tokens)
    files["sys_long_expect.hex"] = mm.hex_lines([v for r in run["tokens"] for v in r["x"]])
    files["sys_long_counters.hex"] = hex32(counter_words(run["cache"].summary()))
    return files


# ---- what the tapes cover -----------------------------------------------------------------------------------------
def coverage(alloc, pattern):
    """Facts about the routing and the normalization of one run, from the golden layer records."""
    m, tokens = make_model(alloc, pattern)
    run = m.run(tokens, prefetch=True)
    c = {"tie_a_bb": 0, "tie_lower": 0, "dlt_ge31": 0, "dlt_0": 0, "same_tile": 0, "ms_clamp": 0, "n": set(), "q": set(),
         "layers": 0, "a_gt_bb": 0, "pf": sum(1 for x in run["messages"] if x.kind == "PREFETCH"), "saturated_x": 0}
    for r in run["tokens"]:
        for rec in r["layers"]:
            lg = rec["logits"]
            a, bb = rec["a"], rec["bb"]
            c["layers"] += 1
            c["tie_a_bb"] += lg[a] == lg[bb]
            c["tie_lower"] += sum(1 for i in range(8) if i not in (a, bb) and lg[i] == lg[bb]) > 0
            c["dlt_ge31"] += rec["dlt"] >= 31
            c["dlt_0"] += rec["dlt"] == 0
            c["same_tile"] += a % ops.T == bb % ops.T
            c["a_gt_bb"] += a > bb
            c["ms_clamp"] += (rec["ss"] >> 4) == 0
            c["n"].add(rec["n"])
            c["q"].add(rec["q"])
            c["saturated_x"] += any(v in (-128, 127) for v in rec["x"])
    return c


def stats():
    files = generate()
    total = sum(len(t) for t in files.values())
    print(f"{len(files)} files, {total} bytes")
    for name, text in files.items():
        print(f"  {name:28s} {len(text):6d} bytes")
    for alloc, pattern in CONFIGS:
        c = coverage(alloc, pattern)
        c["n"], c["q"] = sorted(c["n"]), sorted(c["q"])
        print(f"{alloc:5s} {pattern:8s}", c)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("gen", "check", "stats"))
    ns = ap.parse_args(argv)
    if ns.cmd == "stats":
        stats()
        return 0
    files = generate()
    if ns.cmd == "gen":
        DATA.mkdir(exist_ok=True)
        for old in DATA.glob("*"):
            if old.name not in files:
                old.unlink()
        for name, text in files.items():
            (DATA / name).write_text(text)
        print(f"wrote {len(files)} files, {sum(len(t) for t in files.values())} bytes, to {DATA}")
        return 0
    stale = [n for n, t in files.items() if not (DATA / n).is_file() or (DATA / n).read_text() != t]
    stale += [p.name for p in DATA.glob("*") if p.name not in files]
    if stale:
        print("stale or unexpected:", ", ".join(sorted(stale)))
        return 1
    print("data/ is up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
