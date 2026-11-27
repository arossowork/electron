# moe_ctrl

The control die of the moe-tile demonstrator (`docs/moe-tile.md`, section 4), hardened as a standalone block: a fixed
state machine and one `moe_unit` (NV = 8, shared by path from `../moe_unit/rtl/`, tables included) that routes every
token: RMS normalization, router, top-2 with the gate, dispatch of the activation to the tiles that own the two picked
experts, the prefetch prediction of 4.4, collection of the two results, gate weighting and the residual sum. It is the
second of the three blocks of the demonstrator (unit, **control die**, tile) and is verified here against **behavioral
tiles**; the system bench with four real tiles is the section "System" below.

```
uv run icflow build chip/examples/moe_ctrl --until sim     # 21 RTL tests of the die (about two minutes) and the 19 system runs (6.5 minutes in all)
uv run icflow build chip/examples/moe_ctrl                 # all stages, 20 more runs on the netlist
uv run python chip/examples/moe_tile/mutate.py chip/examples/moe_ctrl chip/examples/moe_ctrl/mutations.json --jobs 6 \
    --tests <the 21 RTL tests that are not sys_*>      # the die's own bench; the system mutations are below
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

## Reset and unknowns

Zero-delay gate-level simulation starts every flip-flop at X, and what an X can reach in a mapped netlist depends on how the mapper
factored the logic, not on the RTL: the unit had a start-up X that showed only on the gf180mcuD netlist of the tile (fixed in `moe_unit`,
commit 9f260bb). The die was audited the same way. Rule: control, address and counter state is reset; a pure data register may stay
unreset only if an X in it cannot reach an output or a state register.

| register | where an X in it can go | decision |
|---|---|---|
| `st_q`, `ack_q`, `row_q`, `gota_q`, `gotb_q`, `pa_q`, `pb_q`, `err_q`, `ov_q`, `ol_q`, `lv_q`, `seq_q`, `cfg_i_q` | everything (sequencer state, match enables, tags, the ports `idle`, `err`, `out_valid`) | reset |
| `layer_q`, `tok_q`, `pf_q`, `la0..lb1_q`, `tag_*_q`, `ea_q`, `eb_q`, `ti_q`, `a_q`, `bb_q`, `oi_q` | counters and addresses of the sequencer, the unit commands, the message arguments | reset |
| `m_q`, `q_q`, `r_q`, `best1_q`, `best2_q` | compares and the shift amount of the unit commands, the gate index, so the state through `S_NORM` and `S_TOP` | reset (they were found on sky130A, the first gate-level run hung: an X made the sequencer X) |
| `od_q` | the port `out_data` (its X lasts until the second reset edge in RTL, but nothing guarantees it in a mapped netlist) | reset (new in this audit, 8 gates) |
| tx engine: `wb_q`, `pv_q`, `v_q`, `l_q`, `d_q`, `wt_q`, `wtag_q`, `warg_q`, `cnt_q`, `pt_q`, `ptag_q`, `parg_q` | the link outputs `d`, `v`, `l` and the packet counter | reset |
| rx engine: `cnt_q`, `pay_q`, `disc_q`, `typ_q`, `tag_q`, `b1_q`, `pidx_q`, `dstb_q` | the parser state, the write port, the events | reset |
| router memory (256 x 8, enable flip-flops) | the activations of the router MATVEC, so the logits, the top-2 and everything after | **not reset, on purpose** (2048 flip-flops; a reset would cost a gate each): the host writes all 256 words through `cfg_*` before `start`, as every bench does; `start` before the write gives X |
| `moe_unit` registers | see the unit's README: its control state is reset, its vector bytes are written before they are read | fixed in the unit |

Result: gate-level runs of all 20 `level: gate` entries on the synthesized netlists of **both** PDKs (each with its own cell models:
sky130A `-DFUNCTIONAL -DUNIT_DELAY=`, gf180mcuD `-DFUNCTIONAL`), compiled and run by hand as the flow does after signoff
(`iverilog -g2012`, the netlist `runs/icflow/06-yosys-synthesis/moe_ctrl.nl.v`, the PDK's `<lib>.v` and `primitives.v`): 40 of 40 PASS, no X.
The cost of the audit against the first version of the die: the data-register resets (about 450 flip-flop enables, 1 % of the area) and `od_q`;
with the fixed unit the die has 11808 cells / 164062 um2 on sky130A (11604 / 163382 before the unit fix and `od_q`) and 18885 cells / 571242 um2 on
gf180mcuD (18885 / 570666).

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

## System: the die and four real tiles

`tb/tb_moe_system.v` instantiates `moe_ctrl` and four `moe_tile` (RTL only; `chip.yaml` takes the tile and the core with
`extra_sources`, the unit is already a source of the die). Link t joins tx/rx lane t of the die to tile t through
`moe_sys_link`, which monitors the framing and can offer bytes late (`+gap`). Each tile has a slow-memory model
(`moe_sys_sm`, the serial model of `tb_moe_tile.v` copied, about 40 lines: that file is one bench, not a separate model) that serves the
golden image `moe_tile/data/slow_<alloc>_t<t>.hex`. The router memory is written through `cfg_*` from `router_<pattern>.hex`, the
tokens are the golden `tokens.hex`.

What a run compares (all with the golden model, nothing is derived from the RTL):

- every output byte and `out_last` with `expect_<alloc>_<pattern>.hex` (bit-exact final x of every token);
- per tile the three event pulses (`act_hit`, `act_miss`, `pf_load`), the slow-memory words read and the number of
  transactions counted on the wires, the packets by type and the bytes in both directions, with the golden `cache_<alloc>_<pattern>_pf<pf>.json`
  (copied by `gen_ctrl_vectors.py` into `data/sys_*.hex`, 64 words per run);
- on every link, both directions: header `{0, type, tag}` with a type that may travel that way, length from the type, `l` on the
  last byte only, a byte that was offered is held unchanged until it moved, no X; on the slow memory: every transaction is 24 + 8 n cycles;
- the die ends idle with `err` low and the whole system stays quiet for 600 cycles after the last token (the PREFETCH of the next
  token's layer 0 is part of the golden counters).

Tests (`chip.yaml`, all `level: rtl`, `verifies: [R11]`, `timeout_s` 3000, 6000 for the long run): `sys_<alloc>_<pattern>_pf<pf>` for b2, b4, b8,
mixed x uniform, skewed x pf_en 0, 1 (16 runs, the 8 golden tokens); `sys_b4_skewed_pf1_gaps` and `sys_mixed_uniform_pf0_gaps12` (bytes
offered late in 7 and in 12 of 16 cycles on all 8 links, fixed seeds); `sys_long_mixed_uniform_pf1` (32 tokens: the first 32 of the golden
token stream, whose first 8 are the golden tokens; `data/sys_long_*.hex` hold the tokens, the expected output and the counters from the golden cache
simulator, 2 KB). All 19 pass and agree with the golden model in every counter: there is **no difference** between the RTL system and the golden model.
The 19 runs take 6.5 minutes in `icflow build --until sim` (about 2700 simulated cycles per second for the five blocks;
a run of 8 tokens is 14000 to 66000 cycles, 5 to 25 s; the long run 97000 cycles, 36 s).
There is no backpressure knob: a sink such as the tile takes a byte whenever `v` is 1 and its own `r` is 1, so an outside mask of `r` makes producer
and sink disagree about a move (a first version of the bench did that and the die raised `err`); the backpressure of the real system is the tile
that does not take a byte while it loads a record (thousands of cycles), and it is exercised in every run.

### Measurements

```
uv run python chip/examples/moe_ctrl/measure_system.py --tokens 32 --warm 4 --jobs 6 --out table.md
```

For every allocation, router pattern and pf_en the script runs the bench on 32 tokens (the golden token stream; it generates the golden
output and counters for that count into `build/dev/sys_measure/`, so each run is also compared with the golden model), and reads the `+stats=1` lines
of the bench. The window starts when the die takes token 4 (the caches are warm) and ends with the last output byte: the CONFIG phase (157 cycles) and
the cold start (token 0 takes 2400 to 5800 cycles) are not in the per-token numbers. Cycles are testbench cycles (the clock of the design is a placeholder).
`die` is the die's own work (its state machine and unit commands, about 258 per layer) plus the hand-over of the messages; `collect` is the time from
the second ACT sent to the second RES received, split by what the tile that answers last does in every cycle (its slow-memory loader has `cs_n` low,
its unit is busy, or neither: firmware, link and waiting for a message). Link bytes are summed over the 8 links.

| router | pf | alloc | cycles/token | embed | die | collect | of which sm load | tile compute | tile other | hit rate | words/token | link bytes/token to tiles | from tiles |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| skewed | 0 | b2 | 1443 | 226 | 537 | 680 | 177 | 166 | 336 | 0.920 | 37 | 78 | 94 |
| skewed | 0 | b4 | 1629 | 226 | 537 | 866 | 266 | 286 | 314 | 0.929 | 53 | 78 | 94 |
| skewed | 0 | b8 | 2507 | 226 | 537 | 1744 | 820 | 589 | 335 | 0.893 | 127 | 78 | 94 |
| skewed | 0 | mixed | 1745 | 226 | 537 | 982 | 341 | 319 | 322 | 0.911 | 65 | 78 | 94 |
| skewed | 1 | b2 | 1482 | 226 | 537 | 719 | 214 | 166 | 338 | 0.929 | 51 | 90 | 94 |
| skewed | 1 | b4 | 1651 | 226 | 537 | 888 | 286 | 286 | 316 | 0.946 | 76 | 90 | 94 |
| skewed | 1 | b8 | 2752 | 226 | 573 | 1953 | 1023 | 589 | 342 | 0.911 | 191 | 90 | 94 |
| skewed | 1 | mixed | 1751 | 226 | 537 | 988 | 348 | 315 | 325 | 0.920 | 86 | 90 | 94 |
| uniform | 0 | b2 | 1889 | 226 | 537 | 1126 | 631 | 153 | 341 | 0.634 | 113 | 78 | 94 |
| uniform | 0 | b4 | 2886 | 226 | 537 | 2123 | 1444 | 310 | 369 | 0.518 | 267 | 78 | 94 |
| uniform | 0 | b8 | 5085 | 226 | 537 | 4322 | 3281 | 646 | 395 | 0.527 | 504 | 78 | 94 |
| uniform | 0 | mixed | 2664 | 226 | 537 | 1901 | 1251 | 309 | 341 | 0.625 | 204 | 78 | 94 |
| uniform | 1 | b2 | 1953 | 226 | 542 | 1185 | 696 | 153 | 336 | 0.661 | 153 | 90 | 94 |
| uniform | 1 | b4 | 3152 | 339 | 560 | 2253 | 1570 | 310 | 372 | 0.554 | 378 | 90 | 94 |
| uniform | 1 | b8 | 6092 | 486 | 635 | 4971 | 3915 | 646 | 410 | 0.562 | 827 | 90 | 94 |
| uniform | 1 | mixed | 2879 | 226 | 560 | 2092 | 1450 | 307 | 336 | 0.652 | 322 | 90 | 94 |

| router | pf | alloc | ACT/token | PREFETCH/token | pf loads/token | busiest tile: sm cycles/token | busiest tile: unit cycles/token | cold token 0 (cycles) |
|---|---|---|---|---|---|---|---|---|
| skewed | 0 | b2 | 4.0 | 0.0 | 0.00 | 191 | 111 | 2378 |
| skewed | 0 | b4 | 4.0 | 0.0 | 0.00 | 228 | 232 | 3530 |
| skewed | 0 | b8 | 4.0 | 0.0 | 0.00 | 447 | 466 | 5833 |
| skewed | 0 | mixed | 4.0 | 0.0 | 0.00 | 210 | 190 | 4665 |
| skewed | 1 | b2 | 4.0 | 4.0 | 0.25 | 197 | 111 | 2378 |
| skewed | 1 | b4 | 4.0 | 4.0 | 0.25 | 228 | 232 | 3530 |
| skewed | 1 | b8 | 4.0 | 4.0 | 0.32 | 746 | 466 | 5833 |
| skewed | 1 | mixed | 4.0 | 4.0 | 0.21 | 246 | 190 | 4665 |
| uniform | 0 | b2 | 4.0 | 0.0 | 0.00 | 310 | 108 | 2378 |
| uniform | 0 | b4 | 4.0 | 0.0 | 0.00 | 836 | 172 | 3531 |
| uniform | 0 | b8 | 4.0 | 0.0 | 0.00 | 1491 | 332 | 5834 |
| uniform | 0 | mixed | 4.0 | 0.0 | 0.00 | 532 | 200 | 4667 |
| uniform | 1 | b2 | 4.0 | 4.0 | 0.71 | 394 | 108 | 2378 |
| uniform | 1 | b4 | 4.0 | 4.0 | 1.00 | 1140 | 172 | 3531 |
| uniform | 1 | b8 | 4.0 | 4.0 | 1.43 | 2684 | 332 | 5834 |
| uniform | 1 | mixed | 4.0 | 4.0 | 0.86 | 796 | 200 | 4667 |

What the numbers say about where the time goes:

- **The slow memory, not the compute and not the links.** With uniform routing the critical tile spends 3300 of 5100 cycles per token (65 %) at 8 bits,
  1400 of 2900 (50 %) at 4 bits and 630 of 1900 (33 %) at 2 bits waiting for its slow-memory loader (one bit per cycle: a record costs 25 + 8 n cycles,
  2089 for an 8-bit record, 553 for 2 bits). The unit is busy only 150 (2 bits), 300 (4) and 650 (8) cycles per token on the critical tile, linear in the precision (bit-serial),
  and the links carry 172 bytes per token (4 ACT and 4 RES of 19 bytes, one EMBED and one ROW; PREFETCH adds 12): the sum over all 8 links is 3 to 12 % of the cycles per token, so each link is idle most of the time.
- **A token has a floor of about 1100 cycles** that does not depend on precision or cache: the embedding row (226: 153 cycles of slow memory for the 16 words and the
  tile's firmware), the die's own work (537) and the firmware and link handling in the tile (about 170 per layer, 320 to 410 per token). With skewed routing at 2 bits
  (hit rate 0.92) it is 76 % of the 1443 cycles per token, and the unit's compute (166) and the loads (177) are the rest.
- **The cache decides the rest.** Skewed routing gives hit rates 0.89 to 0.95 and costs 1450 (b2) to 2750 (b8) cycles per token; uniform gives 0.52 to 0.66 and costs 1900 to 6100. The mixed allocation
  (4.5 bits on average) costs about what 4 bits costs and half of what 8 bits costs: 1745 skewed and 2664 uniform (pf off) against 1629 and 2886 at b4 and 2507 and 5085 at b8;
  it reads 204 words per token (uniform, pf off) against 267 at b4 and 504 at b8.
- **Prefetch makes every case slower in cycles.** For the eight pairs pf_en 1 costs 0.3 % to 20 % more cycles per token (largest at uniform b8: 5085 to 6092) and 32 to 64 % more
  slow-memory words, for a gain of 0.9 to 3.6 points of hit rate. The tile handles one message at a time and a PREFETCH that loads blocks its loader for the whole record, so
  the next ACT, or the next token's EMBED to tile 0 (226 cycles become 339 to 486 at uniform b4 and b8 with prefetch), waits behind it. A prefetch that does not hide behind the
  die's own work (537 cycles per token) only moves the load into the critical path.

### System mutations

`system_mutations.json` holds 10 bugs of the die that the system bench must see; `chip/examples/moe_tile/mutate.py` runs the four system tests
`sys_b8_uniform_pf1`, `sys_b2_skewed_pf0`, `sys_mixed_uniform_pf1` and `sys_b4_skewed_pf1_gaps` against each:

```
uv run python chip/examples/moe_tile/mutate.py chip/examples/moe_ctrl chip/examples/moe_ctrl/system_mutations.json --jobs 4 \
    --tests sys_b8_uniform_pf1,sys_b2_skewed_pf0,sys_mixed_uniform_pf1,sys_b4_skewed_pf1_gaps
```

| mutation | the bug | first system run that fails | the die's own bench (21 tests) |
|---|---|---|---|
| `sys_act_to_partner_tile` | tile id wiring: the ACT of the first expert goes to the neighbour tile (tile e xor 1 instead of e mod 4) | sys_b2_skewed_pf0: output byte: 56, expected 53 | caught |
| `sys_prefetch_to_partner_tile` | the PREFETCH of the second remembered expert goes to the neighbour tile (it loads a record that is not its own, the right tile never gets it) | sys_b8_uniform_pf1: tile 0, act_hit events: 3, expected 2 | caught |
| `sys_prefetch_layer_not_next` | the first PREFETCH of a layer names the layer just dispatched instead of the next one (the tile loads the wrong record) | sys_b8_uniform_pf1: tile 0, act_hit events: 1, expected 2 | caught |
| `sys_prefetch_before_acts` | the PREFETCH messages are sent before the two ACT messages of the layer (the tile loads the next layer's records before it serves the ACT) | sys_b8_uniform_pf1: tile 0, pf_load events: 0, expected 4 | caught |
| `sys_tag_swapped_on_tile_2` | tag wiring: the transmit engine of tile 2 puts a different tag in the header than the one the die remembers (the tile echoes it, the answer matches nothing) | sys_b2_skewed_pf0: err raised by the die: 1, expected 0 | caught |
| `sys_row_expected_from_tile_1` | tile id wiring: the die waits for the ROW on link 1 although the embedding table is in tile 0 | sys_b2_skewed_pf0: err raised by the die: 1, expected 0 | caught |
| `sys_res_wait_gives_up_after_1024` | timing assumption: the die stops waiting for the two RES after 1024 cycles and goes on with what is in its registers (a record load from the slow memory takes more) | sys_b8_uniform_pf1: link die to tile, tile 0: data is X | **missed** |
| `sys_row_wait_gives_up_after_128` | timing assumption: the die stops waiting for the ROW of the embedding table after 128 cycles (the tile needs 153 cycles for the slow-memory read alone) | sys_b2_skewed_pf0: err raised by the die: 1, expected 0 | caught |
| `sys_row_wait_gives_up_after_512` | timing assumption: the die stops waiting for the ROW after 512 cycles (the normal answer takes about 226, but a tile 0 that is still loading a prefetched record answers after up to 2100 more) | sys_b8_uniform_pf1: err raised by the die: 1, expected 0 | **missed** |
| `sys_second_res_wait_gives_up_after_512` | timing assumption: the die waits at most 512 cycles for the second RES after the first one arrived (two experts on one tile are served one after the other, a record load takes up to 2100 cycles) | sys_b2_skewed_pf0: output byte: 22, expected 23 | **missed** |

10 mutations, 10 caught (3 of them are **not** caught by the die's own 21 benches with
behavioral tiles, whose answers come after at most about 300 cycles; a real tile answers after up to 2100 cycles plus the loads queued in front of it: these are the bugs only the system run sees,
all of the "gives up after" kind). The others are tile-id, tag and PREFETCH bugs that the die bench sees as well (the tape fixes the bytes per tile); the system run sees them through the counters and the output.

## Clock

`period_ns: 68` passes on both PDKs. On gf180mcuD 60 ns failed with the RTL before 6e6e853 (-5.0 ns), 64 ns failed with the
final RTL (-0.83 ns) and 68 ns passes (+3.17 ns). On sky130A the final RTL was built once, at 68 (+13.26 ns), so 68 ns is not
the shortest passing period there. Not a product target.

## Results

Synthesis numbers are from `icflow build ... --until synth` (Yosys through LibreLane, Verilator lint clean, no latch, no
`signed` in the netlist); the rest is filled from the full builds.

| | sky130A | gf180mcuD |
|---|---|---|
| period of the passing build | 68 ns (PASS, 11/11 requirements verified; setup slack +13.26 ns, hold +0.117 ns) | 68 ns (PASS; setup slack +3.17 ns, hold +0.238 ns; 64 ns fails at -0.83) |
| cells after synthesis (unit with its reset fix 9f260bb, `od_q` reset) | 11808 | 18885 |
| flip-flops | 3545 (3087 with enable, 458 without) | 3545 (dffq, the enable is a mux in front) |
| of which the router memory | 2048 (57.8 % of the flip-flops; sky130A 61.5k um2 = 37.6 % of the cell area, without its 256-to-1 read mux) | 2048 |
| of which the unit's vector registers (8 x 16 x 8) | 1024 (30.7k um2, 18.8 %) | 1024 |
| cell area after synthesis | 164062 um2 (before: 163382) | 571242 um2 (before: 570666) |
| die area / final utilization | 347151 um2 / 0.622 | 1190790 um2 / 0.608 |
| total power as reported | 5.36 mW | 81.2 mW |
| DRC / LVS / antenna / XOR | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| wall time (s): sim, synth, pnr, sta, signoff incl. gate sim | 191 (all 40 RTL tests), 30, 1318, 34, 1193 | 267, 80, 416, 81, 1746 |
