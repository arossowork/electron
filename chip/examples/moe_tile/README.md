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
| `rtl/moe_tile_fmem.v` | fast memory: 516 words of 8 bits, flip-flops, read port of the unit, peek of the first four words of each slot |
| `rtl/moe_tile_rom.v` | program ROM, **generated** from `fw/hex/moe_tile_fw.hex` by `fw/mkrom.py` |
| `fw/moe_tile_fw.S`, `fw/build.sh` | firmware (RV32I assembly, no stack, no data memory) and the script that builds hex, listing and ROM |
| `fw/count_insns.py` | counts the instructions the firmware executes per message (a small RV32I interpreter; the numbers of note 6.4) |
| `fw/hex/moe_tile_fw.hex`, `moe_tile_fw.lst` | the firmware as the ROM holds it, and its disassembly (both committed: the flow needs no compiler) |
| `tb/tb_moe_tile.v` | the one self-checking bench |
| `gen_tile_vectors.py`, `tiledata/` | the generator of the tapes and the images of the directed tapes, and its output (committed) |
| `model/`, `data/` | the golden model and its files (milestone 3a, precision per record since 2026-11-26; the slow-memory images `data/slow_<alloc>_t<t>.hex` with alloc b2, b4, b8, mixed are used here) |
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
  and number of words (the index table `0x0FFC`, 4 words, at every CONFIG; the record `n` at the sum of the lengths of the
  records before it, `2 + 32 b_n` words; the row `0x1000 + 16 token`); an extra or a missing transaction fails. At the end
  it compares the **words read from the slow memory**, counted on the wires per class (index table, records, rows) and the
  number of transactions, with the totals line (type 0) that ends the tape: the generator takes them from the golden cache
  simulator and checks them against `words_read` of `data/cache_*.json` (the golden counters).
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
- The slow-memory image is one of four banks (alloc b2, b4, b8, mixed: the allocation of the records, note 4.3 decision A).
  A CONFIG line of a tape names the bank that is served from that CONFIG on (the CONFIG payload on the wire is reserved 0),
  after the tile has finished everything before it: a run can change the image, and so the index table the next CONFIG
  reads (`tape_dircfg`).

Plusargs (`chip.yaml` sets them per test): `+tape=<file>` and `+tapedir=<folder>`; `+slow=<file>` (every bank) or
`+slow_b2=`, `+slow_b4=`, `+slow_b8=`, `+slow_mixed=` (one image per bank, for a run whose CONFIGs switch the image) with
`+imgdir=<folder>` (default `+datadir=`, default `data`);
`+gaps=1`; `+bp=1`; `+seed=<n>`; `+stat=1` (a `STAT` line per message with the cycle counts: `measure.py`);
`+trace=1` (every byte, event and transaction). By hand, from this folder (`../../..` is the repository root, tools
only in the container, so run it through `dc.sh` from the root):

```
chip/examples/moe_tile/dc.sh sh -c 'cd chip/examples/moe_tile && iverilog -g2012 -o /ws/build/dev/tile.vvp tb/tb_moe_tile.v rtl/*.v ../rv32i_core/rtl/*.v ../moe_unit/rtl/*.v'
chip/examples/moe_tile/dc.sh vvp -n build/dev/tile.vvp +datadir=chip/examples/moe_tile/data +tapedir=chip/examples/moe_tile/tiledata +tape=tape_real_mixed_uniform_pf1_t1.hex +slow=slow_mixed_t1.hex +stat=1
```

### Tapes

`gen_tile_vectors.py` writes the tapes of `tiledata/` from the golden model (format in its docstring: one message per
line, with the payload, the expected reply, the cumulative event counts and the slow-memory transaction it must cause; a
last line of type 0 with the totals the golden simulator counts).
`uv run python chip/examples/moe_tile/gen_tile_vectors.py gen | check | stats`. The fast tests regenerate them and
compare. The allocations (note 4.3, decision A): `b2`, `b4`, `b8` (every record at that precision, with an index table of
four equal codes) and `mixed` (records 0 to 3 of every tile at 2, 4, 8 and 4 bits: index `0, 1, 2, 1`, offsets `0, 66, 196,
454`, so a tile holds records of three precisions).

| tapes | what | tests |
|---|---|---|
| `tape_real_<alloc>_<uniform\|skewed>_pf<0\|1>_t<0\|1>` | the messages tile 0 and tile 1 receive in the 8-token golden run (seed 1) for each allocation, both routing patterns, prefetch off and on: CONFIG, EMBED (tile 0), ACT, PREFETCH, with the `xn` of the golden layers and their `y`; 32 tapes, 8 to 32 messages | `rtl_real_*` (32) |
| `tape_dir_<alloc>_t<0\|1>` + `slow_dir_<alloc>_t<t>.hex` | directed cache scenarios (below) on the four records of a tile with extreme and random `xn` (all 127, all -128, alternating), for the four allocations; 30 messages | `rtl_dir_*` (8) |
| `tape_dirmix_t<0\|1>` | the mixed image: records of 2, 4, 8 and 4 bits are loaded, evicted and reloaded in a loop into the same two slots (a slot that held an 8-bit record gets a 2-bit one and the other way round), by ACT and by PREFETCH, three rounds in different orders, with a CONFIG in the middle; 64 messages, 43 loads | `rtl_dirmix_*` (2) |
| `tape_dircfg_t<0\|1>` | CONFIG that switches the image: b4, b2, b8, mixed, b2, mixed (another index table, other offsets and lengths at every CONFIG), an EMBED, a PREFETCH; 29 messages | `rtl_dircfg_*` (2) |

The directed images are the model's image of the tile with `sh1` and `sh2` changed to a different value in every record
(the precision code in header word 0 stays). The model's experts mostly have the same shifts, which hides a tile that reads
the header of the wrong slot (the first version of the tapes missed that mutation, see below); the expected values are
`expert_forward` of the golden operations on these records.

Directed cache scenarios (`tape_dir_*`, with the lookup, victim and addresses from the golden `CacheSim`): PREFETCH of a
record that is not resident (loads, `evt_pf_load`) and of a resident one (no event, no load); an ACT hit on the prefetched
record; an EMBED in the middle (the cache is untouched; tile 1 holds no table and the row is zeros); a miss into the lowest
invalid slot; a resident PREFETCH that makes the other record the least recently used, so the next miss evicts the one
that was *not* prefetched; hits on both slots; two ACTs to the same record in a row; misses for evicted records; a CONFIG in
the middle (flush: the previous resident records miss) with the invalid-slot rule again; evictions by PREFETCH.
Totals per directed tape: 20 ACT (10 hits, 10 misses), 6 PREFETCH (4 load), 2 CONFIG, 2 EMBED. In the mixed image the same
scenario runs with records of different lengths, so the victim slot holds a record of another precision at almost every
load.

### Tests in `chip.yaml`

44 RTL tests (`rtl_dir_*` 8, `rtl_dirmix_*` 2, `rtl_dircfg_*` 2, `rtl_real_*` 32; each with a fixed pattern of `+gaps` and
`+bp`: one in four runs plain, one with gaps and backpressure, one with gaps, one with backpressure; fixed seeds), 5
gate-level tests. The `sim` stage takes under two minutes for all RTL tests (1 to 5 s each).

### Gate-level subset

The gate-level simulation is about 220 cycles per second on the synthesized netlist (Icarus Verilog, zero delay; 17000
cycles in 77 s), against about 8000 per second in RTL. The 44 tapes of the RTL tests are 686676 cycles, about 52 minutes at
gate level; chip.yaml runs a subset of five tests, covering the three precisions of uniform records and the mixed
allocation, every message type, a CONFIG that changes the index, gaps and backpressure, in about 2 minutes in parallel (437
s one after the other, measured on the synthesized sky130A netlist on an idle machine; gf180mcuD takes about 1.5 times as long; the routed netlist has more cells and is somewhat slower):

| test | tape | cycles | time on the synthesized netlist |
|---|---|---|---|
| `gate_dir_mixed_t1` | `tape_dir_mixed_t1` (records of 2, 4, 8, 4 bits in two slots, evictions, CONFIG in the middle), gaps and backpressure | 26558 | 121 s |
| `gate_dircfg_t0` | `tape_dircfg_t0` (CONFIG switches b4, b2, b8, mixed, b2, mixed: the index is read again; EMBED with the table) | 27230 | 119 s |
| `gate_real_b8_s_t1_pf1` | `tape_real_b8_skewed_pf1_t1` (8 bits, skewed routing, prefetch on) | 11804 | 65 s |
| `gate_real_b4_u_t0_pf1` | `tape_real_b4_uniform_pf1_t0` (4 bits, EMBED, prefetch, backpressure) | 16465 | 84 s |
| `gate_real_b2_u_t0_pf0` | `tape_real_b2_uniform_pf0_t0` (2 bits, EMBED, no prefetch) | 7729 | 48 s |

(The subset of the version before decision A had 66000 cycles and 327 s one after the other: the two directed tapes that
changed the precision of the whole tile were replaced by their per-record counterparts, which are longer because the mixed
image loads records of 8 bits and loops through them.) The longest tape, `tape_dirmix_t1` (69084 cycles with gaps and
backpressure), was also run by hand on the synthesized netlist: PASS in 351 s with the other four in parallel; every single
tape stays under the 10 minutes per test, and the subset is set by the budget of a whole build, not by one test. The other
tapes run at RTL only. The bench was also run by hand on the synthesized netlist before the subset was fixed (all passed),
to catch a mismatch between synthesis and simulation early.

### Mutation testing

```
uv run python chip/examples/moe_tile/mutate.py chip/examples/moe_tile chip/examples/moe_tile/mutations.json --jobs 8
```

`mutate.py` (generic, `../moe_tile/mutate.py` is shared with `moe_unit`) copies the project, applies ONE bug of
`mutations.json` and runs the RTL tests until one fails. For this tile it gained two generic keys: `edits` (several
replacements per bug) and `post` (commands run in the copy after the edits: here `fw/build.sh --inside`, which
assembles the mutated firmware and regenerates the ROM, so a firmware bug is tested the way it would run). 52 bugs, 31 in
the firmware, 21 in the RTL. The 12 at the bottom of the list (from `record_offset_missing_2n`) are the ones for decision A
(precision per record: the index table, the offsets, the length of a load, the decoding of the precision code):

| mutation | in | the bug | first check that fails |
|---|---|---|---|
| `lru_updated_on_miss_only` | firmware | a hit does not mark its slot most recently used (mru changes on a miss only) | rtl_dir_b2_t0: slow-memory address: 0, expected 66 |
| `victim_slot0_when_slot1_invalid` | firmware | with slot 0 valid and slot 1 invalid the victim is slot 0 (a valid record is evicted) | rtl_dir_b2_t0: slow-memory address: 0, expected 132 |
| `victim_is_mru` | firmware | with both slots valid the victim is the most recently used slot instead of the least recently used | rtl_dir_b2_t0: slow-memory address: 0, expected 66 |
| `tag_is_expert_not_n` | firmware | the cache tag is the expert number, not n = layer*2 + (expert >> 2) (records of the two layers collide) | rtl_dir_b2_t0: slow-memory address: 8, expected 66 |
| `record_length_truncated_to_8_bits` | firmware | the load length is cut to 8 bits (an 8-bit record of 258 words loads 2) | rtl_dir_b8_t0: slow-memory words: 2, expected 258 |
| `flush_on_config_forgotten` | firmware | CONFIG reads the index but does not clear the valid bits and mru | rtl_dir_b2_t0: reply payload byte 0 of message 15: -2, expected 0 |
| `pf_load_event_missing` | firmware | a PREFETCH that loads raises no evt_pf_load | rtl_dir_b2_t0: evt_pf_load count at a reply: 0, expected 1 |
| `resident_prefetch_raises_event` | firmware | a PREFETCH of a resident record raises evt_pf_load and waits for a load that did not start | rtl_dir_b2_t0: evt_pf_load count at a reply: 2, expected 1 |
| `sh2_read_from_slot_0` | firmware | the shift sh2 is always read from slot 0 | rtl_dir_b2_t0: reply payload byte 0 of message 5: 58, expected 29 |
| `prefetch_replies` | firmware | a PREFETCH that loads is answered with an ACK | rtl_dir_b2_t0: a reply the tape does not expect |
| `ack_missing` | firmware | CONFIG is not answered | rtl_dir_b2_t0: reply type: 4, expected 7 |
| `hit_and_miss_events_swapped` | firmware | evt_act_hit and evt_act_miss are raised the wrong way round | rtl_dir_b2_t0: evt_act_hit count at a reply: 0, expected 1 |
| `silu_skipped` | firmware | the SILU command between the two MATVEC is left out | rtl_dir_b2_t0: reply payload byte 1 of message 3: -37, expected -40 |
| `w2_base_without_offset` | firmware | MATVEC W2 reads its weights from the base of W1 | rtl_dir_b2_t0: reply payload byte 0 of message 3: 19, expected -62 |
| `embed_row_address_8_per_token` | firmware | the embedding row of token v is read at 0x1000 + 8 v | rtl_dir_b2_t0: slow-memory address: 4120, expected 4144 |
| `rx_accepts_next_packet_while_pending` | RTL | the receiver keeps rx_r high and takes the next packet while a message is pending (backpressure broken) | rtl_dir_b2_t0: slow-memory address: 0, expected 4092 |
| `last_flag_missing_on_res` | RTL | `l` is not asserted on the last byte of a RES packet | rtl_dir_b2_t0: tx_l is 0 at reply byte 18 of 19 |
| `miso_sampled_one_cycle_late` | RTL | the loader samples sm_miso one cycle late | rtl_dir_b2_t0: reply payload byte 0 of message 3: -128, expected -62 |
| `loaded_word_bit_order_reversed` | RTL | a loaded word is written into the fast memory with its bits reversed | rtl_dir_b2_t0: reply payload byte 0 of message 3: -122, expected -62 |
| `slot_1_base_address_256` | RTL | slot 1 starts at word 256 instead of 258 (its first two words overlap the end of slot 0) | rtl_dir_b2_t0: reply payload byte 0 of message 5: 0, expected 29 |
| `transaction_one_word_short` | RTL | the loader ends the transaction one word early (cs_n goes high after n-1 words) | rtl_dir_b2_t0: slow-memory words: 3, expected 4 |
| `address_phase_one_cycle_short` | RTL | the address phase lasts 23 cycles instead of 24 | rtl_dir_b2_t0: slow-memory transaction length in cycles: 55, expected 24 |
| `address_sent_lsb_first` | RTL | the address is sent least significant bit first | rtl_dir_b2_t0: slow-memory address: 523776, expected 4092 |
| `pop_does_not_wait_for_reply` | RTL | POP does not wait until the reply has been sent (the receiver is freed too early) | rtl_dir_b2_t1: tx d, v or l changed before the byte moved |
| `payload_index_off_by_one` | RTL | the ACT payload byte i is written to element i-1 of register 0 (rotated) | rtl_dir_b2_t0: reply payload byte 1 of message 3: -53, expected -40 |
| `reply_tag_not_echoed` | RTL | the tag of the reply header is 0 instead of the tag of the message | rtl_dir_b2_t0: reply tag: 0, expected 1 |
| `row_loaded_into_register_2` | RTL | an embedding row is loaded into vector register 2, the ROW is sent from register 3 | rtl_dir_b2_t0: reply payload byte 0 of message 4: x, expected 67 |
| `cmd_write_does_not_wait_for_unit` | RTL | a CMD write is not held while the unit is busy (the command is lost) | rtl_dir_b2_t0: reply payload byte 0 of message 3: x, expected -62 |
| `tx_starts_while_unit_busy` | RTL | TX_GO does not wait for the unit: the reply reads the vector registers while MATVEC writes them | rtl_dir_b2_t0: reply payload byte 0 of message 3: -26, expected -62 |
| `sm_wait_does_not_block` | RTL | SM_WAIT returns at once: the unit starts on a half-loaded slot | rtl_dir_b2_t0: reply payload byte 0 of message 3: 0, expected -62 |
| `rx_hdr_read_does_not_wait` | RTL | the RX_HDR read does not wait for a pending message (the firmware reads a stale header) | rtl_dir_b2_t0: a reply the tape does not expect |
| `peek_slot_inverted` | RTL | the header words sh1 and sh2 of the wrong slot are read | rtl_dir_b2_t0: watchdog: more than 3000000 cycles |
| `pf_event_on_wrong_bit` | RTL | the evt_pf_load output is bit 1 of the event register (shared with evt_act_miss) | rtl_dir_b2_t0: evt_pf_load count at a reply: 0, expected 1 |
| `sh1_read_from_slot_0` | firmware | the shift sh1 is always read from slot 0 | rtl_dir_b2_t0: reply payload byte 0 of message 5: 47, expected 29 |
| `prefetch_hit_does_not_touch_mru` | firmware | a PREFETCH of a resident record does not mark it most recently used (an ACT hit does) | rtl_dir_b2_t0: slow-memory address: 0, expected 66 |
| `tag_ignores_layer` | firmware | the cache tag is expert >> 2 (the records of layer 0 and 1 of one tile collide) | rtl_dir_b2_t0: reply payload byte 1 of message 7: 0, expected -1 |
| `slot_1_base_in_command_256` | firmware | the MATVEC base address of slot 1 is 256 + 2 (the slot has 258 words) | rtl_dir_b2_t0: reply payload byte 0 of message 5: -24, expected 29 |
| `tx_ignores_ready` | RTL | the transmitter moves to the next byte whether or not tx_r was high (bytes are lost under backpressure) | rtl_dir_b2_t1: tx d, v or l changed before the byte moved |
| `activation_written_to_register_1` | RTL | the received activations go to vector register 1 instead of register 0 | rtl_dir_b2_t0: reply payload byte 0 of message 3: 0, expected -62 |
| `record_offset_missing_2n` | firmware | the address of record n is 64 P_n without the 2 words of every record before it (n*2 missing) | rtl_dir_b2_t0: slow-memory address: 64, expected 66 |
| `index_words_0_and_1_swapped` | firmware | CONFIG reads the index words 0 and 1 in the wrong order (the precision codes of records 0 and 1 are swapped) | rtl_dir_mixed_t0: slow-memory words: 130, expected 66 |
| `offset_sum_after_8_bit_record_wrong` | firmware | the offset of record 3 adds the length of record 2 as if it had the precision of record 1 (wrong after an 8-bit record) | rtl_dir_mixed_t0: slow-memory address: 326, expected 454 |
| `pc_decoded_from_bits_5_4` | firmware | the precision code of a loaded record is taken from bits [5:4] of header word 0 instead of [6:5] (bit 4 belongs to sh1) | rtl_dir_b4_t0: reply payload byte 0 of message 3: x, expected -16 |
| `record_length_ignores_pc` | firmware | a miss always loads 258 words, the length of an 8-bit record, whatever the index says | rtl_dir_b2_t0: slow-memory words: 258, expected 66 |
| `index_kept_from_first_config` | firmware | CONFIG reads the index again but keeps the offsets and precisions of the first one (not re-read) | rtl_dircfg_t0: slow-memory words: 130, expected 66 |
| `index_word_3_ignored` | firmware | the precision code of record 3 is taken as 0 (2 bits): its length is 66 words whatever the index says | rtl_dir_b4_t0: slow-memory words: 66, expected 130 |
| `offset_field_3_bits_wide` | firmware | the offset sum P_n is masked to 3 bits (a record after 12 units of 64 words, 3 records of 8 bits, gets a wrong address) | rtl_dir_b8_t0: slow-memory address: 4, expected 516 |
| `sh1_not_masked` | firmware | sh1 is taken from the whole header word 0 (the precision code, bits [6:5], leaks into the command) | rtl_dir_b4_t0: reply payload byte 0 of message 3: -29, expected -16 |
| `w1_precision_missing` | firmware | MATVEC W1 always runs at 2 bits (the precision field of its command is left out) | rtl_dir_b4_t0: reply payload byte 0 of message 3: 4, expected -16 |
| `w2_precision_missing` | firmware | MATVEC W2 always runs at 2 bits (the precision field of its command is left out) | rtl_dir_b4_t0: reply payload byte 0 of message 3: 4, expected -16 |
| `w2_offset_always_8_bits` | firmware | the base of W2 is base of W1 + 128 (the 8-bit value) whatever the precision of the record | rtl_dir_b2_t0: reply payload byte 0 of message 3: x, expected -62 |
| `peek_word_index_one_bit` | RTL | the peek of the fast memory decodes one bit of the word number (index words 2 and 3 read as 0 and 1) | rtl_dir_mixed_t0: slow-memory words: 66, expected 258 |

**52 mutations, 52 caught, 0 missed** (272 s with 6 jobs, the machine loaded). Four of the new ones are not caught by any test of a uniform
allocation (b2, b4, b8: all four index words equal): `index_words_0_and_1_swapped`, `offset_sum_after_8_bit_record_wrong` and
`peek_word_index_one_bit` fail first in `rtl_dir_mixed_t0`, and `index_kept_from_first_config` only in `rtl_dircfg_t0`,
where the image changes at a CONFIG: the mixed allocation and the CONFIG that switches the image are what they are for.
The first version of the list of before decision A (34 bugs) had one escape, `sh2_read_from_slot_0`: the golden model's
experts have the same `sh2` in almost every record, so reading the header word of the wrong slot gave the right result. The
directed images with a different `sh1` and `sh2` in every record (above) fix that; `sh1_read_from_slot_0` was added and is
caught too. `record_stride_wrong_at_2_bits` of that list no longer exists (the stride is gone with the tile-wide precision);
`record_offset_missing_2n` and the others replace it. Bugs that are equivalent by symmetry (victim choice when both slots
are invalid: slot 0 or slot 1 gives the same cache behaviour) were left out of the list.

## Gate level and unknowns (X)

History: the first full gf180mcuD build failed all five gate tests with an `x` in the first RES byte. The cause was the compute
unit's MATVEC address counter `ws_q`, which had no reset: in RTL its first command hides that, but in the synthesized netlist the
incrementer's carry is not masked while a command loads it, so `wm_addr` stayed unknown (`0000000x10`, then `xxxxxxxx..`) through
the first MATVEC. A firmware workaround (ten start-up commands) was committed for a day and is gone: the unit now resets `ws_q`,
`cnt_q`, `j_q`, `gi_q` and `op_q` (`moe_unit` commit 9f260bb), and the tile firmware is the plain one again.

Checked against that unit: all 44 tapes on the gf180mcuD synthesized netlist, the 5 gate entries on the synthesized netlists of both PDKs (each with its own cell
models), and the nets still unknown at the end of a 27000-cycle gate run: only the registers of the core that the firmware never
writes (352 bits) and 8 elements of the hidden vector that no command reads (64 bits); no control state, no engine register,
no memory word. The bench is unchanged and fails on X.

## Clock

`period_ns: 72` is the period of the full build that passes on gf180mcuD (slack +4.2 ns). It is not the shortest passing
period of the final RTL: the search was made with the unit before its reset fix (62 ns failed at -4.54 ns, 66 at -0.54, 68 and
70 passed), then the final RTL was built once, at 72. On sky130A the same period has +24.8 ns of setup slack, but the build
fails at signoff (below). `docs/moe-tile.md`, section 11, has the full table.

## Results

Synthesis numbers are from `icflow build ... --until synth` (Yosys through LibreLane, Verilator lint clean, no latch, no
`signed` in the netlist); the rest is filled from the full builds.

| | sky130A | gf180mcuD |
|---|---|---|
| period of the build / verdict | 72 ns, **FAIL at signoff: 11 nets with antenna violations** (DRC, LVS, XOR 0; 7 nets with `pnr.antenna_repair_iterations: 6`; a run with a 50 % margin hit the 3600 s limit of `pnr`); setup slack +24.76 ns, hold +0.124 ns | 72 ns, PASS (11/11 requirements verified), setup slack +4.21 ns, hold +0.245 ns |
| cells after synthesis | 17578 | 30843 |
| flip-flops (fast memory share) | 5875 (4128 of them the fast memory, 70 %) | 5875 (the same flops: 4128, 70 %) |
| cell area after synthesis | 270911 um2 | 959441 um2 |
| die area / final utilization | 566205 um2 / 0.617 | 1981360 um2 / 0.619 |
| total power as reported | 15.8 mW | 164.9 mW |
| DRC / LVS / antenna / XOR | 0 / 0 / **11** / 0 | 0 / 0 / 0 / 0 |
| wall time (s): sim (44 tests), synth, pnr, sta, signoff incl. gate sim | 47, 56, 2906, 55, 689 (no gds: signoff failed) | 57, 108, 648, 136, 2079 |

The sky130A failure is the antenna check after detailed routing (nets on met2 and met3, 1.0 to 3.3 times the side-area
limit). The tile is not closed on sky130A. Not tried for lack of builds (29 of 30 used): a lower `die.utilization`, a
longer `pnr` timeout with more repair iterations, diodes on the inputs. Section 11.1 of the note has the details.
