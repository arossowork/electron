"""Test tapes of the moe-tile tile bench (tb/tb_moe_tile.v), written from the golden model (model/moe_model.py).

    uv run python chip/examples/moe_tile/gen_tile_vectors.py gen     # rewrite tiledata/
    uv run python chip/examples/moe_tile/gen_tile_vectors.py check   # fail if tiledata/ is stale
    uv run python chip/examples/moe_tile/gen_tile_vectors.py stats   # tapes, messages, expected events

A tape is the ordered list of messages ONE tile receives, with everything the bench needs to check the tile. One
message is one line of 88 hex digits = 44 bytes (byte 0 first):

    0       type: 1 ACT, 2 PREFETCH, 3 CONFIG, 5 EMBED (note 8.2); 0 marks the end of the tape (no more lines needed)
    1       tag (4 bits, the sender's choice; the reply must echo it)
    2, 3    header bytes 1 and 2: layer and expert (ACT, PREFETCH), precision b (CONFIG), token id (EMBED; byte 3: 0)
    4..19   payload: the 16 xn bytes of an ACT (int8, two's complement); 0 for the others
    20..35  expected reply payload: the 16 y bytes of the RES of an ACT, the 16 row bytes of the ROW of an EMBED
    36..38  events (evt_act_hit, evt_act_miss, evt_pf_load) counted since the start of the tape, after this message
    39      slow-memory transactions this message causes (0 or 1)
    40..41  word address of that transaction (16 bits, big endian);  42..43 its length in words

Where every expected value comes from: the golden model run (`Model.run`, the control die's message sequence of note 4.4
and the expert forward pass of note 3), the per-tile cache simulator `CacheSim` (the lookup, the victim, the slow-memory
address and length of note 4.3/4.4/7), and for the directed tapes the golden `expert_forward` on records of the
model. Replies: ACT -> RES (type 4), EMBED -> ROW (6), CONFIG -> ACK (7), PREFETCH -> none.

Tape files (and the images of the directed tapes): real-model tapes `tape_real_b<b>_<pattern>_pf<0|1>_t<tile>.hex` (the messages of tile 0 and tile 1 of the
8-token run of data/, seed 1), directed tapes `tape_dir_b<b>_t<tile>.hex` (cache scenarios of note 4.4) with their own slow-memory images
`slow_dir_b<b>_t<tile>.hex` (the model's image of the tile with the shifts sh1 and sh2 in the record headers changed
to a different value in every record: the golden experts of the model have the same shifts for most experts, which hides
a tile that reads the header of the wrong slot; the expected results are the golden `expert_forward` on these records) and `tape_dirprec_t<tile>.hex` (CONFIG with a
precision change in the middle of a run; the bench switches the slow-memory image with every CONFIG).
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "model"))

import moe_model as mm  # noqa: E402
import moe_ops as ops  # noqa: E402
from moe_cache import CacheSim, msg  # noqa: E402
from moe_rng import Rng  # noqa: E402

OUT = HERE / "tiledata"
SEED = 1
TILES = (0, 1)                  # real-model tapes are written for these tiles (any tile works: gen --tiles)
REC = 44                        # bytes per line
T_ACT, T_PF, T_CONFIG, T_EMBED = 1, 2, 3, 5


class Tape:
    """Builds the lines of one tape of one tile and the expected cache results with the golden cache simulator."""

    def __init__(self, tile):
        self.tile = tile
        self.sim = CacheSim()
        self.recs = []
        self.ev = [0, 0, 0]
        self.results = []                       # (kind, result, sm_addr, sm_words) per message, for the cross-check

    def _add(self, kind, typ, b1, b2, payload, reply, **kw):
        m = msg(kind, self.tile, **kw)
        e = self.sim.process(m)
        res = e.get("result")
        for i, name in enumerate(("act_hit", "act_miss", "pf_load")):
            self.ev[i] += res == name
        sm = 1 if "sm_words" in e else 0
        tag = (3 * len(self.recs) + 1) & 15
        row = ([typ, tag, b1 & 255, b2 & 255] + [v & 255 for v in payload] + [0] * (16 - len(payload)) +
               [v & 255 for v in reply] + [0] * (16 - len(reply)) + [x & 255 for x in self.ev] +
               [sm, *divmod(e.get("sm_addr", 0), 256), *divmod(e.get("sm_words", 0), 256)])
        assert len(row) == REC and all(0 <= v < 256 for v in row)
        self.recs.append("".join(f"{v:02x}" for v in row))
        self.results.append((kind, res, e.get("sm_addr"), e.get("sm_words")))

    def config(self, b):
        self._add("CONFIG", T_CONFIG, b, 0, [], [], arg=b)

    def act(self, layer, expert, xn, y):
        self._add("ACT", T_ACT, layer, expert, xn, y, layer=layer, expert=expert)

    def prefetch(self, layer, expert):
        self._add("PREFETCH", T_PF, layer, expert, [], [], layer=layer, expert=expert)

    def embed(self, token, row):
        self._add("EMBED", T_EMBED, token, 0, [], row, arg=token)

    def text(self, limit=None):
        recs = self.recs if limit is None else self.recs[:limit]
        return "".join(r + "\n" for r in recs)


# ---- real-model tapes ---------------------------------------------------------------------------------------------
def real_tape(model, run, tile):
    """The tile's messages of a golden run, in arrival order, with the payloads of the golden layers."""
    tape = Tape(tile)
    for m in run["messages"][:model.ctl.tiles]:                       # the CONFIG messages
        if m.tile == tile:
            tape.config(m.arg)
    for tok in run["tokens"]:
        for m in tok["messages"]:
            if m.tile != tile:
                continue
            if m.kind == "EMBED":
                tape.embed(m.arg, tok["embed"] if tile == 0 else [0] * 16)
            elif m.kind == "PREFETCH":
                tape.prefetch(m.layer, m.expert)
            else:
                rec = tok["layers"][m.layer]
                assert m.expert in (rec["a"], rec["bb"])
                tape.act(m.layer, m.expert, rec["xn"], rec["ya"] if m.expert == rec["a"] else rec["yb"])
    # the golden cache trace of the whole run must agree with the tape builder (same result, address, length)
    trace = run["cache"].trace[tile]
    assert len(trace) == len(tape.results)
    for t, (kind, res, addr, words) in zip(trace, tape.results):
        assert t["kind"] == kind and t.get("result") == res and t.get("sm_addr") == addr and t.get("sm_words") == words
    return tape


# ---- directed tapes -----------------------------------------------------------------------------------------------
def _xn(rng, kind):
    if kind == "max":
        return [127] * 16
    if kind == "min":
        return [-128] * 16
    if kind == "alt":
        return [127 if i % 2 else -128 for i in range(16)]
    return [ops.clamp8(rng.normal(11)) for _ in range(16)]


def dir_record(model, layer, e):
    """The record of (layer, e) as the directed images hold it: the model's record with another sh1 and sh2 per record."""
    n = ops.tag_of(layer, e)
    w = list(model.record(layer, e))
    w[0] += n % 4
    w[1] += (n + 1) % 4
    return w


def dir_image(model, tile):
    """Slow-memory image of a tile for the directed tapes: the model's image with the records of dir_record."""
    img = model.slow_image(tile)
    rw = ops.record_words(model.bits)
    for layer in range(ops.L):
        for e in range(tile, ops.N, ops.T):
            n = ops.tag_of(layer, e)
            img[n * rw:(n + 1) * rw] = dir_record(model, layer, e)
    return img


class Directed:
    """Scenario builder: records of the tile (n = 0..3) at the precision of the models given, random xn vectors."""

    def __init__(self, tile, models, name):
        self.tile, self.models = tile, models           # models: {b: Model}
        self.tape = Tape(tile)
        self.rng = Rng(SEED, "tile", name, tile)
        self.b = None
        self.kinds = ["rand", "max", "min", "alt", "rand"]
        self.k = 0

    @staticmethod
    def le(n, tile):
        return n >> 1, tile + 4 * (n & 1)               # local record n -> (layer, expert)

    def config(self, b):
        self.b = b
        self.tape.config(b)

    def act(self, n):
        layer, e = self.le(n, self.tile)
        xn = _xn(self.rng, self.kinds[self.k % len(self.kinds)])
        self.k += 1
        words = dir_record(self.models[self.b], layer, e)
        y = ops.expert_forward(words, self.b, xn)[2]
        self.tape.act(layer, e, xn, y)

    def pf(self, n):
        self.tape.prefetch(*self.le(n, self.tile))

    def embed(self, token):
        row = self.models[self.b or 8].embed[token] if self.tile == 0 else [0] * 16
        self.tape.embed(token, row)


def directed_cache(tile, b, models):
    """The cache scenarios of note 4.4 on records R0..R3 of the tile (slot 0 and 1, valid bits, mru, flush)."""
    s = Directed(tile, models, f"dir{b}")
    s.config(b)
    s.pf(0)             # PREFETCH of a non-resident record: loads slot 0 (evt_pf_load)
    s.pf(0)             # PREFETCH of a resident record: only most recently used, no event, no load
    s.act(0)            # hit on the prefetched record
    s.embed(3)          # EMBED does not touch the cache
    s.act(1)            # miss, lowest invalid slot (1); mru = 1
    s.pf(0)             # resident: R0 becomes the most recently used
    s.act(2)            # miss: the victim is the least recently used, R1 (slot 1), not R0
    s.act(0)            # hit: R0 survived
    s.act(1)            # miss: R1 was evicted; R0 is mru, so the victim is R2
    s.act(2)            # miss: R2 was evicted; the victim is R0 (mru is R1)
    s.act(1)            # hit
    s.act(1)            # hit again (two ACTs in a row to the same record)
    s.act(2)            # hit
    s.config(b)         # CONFIG in the middle of a run: flush, mru = 0
    s.act(2)            # miss (it was resident before the flush), lowest invalid slot = 0
    s.act(3)            # miss, the other slot (1)
    s.act(2)            # hit: it still sits in slot 0 (R3 did not take it)
    s.act(3)            # hit
    s.pf(0)             # PREFETCH loads: the victim is R2 (mru is R3's slot)
    s.act(3)            # hit
    s.act(2)            # miss: R2 was evicted by the prefetch
    s.embed(15)
    s.pf(1)             # loads R1 over R3 or R0: the least recently used
    s.act(0)            # result depends on the policy: the simulator knows
    s.act(1)
    s.pf(3)
    s.act(3)
    s.act(0)
    s.act(2)
    return s.tape


def directed_precision(tile, models):
    """CONFIG with a precision change in the middle of a run: the stride of the records and the length of a load change
    and the cache is flushed; the bench switches to the slow-memory image of the new precision."""
    s = Directed(tile, models, "dirprec")
    s.config(4)
    s.act(0)
    s.act(1)
    s.act(0)            # hit at 4 bits
    s.config(2)
    s.act(0)            # miss at 2 bits (flush; 66 words at address 0)
    s.act(3)            # miss: address 3 * 66
    s.act(0)            # hit
    s.pf(2)             # loads over the least recently used
    s.act(2)
    s.config(8)
    s.act(3)            # miss at 8 bits: address 3 * 258
    s.act(1)
    s.act(3)            # hit
    s.embed(7)
    s.act(2)            # miss, evicts the LRU
    s.config(2)
    s.act(2)            # flush at the same precision: miss
    s.act(2)            # hit
    s.config(4)
    s.act(1)            # miss at 4 bits again
    s.act(1)            # hit
    return s.tape


# ---- all files ----------------------------------------------------------------------------------------------------
def generate(tiles=TILES):
    files = {}
    tokens = mm.gen_tokens(SEED, 8)
    models = {b: mm.Model(SEED, b, "uniform") for b in ops.BITS}
    for b in ops.BITS:
        for pattern in mm.PATTERNS:
            m = models[b] if pattern == "uniform" else mm.Model(SEED, b, pattern)
            for pf in (0, 1):
                run = m.run(tokens, prefetch=bool(pf))
                for t in tiles:
                    tape = real_tape(m, run, t)
                    files[f"tape_real_b{b}_{pattern}_pf{pf}_t{t}.hex"] = tape.text()
        for t in tiles:
            files[f"tape_dir_b{b}_t{t}.hex"] = directed_cache(t, b, models).text()
            files[f"slow_dir_b{b}_t{t}.hex"] = mm.hex_lines(dir_image(models[b], t))
    for t in tiles:
        files[f"tape_dirprec_t{t}.hex"] = directed_precision(t, models).text()
    return files


def write(files, out=OUT):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text)


def stats(files):
    files = {n: t for n, t in files.items() if n.startswith("tape_")}
    print(f"{'tape':44} {'msgs':>5} {'ACT':>4} {'PF':>3} {'CFG':>3} {'EMB':>3} {'hit':>4} {'miss':>4} {'pfld':>4} {'sm tx':>5}")
    total = 0
    for name, text in sorted(files.items()):
        recs = [bytes.fromhex(ln) for ln in text.split()]
        kinds = [r[0] for r in recs]
        last = recs[-1]
        print(f"{name:44} {len(recs):5d} {kinds.count(T_ACT):4d} {kinds.count(T_PF):3d} {kinds.count(T_CONFIG):3d} "
              f"{kinds.count(T_EMBED):3d} {last[36]:4d} {last[37]:4d} {last[38]:4d} {sum(r[39] for r in recs):5d}")
        total += len(text)
    print(f"{len(files)} tapes, {total} bytes")


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=("gen", "check", "stats"))
    ns = ap.parse_args(argv)
    files = generate()
    if ns.cmd == "gen":
        for old in OUT.glob("*.hex"):
            if old.name not in files:
                old.unlink()
        write(files)
        print(f"wrote {len(files)} files to {OUT}")
    elif ns.cmd == "check":
        stale = [n for n, t in files.items() if not (OUT / n).is_file() or (OUT / n).read_text() != t]
        extra = [p.name for p in OUT.glob("*") if p.name not in files]
        if stale or extra:
            print("stale or unknown tape files:", stale + extra, file=sys.stderr)
            return 1
        print(f"{len(files)} tapes are up to date")
    else:
        stats(files)
    return 0


if __name__ == "__main__":
    sys.exit(main())
