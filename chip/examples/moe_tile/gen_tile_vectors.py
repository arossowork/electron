"""Test tapes of the moe-tile tile bench (tb/tb_moe_tile.v), written from the golden model (model/moe_model.py).

    uv run python chip/examples/moe_tile/gen_tile_vectors.py gen     # rewrite tiledata/
    uv run python chip/examples/moe_tile/gen_tile_vectors.py check   # fail if tiledata/ is stale
    uv run python chip/examples/moe_tile/gen_tile_vectors.py stats   # tapes, messages, expected events

A tape is the ordered list of messages ONE tile receives, with everything the bench needs to check the tile. One
message is one line of 88 hex digits = 44 bytes (byte 0 first):

    0       type: 1 ACT, 2 PREFETCH, 3 CONFIG, 5 EMBED (note 8.2); 0 marks the end of the tape (the totals line, below)
    1       tag (4 bits, the sender's choice; the reply must echo it)
    2, 3    header bytes 1 and 2: layer and expert (ACT, PREFETCH), 0 (CONFIG: the payload is reserved, note 8.2), token id
            (EMBED; byte 3: 0). A CONFIG line uses byte 3 for the bench only: the slow-memory image the bench serves from
            this CONFIG on (0 b2, 1 b4, 2 b8, 3 mixed; the allocation of the images, note 4.3 decision A), not sent
    4..19   payload: the 16 xn bytes of an ACT (int8, two's complement); 0 for the others
    20..35  expected reply payload: the 16 y bytes of the RES of an ACT, the 16 row bytes of the ROW of an EMBED
    36..38  events (evt_act_hit, evt_act_miss, evt_pf_load) counted since the start of the tape, after this message
    39      slow-memory transactions this message causes (0 or 1; a CONFIG reads the index table)
    40..41  word address of that transaction (16 bits, big endian);  42..43 its length in words

The last line of a tape has type 0 and carries the totals the golden cache simulator counts for the whole tape, which the
bench compares with what it counts on the wires (bytes 4..5 words of index table read, 6..7 words of records read, 8..9
words of embedding rows read, 10..11 number of slow-memory transactions; 16 bit each, big endian). The three word counts add
up to the golden `words_read` of the tile (in the real-model tapes: `data/cache_<alloc>_<pattern>_pf<pf>.json`, which the
generator compares).

Where every expected value comes from: the golden model run (`Model.run`, the control die's message sequence of note 4.4
and the expert forward pass of note 3), the per-tile cache simulator `CacheSim` (the lookup, the victim, the slow-memory
address and length of note 4.3/4.4/7: records packed back to back, each with its own length), and for the directed tapes
the golden `expert_forward` on records of the model. Replies: ACT -> RES (type 4), EMBED -> ROW (6), CONFIG -> ACK (7),
PREFETCH -> none.

Tape files: real-model tapes `tape_real_<alloc>_<pattern>_pf<0|1>_t<tile>.hex` (the messages of tile 0 and tile 1 of the
8-token run of data/, seed 1; alloc in b2, b4, b8, mixed), and the directed tapes, which run on their own slow-memory images
`slow_dir_<alloc>_t<tile>.hex` (the model's image of the tile with the shifts sh1 and sh2 in the record headers changed to a
different value in every record: the golden experts of the model have the same shifts for most experts, which hides a tile
that reads the header of the wrong slot; the expected results are the golden `expert_forward` on these records):

    tape_dir_<alloc>_t<tile>      the cache scenarios of note 4.4 (hit, miss, eviction, prefetch, CONFIG in the middle) on the images of
                                  alloc b2, b4, b8 and mixed (records of 2, 4, 8, 4 bits)
    tape_dirmix_t<tile>           mixed image: records of 2, 4 and 8 bits are loaded, evicted and reloaded in a loop into the same slot
                                  pair, so every slot holds in turn records of all three precisions (a slot that held an 8-bit
                                  record gets a 2-bit one, and the other way round)
    tape_dircfg_t<tile>           CONFIG that switches the image (the bench serves another image from that CONFIG on): the index
                                  table, the offsets and the lengths are read again at every CONFIG
"""

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "model"))

import moe_model as mm  # noqa: E402
import moe_ops as ops  # noqa: E402
from moe_cache import CacheSim, msg  # noqa: E402
from moe_rng import Rng  # noqa: E402

OUT = HERE / "tiledata"
DATA = HERE / "data"
SEED = 1
TILES = (0, 1)                  # real-model tapes are written for these tiles (any tile works: gen --tiles)
REC = 44                        # bytes per line
T_END, T_ACT, T_PF, T_CONFIG, T_EMBED = 0, 1, 2, 3, 5
ALLOCS = mm.ALLOCS              # b2, b4, b8, mixed: also the image banks of the bench (CONFIG byte 3)


def totals_line(counters):
    """The type-0 line that ends a tape: what the golden cache simulator counted for this tile (see the docstring)."""
    c = counters
    row = [T_END, 0, 0, 0]
    for key in ("words_index", "words_records", "words_embed", "sm_transactions"):
        row += divmod(c[key], 256)
    row += [0] * (REC - len(row))
    assert len(row) == REC and all(0 <= v < 256 for v in row)
    return "".join(f"{v:02x}" for v in row)


class Tape:
    """Builds the lines of one tape of one tile and the expected cache results with the golden cache simulator.

    `alloc` is the allocation of the image the tile starts with (a name of ALLOCS or a grid); a CONFIG with another
    `alloc` switches the image (the bench serves it from that CONFIG on) and the simulator reads its index again."""

    def __init__(self, tile, alloc="b8"):
        self.tile = tile
        self.alloc = alloc
        self.sim = CacheSim(alloc=self._grid(alloc))
        self.recs = []
        self.ev = [0, 0, 0]
        self.results = []                       # (kind, result, sm_addr, sm_words) per message, for the cross-check

    @staticmethod
    def _grid(alloc):
        return mm.resolve_alloc(SEED, alloc)[1]

    def _set_alloc(self, alloc):
        grid = self._grid(alloc)
        per = ops.N // ops.T
        bits = [grid[ops.expert_of(self.tile, n)[0]][ops.expert_of(self.tile, n)[1]] for n in range(ops.L * per)]
        self.sim.rec_bits[self.tile] = bits
        self.sim.rec_offset[self.tile] = ops.record_offsets(bits)
        self.alloc = alloc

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

    def config(self, alloc=None):
        """CONFIG(0); `alloc`: the image that is served from here on (default: the same one)."""
        if alloc is not None and alloc != self.alloc:
            self._set_alloc(alloc)
        self._add("CONFIG", T_CONFIG, 0, ALLOCS.index(self.alloc), [], [], arg=0)

    def act(self, layer, expert, xn, y):
        self._add("ACT", T_ACT, layer, expert, xn, y, layer=layer, expert=expert)

    def prefetch(self, layer, expert):
        self._add("PREFETCH", T_PF, layer, expert, [], [], layer=layer, expert=expert)

    def embed(self, token, row):
        self._add("EMBED", T_EMBED, token, 0, [], row, arg=token)

    def counters(self):
        return self.sim.counters[self.tile]

    def text(self, limit=None):
        recs = self.recs if limit is None else self.recs[:limit]
        end = [totals_line(self.counters())] if limit is None else []
        return "".join(r + "\n" for r in recs + end)


# ---- real-model tapes ---------------------------------------------------------------------------------------------
def golden_cache(alloc, pattern, pf):
    return json.loads((DATA / f"cache_{alloc}_{pattern}_pf{pf}.json").read_text())


def real_tape(model, run, tile, alloc, pattern, pf):
    """The tile's messages of a golden run, in arrival order, with the payloads of the golden layers."""
    tape = Tape(tile, alloc)
    tape.sim = CacheSim(alloc=model.alloc)
    for m in run["messages"][:model.ctl.tiles]:                       # the CONFIG messages
        if m.tile == tile:
            tape.config()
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
    # and the words read from the slow memory must be the ones the committed golden counters say (data/cache_*.json)
    gold = golden_cache(alloc, pattern, pf)["tiles"][tile]
    mine = tape.counters()
    for key in ("words_read", "words_index", "words_records", "words_embed", "sm_transactions", "act_hit", "act_miss",
                "pf_load"):
        assert mine[key] == gold[key], f"{alloc} {pattern} pf{pf} tile {tile}: {key} {mine[key]} != golden {gold[key]}"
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
    """The record of (layer, e) as the directed images hold it: the model's record with another sh1 and sh2 per record
    (the precision code in word 0 stays; sh1 stays below 32)."""
    n = ops.tag_of(layer, e)
    w = list(model.record(layer, e))
    w[0] = (w[0] & ~31) | ((w[0] & 31) + n % 4) % 32
    w[1] = (w[1] + (n + 1) % 4) % 32
    return w


def dir_image(model, tile):
    """Slow-memory image of a tile for the directed tapes: the model's image (index table, embedding table) with the
    records of dir_record at their packed offsets."""
    img = model.slow_image(tile)
    offs = ops.record_offsets(model.tile_bits(tile))
    for n, off in enumerate(offs):
        layer, e = ops.expert_of(tile, n)
        rec = dir_record(model, layer, e)
        img[off:off + len(rec)] = rec
    return img


class Directed:
    """Scenario builder: records of the tile (n = 0..3) with the precision of the image in service, random xn vectors."""

    def __init__(self, tile, models, name, alloc):
        self.tile, self.models = tile, models           # models: {alloc name: Model}
        self.alloc = alloc
        self.tape = Tape(tile, alloc)
        self.rng = Rng(SEED, "tile", name, tile)
        self.kinds = ["rand", "max", "min", "alt", "rand"]
        self.k = 0

    @staticmethod
    def le(n, tile):
        return ops.expert_of(tile, n)                   # local record n -> (layer, expert)

    def config(self, alloc=None):
        if alloc is not None:
            self.alloc = alloc
        self.tape.config(self.alloc)

    def act(self, n):
        layer, e = self.le(n, self.tile)
        xn = _xn(self.rng, self.kinds[self.k % len(self.kinds)])
        self.k += 1
        m = self.models[self.alloc]
        words = dir_record(m, layer, e)
        y = ops.expert_forward(words, m.alloc[layer][e], xn)[2]
        self.tape.act(layer, e, xn, y)

    def pf(self, n):
        self.tape.prefetch(*self.le(n, self.tile))

    def embed(self, token):
        row = self.models[self.alloc].embed[token] if self.tile == 0 else [0] * 16
        self.tape.embed(token, row)


def directed_cache(tile, alloc, models):
    """The cache scenarios of note 4.4 on records R0..R3 of the tile (slot 0 and 1, valid bits, mru, flush)."""
    s = Directed(tile, models, f"dir{alloc}", alloc)
    s.config()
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
    s.config()          # CONFIG in the middle of a run: flush, mru = 0, the index is read again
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


def directed_mixed_loop(tile, models):
    """Records of 2, 4, 8 and 4 bits (R0..R3 of the mixed image) cycle through the two slots: every slot gets, in turn,
    records of all three precisions, each load replaces a record of another precision (a slot that held an 8-bit record
    gets a 2-bit one, and the other way round), by ACT and by PREFETCH, in several orders, with a CONFIG in the middle
    that restarts the slot assignment."""
    s = Directed(tile, models, "dirmix", "mixed")
    s.config()
    for rnd in range(3):
        for n in (0, 1, 2, 3):            # a cycle of 4 records through 2 slots: every access misses
            s.act(n)
        s.pf(0)                            # R0 over R2 or R3's slot, whatever the policy says: the simulator knows
        s.act(0)
        s.act(2)
        s.pf(1)
        s.act(1)
        s.act(3)
        s.act(2)
        s.act(0)
        if rnd == 1:
            s.config()                     # the slot assignment restarts at slot 0
    for n in (2, 0, 2, 0, 3, 2, 1, 2, 3, 0):
        s.act(n)
    for n in (2, 0, 1, 3, 2, 0, 3, 1):    # prefetch ahead of every ACT: the load of the next record comes before it
        s.pf(n)
        s.act(n)
    return s.tape


def directed_config_images(tile, models):
    """CONFIG with another image in service: the index table, hence the offset of every record and the precision and
    the length of every load, change; the cache is flushed. The bench serves the image of the CONFIG from that
    CONFIG on, after the tile has finished everything before it."""
    s = Directed(tile, models, "dircfg", "b4")
    s.config()
    s.act(0)
    s.act(1)
    s.act(0)            # hit at 4 bits
    s.config("b2")      # image of 2-bit records: 66-word records at 0, 66, 132, 198
    s.act(0)            # miss (flush; 66 words at address 0)
    s.act(3)            # miss: address 198
    s.act(0)            # hit
    s.pf(2)             # loads over the least recently used
    s.act(2)
    s.config("b8")
    s.act(3)            # miss at 8 bits: address 774, 258 words
    s.act(1)
    s.act(3)            # hit
    s.embed(7)
    s.act(2)            # miss, evicts the LRU
    s.config("mixed")   # offsets 0, 66, 196, 454; lengths 66, 130, 258, 130
    s.act(3)            # miss: 130 words at 454
    s.act(0)            # miss: 66 words at 0
    s.act(2)            # miss: 258 words at 196
    s.act(3)            # miss: the slot of R0 was the least recently used
    s.config("b2")      # back to uniform: the index read again, not remembered from before
    s.act(2)            # miss at 66 * 2
    s.act(2)            # hit
    s.config("mixed")
    s.act(1)            # miss: 130 words at 66
    s.act(1)            # hit
    s.act(2)            # miss
    s.act(0)            # miss
    return s.tape


# ---- all files ----------------------------------------------------------------------------------------------------
def generate(tiles=TILES):
    files = {}
    tokens = mm.gen_tokens(SEED, 8)
    models = {a: mm.Model(SEED, a, "uniform") for a in ALLOCS}
    for alloc in ALLOCS:
        for pattern in mm.PATTERNS:
            m = models[alloc] if pattern == "uniform" else mm.Model(SEED, alloc, pattern)
            for pf in (0, 1):
                run = m.run(tokens, prefetch=bool(pf))
                for t in tiles:
                    tape = real_tape(m, run, t, alloc, pattern, pf)
                    files[f"tape_real_{alloc}_{pattern}_pf{pf}_t{t}.hex"] = tape.text()
        for t in tiles:
            files[f"tape_dir_{alloc}_t{t}.hex"] = directed_cache(t, alloc, models).text()
            files[f"slow_dir_{alloc}_t{t}.hex"] = mm.hex_lines(dir_image(models[alloc], t))
    for t in tiles:
        files[f"tape_dirmix_t{t}.hex"] = directed_mixed_loop(t, models).text()
        files[f"tape_dircfg_t{t}.hex"] = directed_config_images(t, models).text()
    return files


def write(files, out=OUT):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (out / name).write_text(text)


def stats(files):
    files = {n: t for n, t in files.items() if n.startswith("tape_")}
    print(f"{'tape':44} {'msgs':>5} {'ACT':>4} {'PF':>3} {'CFG':>3} {'EMB':>3} {'hit':>4} {'miss':>4} {'pfld':>4} {'sm tx':>5} "
          f"{'idx':>4} {'rec':>5} {'emb':>4}")
    total = 0
    for name, text in sorted(files.items()):
        recs = [bytes.fromhex(ln) for ln in text.split()]
        end, recs = recs[-1], recs[:-1]
        assert end[0] == T_END
        kinds = [r[0] for r in recs]
        last = recs[-1]
        w = [int.from_bytes(end[4 + 2 * i:6 + 2 * i], "big") for i in range(4)]
        print(f"{name:44} {len(recs):5d} {kinds.count(T_ACT):4d} {kinds.count(T_PF):3d} {kinds.count(T_CONFIG):3d} "
              f"{kinds.count(T_EMBED):3d} {last[36]:4d} {last[37]:4d} {last[38]:4d} {sum(r[39] for r in recs):5d} "
              f"{w[0]:4d} {w[1]:5d} {w[2]:4d}")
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
