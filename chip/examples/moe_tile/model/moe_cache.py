"""Control-die message sequence and per-tile cache simulator of the moe-tile golden model (docs/moe-tile.md 4.3, 4.4, 8, 7).

`Control` produces the messages the control die sends, in its send order, from the routing decisions alone (the
messages do not depend on any data value). `CacheSim` consumes messages and applies the policy of note 4.4 per tile.
Both work on the real model (moe_model.Model.run) and on a synthetic routing trace (`synthetic_routes`). Floats are
used only in `synthetic_routes`.
"""

from typing import NamedTuple

from moe_ops import D, EMBED_BASE, INDEX_BASE, INDEX_WORDS, L, N, S, T, expert_of, record_offsets, record_words, tag_of
from moe_rng import Rng

# Packet types (note 8.2) and lengths: header byte + payload.
TYPE = {"ACT": 1, "PREFETCH": 2, "CONFIG": 3, "RES": 4, "EMBED": 5, "ROW": 6, "ACK": 7}
NBYTES = {"ACT": 1 + 2 + D, "PREFETCH": 1 + 2, "CONFIG": 1 + 1, "RES": 1 + 2 + D, "EMBED": 1 + 1, "ROW": 1 + 1 + D, "ACK": 1}
SM_ADDR_BITS = 24                   # note 7: 25 + 8n cycles for n words


class Msg(NamedTuple):
    """One packet from the control die to a tile. `arg` is the precision of a CONFIG, the token id of an EMBED, and
    None otherwise; `layer` and `expert` are None for CONFIG and EMBED. `nbytes` includes the header byte."""
    kind: str
    tile: int
    layer: int | None
    expert: int | None
    arg: int | None
    nbytes: int

    def as_dict(self):
        d = {"kind": self.kind, "type": TYPE[self.kind], "tile": self.tile, "layer": self.layer, "expert": self.expert,
             "arg": self.arg, "bytes": self.nbytes}
        return {k: v for k, v in d.items() if v is not None}


def msg(kind, tile, layer=None, expert=None, arg=None):
    return Msg(kind, tile, layer, expert, arg, NBYTES[kind])


class Control:
    """The control die's message generation: CONFIG at start, EMBED per token, per layer the two ACTs (a first) and
    the PREFETCH requests of note 4.4. `last[l]` is (a, bb) of the previous time layer l ran, empty at start."""

    def __init__(self, layers=L, experts=N, tiles=T, prefetch=True, skip_busy=False):
        # note 4.4: PREFETCH goes to every owning tile of the remembered experts, also to tiles that just got an ACT.
        # skip_busy=True (the first version of the rule, not the note's) skips those tiles: exploration only
        self.layers, self.experts, self.tiles, self.prefetch, self.skip_busy = layers, experts, tiles, prefetch, skip_busy
        self.last = [None] * layers

    def start(self, bits=None):
        """`start`: CONFIG(0) to every tile, in tile order (the payload byte is reserved and 0: the precision is a
        property of each record, note 4.3 decision A; `bits` is accepted and ignored); the prediction memory is cleared."""
        self.last = [None] * self.layers
        return [msg("CONFIG", t, arg=0) for t in range(self.tiles)]

    def embed(self, token):
        return [msg("EMBED", 0, arg=token)]

    def route(self, layer, a, bb):
        """Steps 5 (update of `last[layer]`), 7 (dispatch) and 8 (prefetch) of the layer algorithm."""
        self.last[layer] = (a, bb)
        out = [msg("ACT", a % self.tiles, layer, a), msg("ACT", bb % self.tiles, layer, bb)]
        if self.prefetch:
            busy = {a % self.tiles, bb % self.tiles} if self.skip_busy else set()
            nxt = (layer + 1) % self.layers
            for e in self.last[nxt] or ():
                if e % self.tiles not in busy:
                    out.append(msg("PREFETCH", e % self.tiles, nxt, e))
        return out


POLICIES = ("lru", "lfu", "lfu_age", "perlayer")


class TileCache:
    """One tile's fast memory as a cache of `slots` records (note 4.4). Policy `lru`: the note's rule, with 2 slots one
    `mru` bit; `slots` > 2 uses true least-recently-used. The other policies (decision B of the note):

    - `lfu`: a counter per record n (8 bits, saturating at 255), counted at every ACT of that record (hit or miss), never
      by PREFETCH, kept while the record is not resident, cleared by `config`. The victim is the lowest-numbered
      invalid slot, else the resident record with the lowest counter, a tie going to the least recently used of the tied.
    - `lfu_age`: as `lfu`, but when an increment would pass 255 every counter is halved first (rounding down).
    - `perlayer`: slot s serves layer s*layers//slots (needs slots % layers == 0); inside a partition the rule is `lru`.

    The counter of an ACT is incremented when the ACT arrives, before the lookup (so before the victim is chosen)."""

    def __init__(self, slots=S, policy="lru", layers=L, per_layer=N // T):
        if policy not in POLICIES:
            raise ValueError(f"policy {policy!r}: expected one of {POLICIES}")
        if policy == "perlayer" and slots % layers:
            raise ValueError(f"policy perlayer needs the slot count ({slots}) to be a multiple of the layers ({layers})")
        self.slots, self.policy, self.layers, self.per_layer = slots, policy, layers, per_layer
        self.config()

    def config(self):
        """CONFIG: clear all valid bits and the use counters, reset the recency (mru = 0)."""
        self.tag = [None] * self.slots
        self.age = list(range(self.slots))      # slot order, least recently used first
        self.count = {}

    def _touch(self, slot):
        self.age.remove(slot)
        self.age.append(slot)

    def _bump(self, n):
        c = self.count.get(n, 0)
        if c == 255:
            if self.policy != "lfu_age":
                return                          # lfu: saturated
            self.count = {k: v >> 1 for k, v in self.count.items()}
            c = self.count[n]
        self.count[n] = c + 1

    def _candidates(self, n):
        if self.policy != "perlayer":
            return range(self.slots)
        layer = n // self.per_layer
        return [s for s in range(self.slots) if s * self.layers // self.slots == layer]

    def lookup(self, n, act=True):
        """The lookup shared by ACT (`act`) and PREFETCH. Returns (hit, slot, evicted_tag): on a miss the victim is the
        lowest-numbered invalid slot, else chosen by the policy (lru: the least recently used); the record is loaded
        into it (the caller counts the load), the tag is set and the victim becomes the most recently used."""
        if act and self.policy in ("lfu", "lfu_age"):
            self._bump(n)
        for s in range(self.slots):
            if self.tag[s] == n:
                self._touch(s)
                return True, s, None
        cands = self._candidates(n)
        invalid = [s for s in cands if self.tag[s] is None]
        if invalid:
            victim = invalid[0]
        elif self.policy in ("lfu", "lfu_age"):
            victim = min(cands, key=lambda s: (self.count.get(self.tag[s], 0), self.age.index(s)))
        else:
            victim = min(cands, key=self.age.index)
        evicted = self.tag[victim]
        self.tag[victim] = n
        self._touch(victim)
        return False, victim, evicted


def _counters():
    return {"act_hit": 0, "act_miss": 0, "pf_load": 0, "pf_hit": 0, "evictions": 0, "acts": 0, "configs": 0,
            "embeds": 0, "rx_msgs": {}, "rx_bytes": 0, "tx_msgs": {}, "tx_bytes": 0, "words_read": 0,
            "words_index": 0, "words_records": 0, "words_embed": 0, "sm_words": 0, "sm_transactions": 0, "sm_cycles": 0}


def uniform_alloc(b, layers=L, experts=N):
    return [[b] * experts for _ in range(layers)]


class CacheSim:
    """Per-tile cache, counters and ordered trace for a sequence of control-to-tile messages.

    `alloc` is the precision of every record: an int (all records of that precision) or a grid alloc[layer][expert]
    (default: 8 bits). A miss reads the 2 + 32 b words of that record from its packed address; CONFIG reads the four
    index words (note 4.3, decision A). `words_read` counts every word read from the slow memory (records, index,
    embedding rows); `sm_words` is the same number under its older name."""

    def __init__(self, tiles=T, slots=S, layers=L, experts=N, policy="lru", alloc=8):
        self.tiles, self.slots, self.layers, self.experts, self.policy = tiles, slots, layers, experts, policy
        self.cache = [TileCache(slots, policy, layers, experts // tiles) for _ in range(tiles)]
        self.alloc = uniform_alloc(alloc, layers, experts) if isinstance(alloc, int) else alloc
        per = experts // tiles
        self.rec_bits = [[self.alloc[expert_of(t, n, experts, tiles)[0]][expert_of(t, n, experts, tiles)[1]]
                          for n in range(layers * per)] for t in range(tiles)]
        self.rec_offset = [record_offsets(b) for b in self.rec_bits]
        self.counters = [_counters() for _ in range(tiles)]
        self.trace = [[] for _ in range(tiles)]
        self.seq = 0

    def _reply(self, t, kind):
        c = self.counters[t]
        c["tx_msgs"][kind] = c["tx_msgs"].get(kind, 0) + 1
        c["tx_bytes"] += NBYTES[kind]
        # the reply is not in the trace: one RES per ACT, ROW per EMBED, ACK per CONFIG, in the order received

    def _sm_read(self, t, words):
        c = self.counters[t]
        c["sm_words"] += words
        c["words_read"] += words
        c["sm_transactions"] += 1
        c["sm_cycles"] += SM_ADDR_BITS + 1 + 8 * words      # note 7: 25 + 8n cycles

    def process(self, m):
        """Apply one message in arrival order; returns the trace entry of the received packet."""
        t = m.tile
        c = self.counters[t]
        c["rx_msgs"][m.kind] = c["rx_msgs"].get(m.kind, 0) + 1
        c["rx_bytes"] += m.nbytes
        entry = {"seq": self.seq, "kind": m.kind, "bytes": m.nbytes}
        entry.update({k: v for k, v in (("layer", m.layer), ("expert", m.expert), ("arg", m.arg)) if v is not None})
        self.seq += 1
        if m.kind == "CONFIG":
            self.cache[t].config()
            c["configs"] += 1
            self._sm_read(t, INDEX_WORDS)                   # the four index words (note 4.3, decision A)
            c["words_index"] += INDEX_WORDS
            entry.update(sm_addr=INDEX_BASE, sm_words=INDEX_WORDS)
            self.trace[t].append(entry)
            self._reply(t, "ACK")
        elif m.kind == "EMBED":
            c["embeds"] += 1
            self._sm_read(t, D)
            c["words_embed"] += D
            entry.update(sm_addr=EMBED_BASE + D * m.arg, sm_words=D)
            self.trace[t].append(entry)
            self._reply(t, "ROW")
        elif m.kind in ("ACT", "PREFETCH"):
            n = tag_of(m.layer, m.expert, self.experts, self.tiles)
            hit, slot, evicted = self.cache[t].lookup(n, act=m.kind == "ACT")
            if m.kind == "ACT":
                c["acts"] += 1
                result = "act_hit" if hit else "act_miss"
            else:
                result = "pf_hit" if hit else "pf_load"
            c[result] += 1
            entry.update(n=n, result=result, slot=slot)
            if evicted is not None:
                entry["evicted"] = evicted
            if not hit:
                words = record_words(self.rec_bits[t][n])
                if evicted is not None:
                    c["evictions"] += 1
                self._sm_read(t, words)
                c["words_records"] += words
                entry.update(sm_addr=self.rec_offset[t][n], sm_words=words, bits=self.rec_bits[t][n])
            self.trace[t].append(entry)
            if m.kind == "ACT":
                self._reply(t, "RES")
        else:
            raise ValueError(f"message {m.kind} is not sent by the control die")
        return entry

    def run(self, messages):
        for m in messages:
            self.process(m)
        return self

    def totals(self):
        keys = ("act_hit", "act_miss", "pf_load", "pf_hit", "evictions", "acts", "sm_words", "words_read", "words_index",
                "words_records", "words_embed", "sm_cycles")
        tot = {k: sum(c[k] for c in self.counters) for k in keys}
        tot["act_hit_rate"] = tot["act_hit"] / tot["acts"] if tot["acts"] else None
        return tot

    def summary(self):
        """Counters per tile plus the derived columns: hit rate, load (ACT count), slow-memory bytes."""
        out = []
        for c in self.counters:
            d = {k: v for k, v in c.items()}
            d["act_hit_rate"] = round(c["act_hit"] / c["acts"], 4) if c["acts"] else None
            d["sm_bytes"] = c["sm_words"]               # one byte per word (note 7)
            out.append(d)
        return out


def simulate(messages, slots=S, tiles=T, layers=L, experts=N, policy="lru", alloc=8):
    return CacheSim(tiles, slots, layers, experts, policy, alloc).run(messages)


# ---- synthetic routing traces -------------------------------------------------------------------------------------
def parse_dist(dist):
    """'uniform', 'zipf:1.2' or ('zipf', 1.2) -> exponent s (0.0 for uniform)."""
    if isinstance(dist, (tuple, list)):
        name, s = dist
        return 0.0 if name == "uniform" else float(s)
    if dist == "uniform":
        return 0.0
    name, _, s = dist.partition(":")
    if name != "zipf" or not s:
        raise ValueError(f"distribution {dist!r}: expected 'uniform' or 'zipf:<s>'")
    return float(s)


def synthetic_routes(ntokens, dist="uniform", seed=1, layers=L, experts=N):
    """routes[token][layer] = (a, bb): two distinct experts per layer and token, `a` first.

    `uniform`: a uniform over the experts, bb uniform over the other ones (integers only). `zipf:s`: expert `i` has
    weight 1 / (i+1)^s (rank = expert number, so the hot experts of a layer sit on tiles 0, 1, 2, ... in turn); a is
    drawn from these weights and bb from the same weights without a (sampling without replacement). Floats are used
    here and nowhere else; the stream is the integer PRNG, so the trace is reproducible."""
    s = parse_dist(dist)
    rng = Rng(seed, "synthetic", layers, experts)
    weights = [1.0 / (i + 1) ** s for i in range(experts)]
    routes = []
    for _ in range(ntokens):
        row = []
        for _ in range(layers):
            if s == 0.0:
                a = rng.below(experts)
                bb = rng.below(experts - 1)
                bb += bb >= a
            else:
                a = _draw(rng, weights, None)
                bb = _draw(rng, weights, a)
            row.append((a, bb))
        routes.append(row)
    return routes


def _draw(rng, weights, skip):
    total = sum(w for i, w in enumerate(weights) if i != skip)
    x = rng.unit() * total
    acc = 0.0
    last = None
    for i, w in enumerate(weights):
        if i == skip:
            continue
        last = i
        acc += w
        if x < acc:
            return i
    return last


def protocol_messages(routes, bits=8, prefetch=True, tokens=None, layers=L, experts=N, tiles=T, skip_busy=False):
    """The control die's message sequence for a routing trace (CONFIG, then per token EMBED and per layer ACT, ACT and
    PREFETCH...). `tokens` gives the token ids of the EMBED messages (default: i mod 16)."""
    ctl = Control(layers, experts, tiles, prefetch, skip_busy)
    out = ctl.start(bits)
    for i, row in enumerate(routes):
        out += ctl.embed(i % 16 if tokens is None else tokens[i])
        for layer, (a, bb) in enumerate(row):
            out += ctl.route(layer, a, bb)
    return out


def simulate_routes(routes, bits=8, prefetch=True, slots=S, tokens=None, layers=L, experts=N, tiles=T, skip_busy=False,
                    policy="lru"):
    """`bits` is the allocation: an int (uniform precision) or a grid alloc[layer][expert]."""
    return simulate(protocol_messages(routes, bits, prefetch, tokens, layers, experts, tiles, skip_busy), slots, tiles,
                    layers, experts, policy, bits)


def hit_rate_table(skews=(0.0, 0.5, 1.0, 1.5, 2.0, 3.0), slots_list=(2, 3, 4), ntokens=2000, seed=1, bits=8):
    """Rows of the hit rate versus skew table: for each zipf exponent (0 = uniform) and slot count, the ACT hit rate
    without and with prefetch, and the slow-memory words read in both cases."""
    rows = []
    for s in skews:
        routes = synthetic_routes(ntokens, "uniform" if s == 0.0 else f"zipf:{s}", seed)
        for slots in slots_list:
            r0 = simulate_routes(routes, bits, False, slots).totals()
            r1 = simulate_routes(routes, bits, True, slots).totals()
            rows.append({"zipf_s": s, "slots": slots, "hit_no_prefetch": r0["act_hit_rate"],
                         "hit_prefetch": r1["act_hit_rate"], "sm_words_no_prefetch": r0["sm_words"],
                         "sm_words_prefetch": r1["sm_words"]})
    return rows
