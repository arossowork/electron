# moe_tile

One tile of the moe-tile demonstrator (`docs/moe-tile.md`, sections 5 to 8): the `rv32i_core` as controller (shared by
path from `../rv32i_core`, not copied) with a firmware ROM, the compute unit `moe_unit` (NV = 4, shared by path from
`../moe_unit`), a fast memory of 2 slots x 258 words x 8 bits in flip-flops that the firmware manages as a cache, a
slow-memory loader and the link engines of the inter-tile link. Hardened as a standalone block: no pad ring, no wrapper,
die sized by `die.utilization`. It is the second of the three blocks of the demonstrator (unit, tile, system); the
control die is `../moe_ctrl`.

```
uv run icflow build chip/examples/moe_tile                    # sky130A
uv run icflow build chip/examples/moe_tile --pdk gf180mcuD
uv run icflow trace chip/examples/moe_tile --pdk <pdk>
```

The block diagram in words, the ports, the memory map, every MMIO register, the firmware flow and the cycles per message
type (measured) are in `docs/moe-tile.md` section 6 (the contract); this file says what is in the folder, how the tile is
verified and what it costs.

## Folder

| path | what |
|---|---|
| `rtl/moe_tile.v` | top: core and unit instances, MMIO decode and waits, event registers, bus |
| `rtl/moe_tile_rx.v`, `moe_tile_tx.v` | link receive and transmit engines (note 8) |
| `rtl/moe_tile_sm.v` | slow-memory loader (note 7), writes the fast memory or a vector register of the unit |
| `rtl/moe_tile_fmem.v` | fast memory: 516 words of 8 bits, flip-flops, read port of the unit, peek of the header words |
| `rtl/moe_tile_rom.v` | program ROM, **generated** from `fw/hex/moe_tile_fw.hex` by `fw/mkrom.py` |
| `fw/moe_tile_fw.S`, `fw/build.sh` | firmware (RV32I assembly, no stack, no data memory) and the script that builds hex, listing and ROM |
| `fw/hex/moe_tile_fw.hex`, `moe_tile_fw.lst` | the firmware as the ROM holds it, and its disassembly (both committed: the flow needs no compiler) |
| `tb/tb_moe_tile.v` | the one self-checking bench |
| `gen_tile_vectors.py`, `tiledata/` | the generator of the tapes and the images of the directed tapes, and its output (committed) |
| `model/`, `data/` | the golden model and its files (milestone 3a; the slow-memory images `data/slow_b<b>_t<t>.hex` are used here) |
| `mutate.py`, `dc.sh`, `mutations.json` | mutation testing (generic script, container wrapper, the list of this tile) |
| `measure.py` | the cycle counts of the table of note 6.5 |

`rv32i_core` and `moe_unit` are verified in their own folders (40 ISA tests, 610 MATVEC cases, ...); the tile bench tests
what is new: the MMIO block, the engines, the loader, the fast memory, and the firmware as a whole.

## Verification

`tb/tb_moe_tile.v` instantiates ONE tile through its ports (it uses no RTL parameter, so the same file runs on the
routed gate-level netlist) and plays the control die, the slow memory and the observer. It prints exactly one `PASS` line,
or a line that starts with `FAIL` and stops. What it does:

- **Link driver.** Sends the messages of a tape in order, byte by byte, `l` on the last byte, holding `d`, `v` and `l`
  until the byte moved; with `+gaps=1` random idle cycles in `v` (between bytes and between messages, fixed seed).
  Messages follow each other as fast as `rx_r` allows (back to back), so a tile that does not deassert `rx_r` while a
  message is pending loses or garbles the next one.
- **Slow-memory model** (note 7, bit for bit, no invented latency): it sees `sm_cs_n` fall, collects 24 address bits from
  `sm_mosi`, answers from the cycle after the 24th with the bits of the image word after word, bit 7 first, and measures
  the number of cycles with `sm_cs_n` low (it must be `24 + 8n`). Every transaction is compared with the tape: address
  and number of words (record `n * (2 + 32b)`, row `0x1000 + 16 token`); an extra or a missing transaction fails.
- **Link monitor.** Replies must come in the order of the messages: RES (19 bytes) for an ACT, ROW (18) for an EMBED, ACK
  (1) for a CONFIG, nothing for a PREFETCH. Checked per byte: header type, tag echo, layer and expert (or token) echo,
  the payload against the tape, `l` on the last byte only, no unexpected byte, and the hold rule (`tx_d`, `tx_v`, `tx_l`
  do not change until the byte moved). With `+bp=1` `tx_r` is random (about half of the cycles).
- **Events.** `evt_act_hit`, `evt_act_miss`, `evt_pf_load` are counted; at the last byte of every reply the counts must
  equal the tape's (cumulative, from the golden cache simulator), and at the end too. An extra or a wide pulse is a
  difference of the count.
- **End of run.** After the last message the bench waits until the tile has consumed everything and its transactions are
  done, then 300 more cycles in which nothing may happen (no byte, no transaction, no event), then checks the totals.
- **Watchdog.** No byte and no slow-memory activity for 20000 cycles, or more than 3 million cycles: `FAIL`.
- A CONFIG switches the slow-memory image to the one of its precision (+slow2=, +slow4=, +slow8=), after the tile has
  finished everything before it: a run can change the precision.

Plusargs (`chip.yaml` sets them per test): `+tape=<file>` and `+tapedir=<folder>`; `+slow=<file>` (or `+slow2=`, `+slow4=`,
`+slow8=` for a run with CONFIGs of several precisions) with `+imgdir=<folder>` (default `+datadir=`, default `data`);
`+gaps=1`; `+bp=1`; `+seed=<n>`; `+stat=1` (a `STAT` line per message with the cycle counts: `measure.py`);
`+trace=1` (every byte, event and transaction). By hand, from this folder (`../../..` is the repository root, tools
only in the container, so run it through `dc.sh` from the root):

```
chip/examples/moe_tile/dc.sh sh -c 'cd chip/examples/moe_tile && iverilog -g2012 -o /ws/build/dev/tile.vvp tb/tb_moe_tile.v rtl/*.v ../rv32i_core/rtl/*.v ../moe_unit/rtl/*.v'
chip/examples/moe_tile/dc.sh vvp -n build/dev/tile.vvp +datadir=chip/examples/moe_tile/data +tapedir=chip/examples/moe_tile/tiledata +tape=tape_real_b4_uniform_pf1_t1.hex +slow=slow_b4_t1.hex +stat=1
```

### Tapes

`gen_tile_vectors.py` writes the tapes of `tiledata/` from the golden model (format in its docstring: one message per
line, with the payload, the expected reply, the cumulative event counts and the slow-memory transaction it must cause).
`uv run python chip/examples/moe_tile/gen_tile_vectors.py gen | check | stats`. The fast tests regenerate them and
compare.

| tapes | what | tests |
|---|---|---|
| `tape_real_b<b>_<uniform\|skewed>_pf<0\|1>_t<0\|1>` | the messages tile 0 and tile 1 receive in the 8-token golden run (seed 1) at 2, 4, 8 bits, both routing patterns, prefetch off and on: CONFIG, EMBED (tile 0), ACT, PREFETCH, with the `xn` of the golden layers and their `y`; 24 tapes, 10 to 32 messages | `rtl_real_*` (24) |
| `tape_dir_b<b>_t<0\|1>` + `slow_dir_b<b>_t<t>.hex` | directed cache scenarios (below) on the four records of a tile with extreme and random `xn` (all 127, all -128, alternating); 30 messages | `rtl_dir_*` (6) |
| `tape_dirprec_t<0\|1>` | CONFIG in the middle of a run with a precision change 4, 2, 8, 2, 4, an EMBED, a PREFETCH; the images of the three precisions | `rtl_dirprec_*` (2) |

The directed images are the model's image of the tile with `sh1` and `sh2` changed to a different value in every record.
The model's experts mostly have the same shifts, which hides a tile that reads the header of the wrong slot (the first
version of the tapes missed that mutation, see below); the expected values are `expert_forward` of the golden operations on
these records.

Directed cache scenarios (`tape_dir_*`, with the lookup, victim and addresses from the golden `CacheSim`): PREFETCH of a
record that is not resident (loads, `evt_pf_load`) and of a resident one (no event, no load); an ACT hit on the prefetched
record; an EMBED in the middle (the cache is untouched; tile 1 holds no table and the row is zeros); a miss into the lowest
invalid slot; a resident PREFETCH that makes the other record the least recently used, so the next miss evicts the one
that was *not* prefetched; hits on both slots; two ACTs to the same record in a row; misses for evicted records; a CONFIG in
the middle (flush: the previous resident records miss) with the invalid-slot rule again; evictions by PREFETCH.
Totals per directed tape: 20 ACT (10 hits, 10 misses), 6 PREFETCH (4 load), 2 CONFIG, 2 EMBED.

### Tests in `chip.yaml`

32 RTL tests (`rtl_dir_*` 6, `rtl_dirprec_*` 2, `rtl_real_*` 24; each with a fixed pattern of `+gaps` and `+bp`: one in
four runs plain, one with gaps and backpressure, one with gaps, one with backpressure; fixed seeds), 5 gate-level tests.
The `sim` stage takes about a minute for all RTL tests (1 to 3 s each).

### Gate-level subset

The gate-level simulation is about 220 cycles per second on the synthesized netlist (Icarus Verilog, zero delay; 17000
cycles in 77 s), against about 8000 per second in RTL. All 32 tapes are 389499 cycles, about 30 minutes; chip.yaml runs
a subset of five tests, covering the three precisions, every message type, a precision change, gaps and backpressure, in
about 5 minutes (the five measured together, in parallel, on the synthesized netlist; the routed netlist has more cells
and is somewhat slower):

| test | tape | cycles | time on the synthesized netlist |
|---|---|---|---|
| `gate_dir_b2_t1` | `tape_dir_b2_t1`, gaps and backpressure | 13168 | 68 s |
| `gate_dirprec_t0` | `tape_dirprec_t0` (precision changes, EMBED with the table) | 16969 | 77 s |
| `gate_real_b8_s_t1_pf1` | `tape_real_b8_skewed_pf1_t1` (8 bits, skewed routing, prefetch on) | 11469 | 67 s |
| `gate_real_b4_u_t0_pf1` | `tape_real_b4_uniform_pf1_t0` (4 bits, EMBED, prefetch, backpressure) | 15869 | 75 s |
| `gate_real_b2_u_t0_pf0` | `tape_real_b2_uniform_pf0_t0` (2 bits, EMBED, no prefetch) | 7434 | 40 s |

Every single tape would stay under the 10 minutes per test (the longest, `tape_dir_b8`, is 38512 cycles, about 3 minutes);
the subset is set by the budget of a whole build, not by one test. The other tapes run at RTL only. Before the subset was
fixed, the bench was also run by hand on the synthesized netlist with several tapes (all passed), to catch a mismatch
between synthesis and simulation early.

### Mutation testing

```
uv run python chip/examples/moe_tile/mutate.py chip/examples/moe_tile chip/examples/moe_tile/mutations.json --jobs 8
```

`mutate.py` (generic, `../moe_tile/mutate.py` is shared with `moe_unit`) copies the project, applies ONE bug of
`mutations.json` and runs the RTL tests until one fails. For this tile it gained two generic keys: `edits` (several
replacements per bug) and `post` (commands run in the copy after the edits: here `fw/build.sh --inside`, which
assembles the mutated firmware and regenerates the ROM, so a firmware bug is tested the way it would run). 40 bugs, 20 in
the firmware, 20 in the RTL:

| mutation | in | the bug | first check that fails |
|---|---|---|---|
| `lru_updated_on_miss_only` | firmware | a hit does not mark its slot most recently used (mru changes on a miss only) | rtl_dir_b2_t0: slow-memory address: 0, expected 66 |
| `victim_slot0_when_slot1_invalid` | firmware | with slot 0 valid and slot 1 invalid the victim is slot 0 (a valid record is evicted) | rtl_dir_b2_t0: slow-memory address: 0, expected 132 |
| `victim_is_mru` | firmware | with both slots valid the victim is the most recently used slot instead of the least recently used | rtl_dir_b2_t0: slow-memory address: 0, expected 66 |
| `tag_is_expert_not_n` | firmware | the cache tag is the expert number, not n = layer*2 + (expert >> 2) (records of the two layers collide) | rtl_dir_b2_t0: slow-memory address: 264, expected 66 |
| `record_stride_wrong_at_2_bits` | firmware | the address of record n at 2 bits is n*130 instead of n*66 (shift 7 instead of 6 when p = 0) | rtl_dir_b2_t0: slow-memory address: 130, expected 66 |
| `record_length_truncated_to_8_bits` | firmware | the load length is cut to 8 bits (an 8-bit record of 258 words loads 2) | rtl_dir_b8_t0: slow-memory words: 2, expected 258 |
| `flush_on_config_forgotten` | firmware | CONFIG sets the precision but does not clear the valid bits and mru | rtl_dir_b2_t0: evt_act_hit count at a reply: 6, expected 5 |
| `pf_load_event_missing` | firmware | a PREFETCH that loads raises no evt_pf_load | rtl_dir_b2_t0: evt_pf_load count at a reply: 0, expected 1 |
| `resident_prefetch_raises_event` | firmware | a PREFETCH of a resident record raises evt_pf_load and waits for a load that did not start | rtl_dir_b2_t0: evt_pf_load count at a reply: 2, expected 1 |
| `sh2_read_from_slot_0` | firmware | the shift sh2 is always read from slot 0 | rtl_dir_b2_t0: reply payload byte 0 of message 5: 58, expected 29 |
| `prefetch_replies` | firmware | a PREFETCH that loads is answered with an ACK | rtl_dir_b2_t0: a reply the tape does not expect |
| `ack_missing` | firmware | CONFIG is not answered | rtl_dir_b2_t0: reply type: 4, expected 7 |
| `hit_and_miss_events_swapped` | firmware | evt_act_hit and evt_act_miss are raised the wrong way round | rtl_dir_b2_t0: evt_act_hit count at a reply: 0, expected 1 |
| `silu_skipped` | firmware | the SILU command between the two MATVEC is left out | rtl_dir_b2_t0: reply payload byte 0 of message 3: -8, expected -6 |
| `w2_base_without_offset` | firmware | MATVEC W2 reads its weights from the base of W1 | rtl_dir_b2_t0: reply payload byte 0 of message 3: 7, expected -6 |
| `embed_row_address_8_per_token` | firmware | the embedding row of token v is read at 0x1000 + 8 v | rtl_dir_b2_t0: slow-memory address: 4120, expected 4144 |
| `rx_accepts_next_packet_while_pending` | RTL | the receiver keeps rx_r high and takes the next packet while a message is pending (backpressure broken) | rtl_dir_b2_t0: slow-memory address: 258, expected 0 |
| `last_flag_missing_on_res` | RTL | `l` is not asserted on the last byte of a RES packet | rtl_dir_b2_t0: tx_l (last byte flag) at byte: 18, expected 18 |
| `miso_sampled_one_cycle_late` | RTL | the loader samples sm_miso one cycle late | rtl_dir_b2_t0: reply payload byte 0 of message 3: -128, expected -6 |
| `loaded_word_bit_order_reversed` | RTL | a loaded word is written into the fast memory with its bits reversed | rtl_dir_b2_t0: reply payload byte 0 of message 3: 4, expected -6 |
| `slot_1_base_address_256` | RTL | slot 1 starts at word 256 instead of 258 (its first two words overlap the end of slot 0) | rtl_dir_b2_t0: reply payload byte 0 of message 5: 0, expected 29 |
| `transaction_one_word_short` | RTL | the loader ends the transaction one word early (cs_n goes high after n-1 words) | rtl_dir_b2_t0: slow-memory words: 65, expected 66 |
| `address_phase_one_cycle_short` | RTL | the address phase lasts 23 cycles instead of 24 | rtl_dir_b2_t0: slow-memory transaction length in cycles: 551, expected 24 |
| `address_sent_lsb_first` | RTL | the address is sent least significant bit first | rtl_dir_b2_t0: slow-memory address: 530432, expected 4144 |
| `pop_does_not_wait_for_reply` | RTL | POP does not wait until the reply has been sent (the receiver is freed too early) | rtl_dir_b2_t1: tx d, v or l changed before the byte moved |
| `payload_index_off_by_one` | RTL | the ACT payload byte i is written to element i-1 of register 0 (rotated) | rtl_dir_b2_t0: reply payload byte 0 of message 3: -8, expected -6 |
| `reply_tag_not_echoed` | RTL | the tag of the reply header is 0 instead of the tag of the message | rtl_dir_b2_t0: reply tag: 0, expected 1 |
| `row_loaded_into_register_2` | RTL | an embedding row is loaded into vector register 2, the ROW is sent from register 3 | rtl_dir_b2_t0: reply payload byte 0 of message 4: x, expected 67 |
| `cmd_write_does_not_wait_for_unit` | RTL | a CMD write is not held while the unit is busy (the command is lost) | rtl_dir_b2_t0: reply payload byte 0 of message 3: x, expected -6 |
| `tx_starts_while_unit_busy` | RTL | TX_GO does not wait for the unit: the reply reads the vector registers while MATVEC writes them | rtl_dir_b2_t0: reply payload byte 0 of message 3: -83, expected -6 |
| `sm_wait_does_not_block` | RTL | SM_WAIT returns at once: the unit starts on a half-loaded slot | rtl_dir_b2_t0: reply payload byte 0 of message 3: x, expected -6 |
| `rx_hdr_read_does_not_wait` | RTL | the RX_HDR read does not wait for a pending message (the firmware reads a stale header) | rtl_dir_b2_t0: a reply the tape does not expect |
| `peek_slot_inverted` | RTL | the header words sh1 and sh2 of the wrong slot are read | rtl_dir_b2_t0: reply payload byte 0 of message 3: x, expected -6 |
| `pf_event_on_wrong_bit` | RTL | the evt_pf_load output is bit 1 of the event register (shared with evt_act_miss) | rtl_dir_b2_t0: evt_pf_load count at a reply: 0, expected 1 |
| `sh1_read_from_slot_0` | firmware | the shift sh1 is always read from slot 0 | rtl_dir_b2_t0: reply payload byte 0 of message 5: 47, expected 29 |
| `prefetch_hit_does_not_touch_mru` | firmware | a PREFETCH of a resident record does not mark it most recently used (an ACT hit does) | rtl_dir_b2_t0: slow-memory address: 0, expected 66 |
| `tag_ignores_layer` | firmware | the cache tag is expert >> 2 (the records of layer 0 and 1 of one tile collide) | rtl_dir_b2_t0: reply payload byte 1 of message 7: 0, expected -1 |
| `slot_1_base_in_command_256` | firmware | the MATVEC base address of slot 1 is 256 + 2 (the slot has 258 words) | rtl_dir_b2_t0: reply payload byte 0 of message 5: -24, expected 29 |
| `tx_ignores_ready` | RTL | the transmitter moves to the next byte whether or not tx_r was high (bytes are lost under backpressure) | rtl_dir_b2_t1: tx d, v or l changed before the byte moved |
| `activation_written_to_register_1` | RTL | the received activations go to vector register 1 instead of register 0 | rtl_dir_b2_t0: reply payload byte 0 of message 3: 0, expected -6 |

**40 mutations, 40 caught, 0 missed** (74 s with 8 jobs). The first version of the list (34 bugs) had one escape,
`sh2_read_from_slot_0`: the golden model's experts have the same `sh2` in almost every record, so reading the header word
of the wrong slot gave the right result. The directed images with a different `sh1` and `sh2` in every record (above)
fix that; `sh1_read_from_slot_0` was added and is caught too. Bugs that are equivalent by symmetry (victim choice when both
slots are invalid: slot 0 or slot 1 gives the same cache behaviour) were left out of the list.

## Clock

`period_ns: 60` is a placeholder: it is not a measured closing point and not a product target. The `rv32i_core` closes at
30 ns on sky130A and 50 ns on gf180mcuD, the tile adds the combinational ROM and the fast-memory read mux to paths around
the core and the unit. The orchestrator measures it.

## Results

Synthesis numbers are from `icflow build ... --until synth` (Yosys through LibreLane, Verilator lint clean, no latch, no
`signed` in the netlist); the rest is filled from the full builds.

| | sky130A | gf180mcuD |
|---|---|---|
| shortest passing period / fmax from it | TBD | TBD |
| cells after synthesis | 17477 | TBD |
| flip-flops (fast memory share) | 5875 (4128 of them the fast memory, 70 %) | TBD |
| cell area after synthesis | 271186 um2 | TBD |
| die area / final utilization | TBD | TBD |
| total power as reported | TBD | TBD |
| DRC / LVS / antenna / XOR | TBD | TBD |
| wall time (s): sim, synth, pnr, sta, signoff incl. gate sim | 46, 96, TBD | TBD |
