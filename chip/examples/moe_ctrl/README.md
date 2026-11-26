# moe_ctrl

The control die of the moe-tile demonstrator (`docs/moe-tile.md`, section 4), hardened as a standalone block: a fixed
state machine and one `moe_unit` (NV = 8, shared by path from `../moe_unit/rtl/`, tables included) that routes every
token: RMS normalization, router, top-2 with the gate, dispatch of the activation to the tiles that own the two picked
experts, the prefetch prediction of 4.4, collection of the two results, gate weighting and the residual sum. It is the
second of the three blocks of the demonstrator (unit, **control die**, tile) and is verified here against **behavioral
tiles**; the system bench with four real tiles comes later as one more test with `extra_sources`.

```
uv run icflow build chip/examples/moe_ctrl --until sim     # 18 RTL tests, about a minute
uv run icflow build chip/examples/moe_ctrl                 # all stages, 20 more runs on the netlist
uv run python chip/examples/moe_tile/mutate.py chip/examples/moe_ctrl chip/examples/moe_ctrl/mutations.json --jobs 6
uv run python chip/examples/moe_ctrl/gen_ctrl_vectors.py check     # tapes up to date
```

The port list is in `docs/moe-tile.md` section 9 (the one place it is written down); this file says how the block is
built, what it costs and how it is verified.

## What it does

Per token, bit-exactly as the golden model (`chip/examples/moe_tile/model/`, note 4.2 steps 1 to 10 and 4.4):

| step | what the sequencer does | unit command |
|---|---|---|
| start | CONFIG(0) to tiles 0..3 (one reserved payload byte, 0), `last[]` cleared, wait for four ACK | |
| token | EMBED to tile 0, ROW (16 bytes) into register 0 (x) | |
| 1 | `ss` = ACC after DOT(x, x) (read before any SCALE or MATVEC overwrites it), `ms = max(ss >> 4, 1)` | DOT |
| 2 | `n`, `q`, `m6`: shift `ms` right by 2 while it is 64 or more (`q` shifts, one cycle each; the same as `n = bitlength`, `q = max(0, (n-5)>>1)`, `m6 = ms >> 2q`); `r` = RSQ[m6] through the unit's LUT | LUT sel 2 |
| 3 | `xn = SCALE(x, r, 3 + q)` into register 1 | SCALE |
| 4 | router logits, layer `l` from router word `128 l`, R = 8, G = 2, 8 bits, shift 9, into register 2 | MATVEC |
| 5 | top-2 in one scan of the 8 logits: first strictly greater wins, so the lowest index wins a tie, for `a` and for `bb` | |
| 6 | `dlt = logit[a] - logit[bb]`, `ga = SIG[min(dlt, 31)]` from `moe_rom_sig`, `gb = 256 - ga` | |
| 7, 8 | ACT(a), ACT(bb) (19 bytes each, register 1 as payload), then PREFETCH of `last[next layer]` (a first) when `pf_en`; `last[l]` is set when the router has decided | |
| 9 | RES of the two tiles into registers 3 (ya) and 4 (yb), matched by tag, layer and expert | |
| 10 | `ta = SCALE(ya, ga, 8)`, `tb = SCALE(yb, gb, 8)`, `o = VADD(ta, tb)`, `x = VADD(x, o)` | SCALE, SCALE, VADD, VADD |
| end | after layer 1: 16 bytes of x on `out_*`; the PREFETCH of layer 0 for the next token was sent in step 8 of layer 1 | |

Not built: any other model shape (the state machine is the tiny model: 2 layers, 8 experts, 4 tiles, K = 2), a
second token in flight, attention.

## Block diagram, in words

- **Sequencer** (`rtl/moe_ctrl.v`): one-hot-able state register of 31 states; the unit commands go out in one cycle each
  (issue, then wait for `busy` to fall; command to command is one idle cycle more than the unit's own minimum). Data of
  the sequencer: the mean square (15 bits), `q`, `r`, the running best and second best logit (9 bits each, so that the
  second place can start below any int8), `a`, `bb`, the four `last` entries, the tags of the two ACTs and of the EMBED.
- **Router memory**: 256 x 8-bit words of enable flip-flops, no reset, read combinationally with `wm_addr[7:0]` (the unit's
  weight port is 10 bits wide, the top two are not used); written by the host through `cfg_we/cfg_addr/cfg_data`.
- **Link engines** (`rtl/moe_ctrl_tx.v`, `rtl/moe_ctrl_rx.v`), one pair per tile. A transmit engine takes a descriptor
  (type, tag, 4 bits of argument), builds the packet byte by byte into a registered output (byte-wise valid/ready, one
  byte per cycle when the tile is ready, the next byte is loaded in the cycle the previous one moves) and has one working
  and one waiting descriptor, so the sequencer does not stop at a message to a busy tile except for a third message. The ACT
  payload is read from register 1 through the unit's read port, granted to one engine at a time with a byte register in
  each engine. A receive engine parses ACK, ROW and RES: header, layer and expert bytes are always taken, the 16 payload
  bytes of a packet that matches an outstanding request are written into the unit's register file through the shared write
  port (a byte is taken only in a cycle in which the port is granted: two RES can arrive together and the unit has one
  write port, so `rx_r` is low for at most a cycle per byte, instead of 16 bytes of buffer per tile); a packet that matches
  nothing is thrown away and raises `err`. Receiving is independent of transmitting: a tile that is not ready to take an
  ACT cannot block the RES of another, and a tile that is sending its RES while its own `rx` is blocked does not deadlock.
- **Not in the die**: the embedding table (in tile 0's slow memory, it arrives as ROW), the experts, the cache.

## Cycles

Measured with tiles that answer without delay (`cycles_b8_uniform`, 16 layers; the die knows no precision: the numbers are the same for every allocation, the tile time is what changes):

| phase | cycles per layer | what |
|---|---|---|
| norm | 44.3 | DOT 18 (issue, 16 busy, exit), normalization `q + 1` (4.3 on average: q is 3 or 4 for the tiny model), LUT 3, SCALE 19 |
| router | 131 | MATVEC R = 8, G = 2, 8 bits: 129 busy + 2 |
| top-2 | 9 | 8 elements and the gate cycle |
| dispatch | 12.5 | issue of the two ACTs and the PREFETCH descriptors, waiting while a link engine sends the previous packet |
| collect | 45.8 | from the last descriptor to the second RES: the ACT payload reads (shared read port), 19 bytes in each direction, the behavioral tile |
| sum | 74 | SCALE 19, SCALE 19, VADD 18, VADD 18 |
| **layer** | **316.6** | the die's own work is 258 cycles; with real tiles `collect` is the tile's miss, load and expert time |

Per token on top of two layers: EMBED and ROW (about 40 with a tile that answers at once) and the 16 output cycles.

## Verification

The tiles are behavioral models in the bench (`tb/moe_ctrl_bench.vh`, included by `tb/tb_moe_ctrl.v`). A tape per
allocation and router pattern (`data/tape_<alloc>_<pattern>.hex`, `alloc` = `b2`, `b4`, `b8` or `mixed`, the precision of the expert records of decision A in 4.3: the die does not know it, only the values of the RES payloads differ; written by `gen_ctrl_vectors.py` from the golden model,
format in its docstring) holds the token ids, the expected output bytes, and per tile the bytes the die must send (type,
payload, with PREFETCH bytes marked so that `pf_en = 0` simply skips them) and the bytes the tile answers (ACK, ROW from
the embedding table, RES with the golden `ya` and `yb` in the order the tile gets the ACTs). The router image is
`data/router_<pattern>.hex`. 86 KB in all.

Every tile model checks, on every byte the die sends: packet type, length, `l` on exactly the last byte, every payload
byte against the tape (the tag nibble is the die's choice), and that a byte that was offered but not taken is held
unchanged. It answers from the tape after `dly + t*dlyt + random(0..dlyr)` cycles with the tag of the message in the
header, with random gaps on its valid (`gap`) and random backpressure on its ready (`bp`); `serial=1` makes it take no
new message while an answer is due or being sent, like the real tile. The host side loads the router memory, pulses
`start`, presents the tokens (random pauses with `tokgap`), and compares every output byte and `out_last`; at the end every
expected byte must have been received and every answer sent, `err` must be low and `idle` high. The bench also checks that
no message other than CONFIG reaches a tile before the four ACK have been sent. `runs=2` runs the whole list twice
(`start` must forget the predictions), `badtag=k` corrupts the tag of the k-th RES (the die must raise `err`), `tokens=k`
cuts a run to the first k tokens. Options are listed in the header of the bench.

| patterns | what | tokens |
|---|---|---|
| `uniform`, `skewed` | the golden routers, seed 1, for the allocations `b2`, `b4`, `b8` and `mixed` | 8 |
| `edge` (`mixed`) | a router and an embedding table made for the die: logits that tie (a and bb, second place and a third), dlt = 0 and dlt >= 31, saturated logits, every bit length of the mean square and q from 0 to 5, a zero vector | 16 |

Coverage facts the fast test checks (`chip/tests/test_moe_ctrl_example.py`): `uniform` has ties, a > bb and a and bb on
one tile at every allocation; `edge` has ties, dlt = 0, dlt >= 31, q = 0..5 and bit lengths 1 and 15.

The tests of `chip.yaml`: all 16 combinations of the allocations b2, b4, b8, mixed x uniform, skewed x pf 0, 1, each with a different mix of
delays, gaps, backpressure, serial tiles and pauses; two edge runs (one of them with a restart); one restart run on
b4_uniform (`runs=2`); the wrong-tag run; the
cycle measurement; and the same 20 runs (not the cycle measurement, it reads the hierarchy) at **gate level**.

Time (sky130A): the 21 RTL tests take about 2 minutes together (one run: 2 to 4 s). A gate-level run on the synthesized netlist takes
about 20 s for 8 tokens and 37 s for 16, so there is no subset and every entry runs the whole tape; the routed netlist has
buffers and takes longer. (A first gate-level run hung in 13 minutes: registers that start as X in the netlist made the
state machine X in places where the RTL is not; every register of the sequencer and of the engines now has a reset, which
costs about 450 flip-flop enables, 1 % of the area of the netlist.)

### Mutation testing

`chip/examples/moe_tile/mutate.py` applies one mutation at a time of `mutations.json` to a copy and reports whether a test
printed `FAIL`:

```
uv run python chip/examples/moe_tile/mutate.py chip/examples/moe_ctrl chip/examples/moe_ctrl/mutations.json --jobs 6
```

| mutation | the bug | first check that fails |
|---|---|---|
| `tie_rule_a` | top-2: a tie for the largest logit goes to the higher index (>= instead of >) | b2_uniform_pf0: more bytes than expected |
| `tie_rule_bb` | top-2: a tie for the second largest logit goes to the higher index | b2_uniform_pf0: byte to tile |
| `top2_same_expert_twice` | top-2: a new maximum does not move the old one to second place (bb keeps a stale index, often a itself) | b2_uniform_pf0: byte to tile |
| `scan_misses_expert_7` | top-2 scan stops after 7 logits | b2_uniform_pf0: more bytes than expected |
| `q_off_by_one` | normalization: shifts the mean square down while it is 128 or more instead of 64 (q and m6 off by one at n = 7, 9, ...) | b2_uniform_pf0: byte to tile |
| `norm_step_shift_1` | normalization: the mean square is shifted down by 1 per step instead of 2 | b2_uniform_pf0: byte to tile |
| `dot_keeps_old_acc` | DOT(x, x) adds to the ACC left by the earlier MATVEC and SCALE (keep = 1) | b2_uniform_pf0: byte to tile |
| `ss_shift_5` | normalization: ms = ss >> 5 instead of ss >> 4 | b2_uniform_pf0: byte to tile |
| `scale_shift_ignores_q` | xn = SCALE(x, r, 3) without the + q | b2_uniform_pf0: byte to tile |
| `rsq_table_not_selected` | r is looked up in the SILU table instead of RSQ | b2_uniform_pf0: byte to tile |
| `router_base_ignores_layer` | layer 1 routes with the router words of layer 0 | b2_uniform_pf0: byte to tile |
| `dlt_not_clamped` | gate: SIG index is dlt mod 32 instead of min(dlt, 31) | mixed_skewed_pf0: output byte |
| `gate_gb_wrong` | gate: gb = 255 - ga instead of 256 - ga | b2_uniform_pf0: byte to tile |
| `gate_ga_gb_swapped` | ya is weighted with gb instead of ga | b2_uniform_pf0: byte to tile |
| `residual_adds_tb` | x = VADD(x, tb) instead of x = VADD(x, o) | b2_uniform_pf0: byte to tile |
| `act_to_wrong_tile` | ACT(a) goes to tile a >> 1 instead of a mod 4 | b2_uniform_pf0: byte to tile |
| `embed_to_tile_1` | EMBED goes to tile 1 instead of tile 0 | b2_uniform_pf0: byte to tile |
| `prefetch_wrong_layer` | PREFETCH names the layer just dispatched instead of the next one | b2_uniform_pf1: byte to tile |
| `prefetch_order_swapped` | PREFETCH of the second remembered expert is sent before the first | b2_uniform_pf1: byte to tile |
| `prefetch_ignores_pf_en` | PREFETCH is sent although pf_en = 0 | b2_uniform_pf0: byte to tile |
| `last_of_layer_1_not_updated` | last[1] is never marked valid: no PREFETCH of layer 1 (nothing is remembered for layer 1) | b2_uniform_pf1: byte to tile |
| `last_a_not_updated` | last[0].a is not updated: PREFETCH(0) names an old expert | b2_uniform_pf1: byte to tile |
| `start_keeps_predictions` | start does not clear last[] (a restart sends PREFETCH for layer 1 of the first token) | mixed_edge_pf1_restart: byte to tile |
| `config_payload_not_zero` | CONFIG payload byte is 8 instead of the reserved 0 (the die sends a precision) | b2_uniform_pf0: byte to tile |
| `tokens_before_all_ack` | the die takes a token after the first ACK instead of the fourth | b2_skewed_pf0: message before all ACK of the CONFIG |
| `out_last_early` | out_last on the 15th byte | b2_uniform_pf0: out_last |
| `res_matched_by_arrival` | RES is stored by arrival order (first to ya, second to yb) instead of by tag, layer and expert (wrong when bb's tile answers first) | b2_uniform_pf0: no output for token 0 (run 0) |
| `res_destinations_swapped` | the RES of a is stored in yb and the other in ya | b2_uniform_pf0: byte to tile |
| `tag_not_matched` | RES is matched on layer and expert only, the tag is ignored (a RES with a wrong tag is used) | b8_uniform_badtag: err stays low |
| `rx_ready_ignores_write_port` | a receive engine takes payload bytes without waiting for the write port (bytes lost when two RES overlap) | b2_uniform_pf0: output byte |
| `tx_byte_not_held` | transmit: valid drops after one cycle although the tile was not ready (byte lost) | b2_uniform_pf1: link byte changed before it moved |
| `tx_l_one_early` | transmit: l on the second to last byte | b2_uniform_pf0: l on the wrong byte |

32 mutations, 32 caught, 0 missed (`--jobs 6`, 4 minutes). The mutations are in the RTL of the die; the
unit is shared from a sibling folder (the tool reads it from there, so it cannot be mutated here: the unit has its own
mutation list). One mutation of the first list was **equivalent**, not missed: dropping `ms = max(ms, 1)` changes nothing,
because `RSQ[0] = RSQ[1]` (the table is `256 / sqrt(max(i, 1))`) and `q = 0` for both; the clamp is kept because the note
states it, and the mutation was replaced by `norm_step_shift_1`. The mutation `res_matched_by_arrival` and the
mutation `tag_not_matched` need tiles with different delays and the wrong-tag run; the first is caught only because tile
delays make the answer of `bb` arrive before that of `a`.

## Clock

`period_ns: 60` is a placeholder (the unit closes well below it on sky130A), not a measured closing point and not a product
target. The orchestrator measures it.

## Results

Synthesis numbers are from `icflow build ... --until synth` (Yosys through LibreLane, Verilator lint clean, no latch, no
`signed` in the netlist); the rest is filled from the full builds.

| | sky130A | gf180mcuD |
|---|---|---|
| shortest passing period / fmax from it | TBD | TBD |
| cells after synthesis | 11604 | 18885 |
| flip-flops | 3545 (3101 with enable, 444 without) | 3545 (dffq, the enable is a mux in front) |
| of which the router memory | 2048 (57.8 % of the flip-flops; sky130A 61.5k um2 = 37.6 % of the cell area, without its 256-to-1 read mux) | 2048 |
| of which the unit's vector registers (8 x 16 x 8) | 1024 (30.7k um2, 18.8 %) | 1024 |
| cell area after synthesis | 163382 um2 | 570666 um2 |
| die area / final utilization | TBD | TBD |
| total power as reported | TBD | TBD |
| DRC / LVS / antenna / XOR | TBD | TBD |
| wall time (s): sim, synth, pnr, sta, signoff incl. gate sim | about 115 (21 tests), about 45, TBD | about 115, about 100 (loaded machine), TBD |
