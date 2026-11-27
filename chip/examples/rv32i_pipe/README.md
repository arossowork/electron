# rv32i_pipe

A pipelined RV32I core written from scratch, designed for clock frequency and hardened as a standalone block like
`rv32i_core` (no pad ring, die sized by `die.utilization`). Same ISA and same trap behaviour as `rv32i_core`; the
differences are the pipeline, two separate buses and the clock.

```
uv run icflow build chip/examples/rv32i_pipe                    # sky130A
uv run icflow build chip/examples/rv32i_pipe --pdk gf180mcuD
uv run icflow trace chip/examples/rv32i_pipe --pdk <pdk>
```

## What is and is not implemented

Implemented: RV32I base integer ISA, unprivileged. `fence` is a no-op. `ecall`, `ebreak`, any illegal or unsupported
encoding (M, A, F, D, C, CSR, `fence.i`, `mret`, `wfi`), a misaligned load or store, and a taken jump or branch to a
target that is not a multiple of 4 set the sticky `trap` and stop the core: older instructions complete, the trapping
instruction and everything younger have no effect, both buses are idle while `trap` is set, and only `rst_n` clears it.
This is a deliberate simplification, not RISC-V trap behaviour (no `mtvec`, no `mcause`).

Not implemented: branch prediction (static predict-not-taken only), out-of-order execution, any CSR, interrupts, M or C,
caches. A response of either memory can not be delayed (see "Buses"): the memory must answer exactly one cycle after it
has accepted a request.

## Pipeline

Six stages. In words, left to right in program order:

```
F  fetch      imem_valid/imem_addr from registers; response 1 cycle after the accepted request -> 4-entry queue
D  decode     queue head, decode, register read (32:1 mux), write-back bypass, hazard compare, jal target + redirect
X  execute    operand select (registered one-hot), ALU (Kogge-Stone adder), branch compare, store alignment
M  memory     dmem_valid, dmem_addr, dmem_wdata, dmem_wstrb are the outputs of this stage's registers
W  load data  dmem_rdata arrives (one cycle after the accepted request), aligned and sign extended
B  write back register file write from registers (also the last forwarding source)
```

- **Fetch.** `imem_valid` and `imem_addr` come straight from registers. The memory answers one cycle after it accepted
  a request, and the answer can not be stopped, so the core only issues a request when the queue has a free entry for it
  (credit counter: entries held + one in flight + one being requested must be below 4). A redirect (taken branch, jal,
  jalr) while a request is still waiting for `imem_ready` does not change the request (the bus rule: a request is held
  unchanged until accepted). The stale request is accepted, its answer is dropped, and the fetch continues from the
  redirect target.
- **Decode.** jal is resolved here: the target adder runs in D and the fetch queue is flushed. Two bubbles.
- **Execute.** Conditional branches and jalr are resolved here (predict not taken): 3 bubbles when taken, 0 when not
  taken. The three operand multiplexers have at most three one-hot inputs, with selects registered in D.
- **Memory.** `dmem_*` outputs are register outputs, so the data bus has no logic on the output side.
- **Write.** The load data is aligned and sign extended from `dmem_rdata`, which arrives straight from the input pins,
  into a register.
- **Trap handling.** The trap flag travels with the instruction. When the trapping instruction reaches X, younger
  instructions are squashed and fetch stops; `trap` rises after the trapping instruction has retired and no instruction
  request waits on the bus.

## Hazards and how they are handled

| hazard | handling | cost |
|---|---|---|
| result of the instruction 1 behind (ALU), consumer in X | forwarded from M (`m_res`) into X | none |
| 2 behind | forwarded in D from M, selected there, captured into `e_rs1/e_rs2` | none |
| 3 behind | forwarded in D from W (load data already aligned) | none |
| 4 behind | write-back bypass in D from B | none |
| store data, branch operands, jalr base | same four paths (the second operand and the store data share the multiplexer inputs) | none |
| load, consumer 1 behind | stall: the load result is forwarded only after it is registered | 2 bubbles |
| load, consumer 2 behind | stall | 1 bubble |
| load, consumer 3 or more behind | forwarded | none |
| taken branch, jalr | resolved in X, queue and younger stages flushed | 3 bubbles |
| jal | resolved in D | 2 bubbles |
| memory not ready (`dmem_valid` and not `dmem_ready`) | D and X freeze; operands are captured into the X registers so the selects do not point at values that move on; W and B keep draining | the wait |
| writes to x0 | the write enable includes rd != 0, so x0 is never a producer in any forwarding path | none |
| wrong-path instructions | squashed on the way into X by the redirect; a bubble that decodes as a store is not allowed to drive the bus | none |

## Buses

Both buses have the same timing, written here as a diagram in words, one column per clock cycle:

```
cycle         0        1        2        3        4
xxx_valid     1        1        1        1        0
xxx_addr      A        A        B        C        -
xxx_ready     0        1        1        0        -
accepted?     no       YES(A)   YES(B)   no       -
xxx_rdata     junk     junk     data(A)  data(B)  junk
```

A request is `valid` with an address (and, on the data bus, `dmem_wstrb`, 0 for a read, and `dmem_wdata`). It is
accepted at the clock edge where `valid` and `ready` are both 1. Until then `valid`, `addr`, `wstrb` and `wdata` do not
change. The response (`xxx_rdata`) is valid in the cycle after the accepted request, for the address accepted in the
cycle before, and carries no valid/ready of its own: the memory always has to deliver it. Without a request the data
bus carries junk, which the core ignores. The memory is synchronous: it registers the address at the accepting edge and
presents the data one cycle later. `ready` may depend on `valid` combinationally or not; the core does not care.

The reset is synchronous, active low. While `rst_n` is low both buses are idle after one cycle. A request that was
waiting on either bus is abandoned (no write happens after the reset), and the fetch restarts at `RESET_VECTOR`
(parameter, default 0).

## Register file without reset

The 31 x 32 register flip-flops have no reset. A reset costs one AND gate in front of each of the 992 data inputs, an
extra gate on the write path and a 992-load reset net. The price is that a register that was never written reads as
unknown (X in simulation): software must write a register before it reads it. The riscv-tests environment and the
random-test generator clear x1..x31 first, the testbench checks that every program only reads registers it wrote
(`FAIL test bug`). All control flip-flops (valid bits, trap, the fetch queue and bus registers) have the reset, so
the core itself never depends on a register value that nothing uses.

## Restructuring rounds

The first build (baseline) was the straightforward pipeline. After it, three rounds, each on the worst setup path of
the previous result. Numbers are the worst setup slack at the worst corner (`max_ss_100C_1v60`), sky130A, with the
period target set to 13.5 ns on purpose (the flow repairs timing at the typical corner, so a short target shows how
far each change moves the worst path). The light copy of the project used for these builds only differs in the tests.

| round | path before | change | setup slack at 13.5 ns |
|---|---|---|---|
| baseline | write-back register -> forwarding multiplexer (a222oi) -> adder carry chain, about 13 gate levels -> result multiplexer -> `m_res` flop | none | -3.836 ns |
| R1 | the same: the carry chain | Kogge-Stone carry network for the adder and for the comparator (`rv32i_pipe_ks.v`). Synthesis re-maps part of it to majority-gate chains, so the gain is smaller than the structure suggests | -3.351 ns |
| R2 | operand flop -> four-input operand multiplexer -> comparator -> taken -> flush -> five fan-out buffers -> fetch queue flop | the older producers (M, W, B) are selected and forwarded in D and captured into the X operand registers; X keeps a multiplexer of at most three one-hot inputs with registered selects | -2.730 ns |
| R3 (tried, reverted) | select flop with a five-buffer fan-out chain (2.9 ns) -> a22oi -> compare -> flush | register the redirect (`rd_q`, `rd_tgt`): the fetch redirect is one cycle later, +1 bubble on every taken branch | -2.976 ns, no gain, so not kept |

R3 is the third round and is not in the RTL. Its cost would have been one more bubble for every taken branch (taken
branches are roughly one instruction in six in the random programs); it was dropped because the worst setup slack did
not improve. The final RTL is R1 + R2.

More stages were not tried. The measured closing period (next section) is set by the flow, not by the logic depth
alone, so a seventh stage would not have shown its gain.

## Clock

The clock is not a product decision yet. The period in `chip.yaml` is 32 ns, the point that passes the whole flow on both
PDKs; it is not the shortest period of sky130A.

Flow version of the numbers below: `icflow` with `RSZ_CORNERS` = `max_ss` and `min_ff` (sky130A), repair margin 40 percent,
measured wire capacitance, CTS buffer distance 100 um (`docs/chip-flow.md`, "Why max-slew and max-cap violations appeared").
Builds up to `sta` on a copy with a reduced test list, `die.utilization: 0.5`.

| PDK | period (ns) | setup slack (ns) | hold slack (ns) | max slew / max cap violations | `sta` |
|---|---|---|---|---|---|
| sky130A | 22 | +6.54 | +0.091 | 0 / 0 | pass |
| sky130A | 17 | +1.54 | +0.091 | 0 / 0 | pass |
| sky130A | 15.6 | +0.140 | +0.091 | 0 / 0 | pass |
| sky130A | 15.5 | +0.040 | +0.091 | 0 / 0 | pass |
| gf180mcuD | 15.5 | -6.58 | +0.071 | 10 / 0 | fail |

The shortest passing period on sky130A is 15.5 ns (64.5 MHz). The layout is the same for all four periods (the placement
does not use timing, and the setup repair found nothing to do), so the slack moves one to one with the period and the
limit is 15.46 ns; 15.5 ns was not lowered further. At 15.5 ns the flow was run up to `sta` only: the gate-level tests and
the sign-off stages (`signoff`, `gds`) were not run at this period. On gf180mcuD the period of 15.5 ns fails by 6.6 ns, so
`chip.yaml` stays at 32 ns, the earlier measured point (30 ns failed by 0.81 ns with the older flow; 32 ns was not re-run
with this flow version).

Before the change of the flow settings, the sky130A search ended at 28 ns (older flow: repair in the typical corner,
16.5 to 25 ns failed by about 2 ns). With the older repair and 22 ns, `sta` left hold -0.043 ns at `min_ff_n40C_1v95` and
4 max-slew violations at `max_ss_100C_1v60`; the causes are in `docs/chip-flow.md`.

## Results

Builds with the real `chip.yaml` (32 ns, `die.utilization: 0.5`), verdict PASS and 9/9 requirements verified on both
PDKs. `rv32i_core` columns are from its README (builds at 50 ns, one build per PDK, not re-run here), its CPI is
re-measured with the same programs (`tb/tb_core_cpi.v`, outside the flow).

| | rv32i_core sky130A | rv32i_pipe sky130A | rv32i_core gf180mcuD | rv32i_pipe gf180mcuD |
|---|---|---|---|---|
| shortest passing period / fmax | 30 ns / 33 MHz | 28 ns / 36 MHz (32 ns / 31 MHz in `chip.yaml`) | 50 ns / 20 MHz | 32 ns / 31 MHz |
| CPI: ISA set / directed / random | 2.06 / 2.26 / 2.29 | 1.167 / 1.352 / 1.321 | same | same |
| instructions per second, ISA set | 16.2 M | 30.6 M at 28 ns, 26.8 M at 32 ns | 9.7 M | 26.8 M |
| instructions per second, random set | 14.6 M | 27.0 M at 28 ns, 23.7 M at 32 ns | 8.7 M | 23.7 M |
| cells after synthesis | 4918 | 6449 | 7948 | 9185 |
| flip-flops | 1058 | 1498 | 1058 | 1498 |
| cell area after synthesis | 63386 um2 | 79452 um2 | 250205 um2 | 271364 um2 |
| die area / final utilization | 138690 um2 / 0.593 | 172221 um2 / 0.612 | 532520 um2 / 0.611 | 576150 um2 / 0.607 |
| total power as reported | 2.75 mW at 50 ns | 11.5 mW at 32 ns | 72.8 mW at 50 ns | 195.9 mW at 32 ns |
| max slew / max cap violations (sta) | 2659 / not stated | 2559 / 4 | not stated / 106 | 387 / 5 |
| DRC / LVS / antenna / XOR | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| wall time: sim, synth, pnr, sta, signoff incl. gate sim (s) | 3, 9, 413, 14, 151 | 4523, 21, 636, 20, 334 | 3, 16, 179, 41, 328 | 3331, 27, 359, 56, 710 |

Notes on the table. The sim time of `rv32i_pipe` is long because the RTL test checks every retirement against the
reference model (RVFI) and the machine was loaded (load 6 to 20) while it ran. Power is not at the same clock: the pipe
column is at 32 ns, the core column at 50 ns. Cells and area grow by a quarter (sky130A) because of the 4-entry fetch
queue, the forwarding multiplexers, the Kogge-Stone network and the pipeline registers (1498 against 1058 flip-flops).

The CPI of `rv32i_core` for the ISA set (2.06) is from its README; for the directed and random sets it was measured with
`tb/tb_core_cpi.v` (235287 instructions in 538508 cycles, 6389 in 14436). The pipe retires the same instruction counts.

Slew and cap: the maximum transition limit is violated at 2559 pins in the worst corner of sky130A (limit 0.75 ns,
worst `_09101_/Y` at 2.0 ns; mostly pins behind the flow's fan-out and wire repair buffers) and the maximum capacitance
limit at 4 nets: `clkbuf_0_clk/X` (the clock root, 0.33 pF against 0.20), `_09101_/Y`, `_07887_/Y`, `_07681_/Y`. On
gf180mcuD 387 slew violations (limit 3 ns in the worst corner, worst `_11378_/ZN` at 4.95 ns) and 5 cap nets:
`clkbuf_0_clk/Z`, `wire577/Z`, `_14367_/Z`, `wire377/Z`, `max_cap575/Z`. `icflow` does not gate on them and this
example does not limit them.

## What limits the clock

The final worst path, sky130A, 32 ns build (slack 5.1 ns, arrival about 26.4 ns with 2 ns clock latency): a flop of the
operand select -> register read multiplexer (mux4) -> forwarding gates (a22oi, a2111oi) -> **23 `clkdlybuf4s25_1`
buffers in a row, 12.3 ns of the 24 ns of logic** -> comparator (maj3 chain, xor) -> `taken` -> flush logic (nor4,
or4b, and3) -> the fetch queue flop. A chain of the same kind is the worst path of the 22.5 ns build too (about 25 buffers, 12 ns of 22 ns of logic).
The buffers are named `wire*` and `max_cap*`; they exist already after the flow's post-placement `repair_design` step
(75 `wire*` and 41 `max_cap*` delay cells in the 22.5 ns netlist) and are not hold buffers (those are named `hold*`).
The two ends of the chain are 22 um apart in the final layout, so it is not a wire length problem; the net is driven by
a weak cell (`a2111oi_0`) with a large slew, which is the likely trigger, but the cause inside the flow was not
investigated. Without the chain the path would be about 12 ns of logic.

Final worst path on gf180mcuD, 32 ns: arrival 34.9 ns, 37 timing points, same structure (operand select flop, mux4,
forwarding, comparator, flush, fetch flop), with two `dlyb_1` delay cells (4.5 ns) and the clock tree skew in it.

What this means, as input for a faster process:

- Both builds are limited by the flow's buffering of weak-driver nets, not by gate depth: the slack at the worst corner
  stays near -2 ns for periods from 16.5 to 25 ns (-2.2, -1.7, -2.1, -1.9 ns) before it turns positive at 28 ns because the flow stops
  optimizing once the typical corner meets the period, and the worst corner is slower by a fixed ratio. `rv32i_core`
  behaves the same (its 28 ns build fails by 0.8 ns, 30 ns passes): the pipeline gained little in frequency (28 ns
  against 30 ns on sky130A, 32 ns against 50 ns on gf180mcuD) and a lot in CPI (1.17 to 1.35 against 2.06 to 2.29).
- Logic path inside the core: register read mux -> forward -> 32-bit compare -> taken -> flush -> queue. The taken
  branch loop (compare in X, flush of the fetch queue) is the first thing to cut with a registered redirect; R3 showed
  it does not help while the flow's buffer chains dominate.
- Operand fan-out: every operand bit drives the ALU, the comparator, the store aligner and the forward capture.
- For a faster process the order is: (1) the flow: avoid the delay-cell repair buffers (a different buffer choice or
  cell exclusion in `repair_design`), (2) the compare to redirect loop, (3) the register read mux (32:1) as its own
  stage.

## Verification

The testbench `tb/tb_rv32i_pipe.v` is one file for RTL and gate level. It has two bus agents (one 64 KiB memory behind
them, answer one cycle after the accepted request, junk when idle), six bus configurations (always ready; random ready
on the instruction bus, on the data bus, on both; both with random 0 to 7 cycle latency; both sparse), a periodic-ready
sweep (period 2 to 4, every phase, both buses), a protocol check of both buses on every cycle (aligned addresses, no X,
a request not changed while waiting, no write strobe without a request, no request while `trap`), and a behavioural
reference model of RV32I written from the ISA. At RTL level (`tb/tb_rtl.v` defines `RISCV_FORMAL`) the model runs first to
get the final memory and the expected verdict, and every retirement on the RVFI port is compared with the model step by
step (order, pc, instruction, registers read and written, memory access, trap). At gate level the same bench runs without
RVFI and compares the final memory and the trap.

Plusargs: `hexdir`, `cfgs` (bit mask of the six configurations), `sets` (1 ISA, 2 generated directed, trap and x0, 4
random, 8 built-in directed tests, 16 reset tests), `nrand`, `nseeds`, `sweep`, `seed`, `only=<program>`, `failfast`,
`trace`.

Tests in the build (`chip.yaml`): `pipe_rtl` (sets 11 = ISA, generated, built-in; configurations always ready and both
random; 218 runs), `pipe_rand` (12 random programs, always ready: 235287 retired instructions, 310974 cycles),
`pipe_gate` (the 40 ISA programs, always ready and both buses random, on the routed netlist: 80 runs).

Regression run by hand on the final RTL (same bench, outside the flow; times were measured with a loaded machine):

| run | result |
|---|---|
| ISA, 6 configurations, 2 seeds (`sets=1 cfgs=63 nseeds=2`) | PASS, 440 runs, 41 min |
| generated directed, trap and x0 programs, 6 configurations, 2 seeds, periodic sweep (`sets=2 cfgs=63 nseeds=2`) | PASS, 654 runs, 92 min |
| built-in directed tests (`sets=8 cfgs=63 nseeds=2`) | PASS, 234 runs, 3 min |
| reset tests (`sets=16 cfgs=63`) | PASS, 16 runs, 15 min |
| random programs, 6 configurations, 2 seeds, `rnd_00`, `rnd_04`, `rnd_08` | PASS, 11 runs each; the other nine programs were run with always-ready memories only (build test `pipe_rand`) |

So the 200000 retired instructions are met with always-ready memories (235287); with wait states 3 of the 12 random
programs (60977 instructions) were run in each of the five wait-state configurations and two seeds. Not run: the nine
other random programs with wait states.

### Directed tests

`tb/tb_rv32i_pipe.v` has built-in directed tests and `fw/gen/gen_pipe_tests.py` writes the committed `.hex` files
(`fwd_core` a sweep over every producer distance, consumer operand and instruction class, `fwd_full`, `lu_branch` load-use
followed by branches, `bc_chain` back-to-back taken branches, `wp_poison` wrong-path instructions that would trap or
store, `x0_misc`, 24 `trap_*` programs including a trap in the delay window of a taken branch, a trap behind a load-use
stall and older stores landing, and 12 random programs `rnd_00..11`). The generator is deterministic; a fast test checks
that it reproduces the committed files. Stalls from either memory landing on every stage are covered by running these
programs with the random, latency, sparse and periodic ready configurations. The reset tests abort `fwd_full` at 16
points (a store waiting on the data bus, a fetch waiting on the instruction bus, both, and 12 cycles in between), check
that the buses are idle one cycle after `rst_n` goes low, reload the memory and run the program again with the full check;
a reset after a trap clears `trap`.

### Mutation check

`tb/mutate.py` copies `rtl/rv32i_pipe.v` into a temporary directory, applies one deliberate bug, and runs the stages
(cheap to expensive) until one fails. Nothing is written in the project. Result on the final RTL:

21 mutants, all caught (first failing stage and check shown). Each is one text replacement in a temporary copy.

| mutant | bug | caught by |
|---|---|---|
| `fwd_priority` | W beats M in the D forwarding priority | ISA tests, RVFI: `add` rs1_rdata |
| `no_flush_x` | taken branch in X does not flush the fetch queue | ISA tests, RVFI: `add` pc_rdata |
| `wrongpath_enters_x` | instruction behind a taken branch not squashed into X | ISA tests, RVFI: `add` pc_rdata |
| `store_not_suppressed` | a bubble that decodes as a store drives the bus | ISA tests, protocol check: strobe without request |
| `d_adv_ignores_stall` | D advances while M is held by the data memory | ISA tests with both buses random, RVFI: `lb` pc_rdata |
| `no_loaduse_m` | no stall for a load at distance 2 | ISA tests, RVFI: `lb` rs1_rdata |
| `no_wb_bypass` | no write-back bypass into operand a in D | ISA tests, RVFI: `add` rs1_rdata |
| `x0_forwarded` | a write to x0 is forwarded | ISA tests, RVFI: `add` rd_wdata |
| `b_no_wb_fwd` | no write-back bypass into operand b and store data | ISA tests, RVFI: `and` rs2_rdata |
| `store_data_no_m_fwd` | store data not forwarded from M | ISA tests, RVFI: `add` rs2_rdata |
| `load_fwd_raw` | load in W forwarded to D unaligned | ISA tests, RVFI: `lb` rs1_rdata |
| `xb_no_m_fwd` | operand b not forwarded from M into X | ISA tests, RVFI: `add` rd_wdata |
| `stale_load_data` | load data aligned from the previous cycle's word | ISA tests, RVFI: `lb` rd_wdata |
| `d_jal_over_x` | a jal in D wins over a taken branch in X | ISA tests, RVFI: `jalr` pc_rdata |
| `trap_no_squash` | younger instructions not squashed after a trap | generated `trap_older_effects_0`, RVFI: retired after the trap |
| `branch_trap_not_taken` | a not-taken branch to a misaligned target traps | generated `trap_jal_misaligned_after_not_taken` |
| `jalr_bit0` | jalr target bit 0 not cleared before the alignment check | generated `x0_misc`, RVFI: trap |
| `fetch_pend_dropped` | a redirect changes a request that is waiting | ISA tests with both buses random, protocol check: request changed |
| `drop_pend_dropped` | the response of a stale request is kept | ISA tests with both buses random, RVFI: `add` insn |
| `queue_overflow` | fetch credit allows one entry too many | ISA tests with both buses random, RVFI: `ld_st` insn |
| `reset_keeps_store` | reset does not abandon the data request | reset tests: not fetching address 0 with an idle data bus |

A twenty-second mutant, `no_hold_capture` (the operands are not captured into the X registers while X is frozen by the
data memory), survived every stage that was run (ISA, wait states on each bus, generated programs; the heavy stage was
stopped after 45 minutes). By reading the RTL it is an equivalent mutant: X is frozen only while M holds a load or a
store, and neither can be the producer of an operand that the instruction in X selects from M (a load's consumer waits
in D until the load data is registered). The capture logic in the RTL is therefore redundant; it was left in.
`mutate.py --skip-isa` (to show what the new tests catch without the riscv-tests) was not run.

### Gate level

The gate-level run is `pipe_gate` above, on the routed netlist with the PDK cell models: the 40 ISA programs, always ready
and both buses random. Its time is part of the signoff time in the table. The wait-state configurations beyond that,
the generated directed and the random programs were not run at gate level.

## Layout of the folder

```
rtl/        rv32i_pipe.v (core), rv32i_pipe_alu.v, rv32i_pipe_ks.v (carry network), rv32i_pipe_regfile.v
tb/         tb_rv32i_pipe.v (bench), tb_rtl.v / tb_gate.v (entry points), mutate.py, tb_core_cpi.v (CPI of rv32i_core)
fw/         riscv-tests (vendored, see fw/riscv-tests/SOURCE.md), env, link.ld, build.sh, gen/gen_pipe_tests.py, hex/
```

`fw/build.sh` rebuilds the 40 ISA hex files (needs a RISC-V toolchain, not part of the flow) and keeps the generated ones.
The icflow change made for this example: the folder of the testbench is now on the include path of the simulator, so a
bench may `include` a helper (`docs/chip-yaml.md`, test in `chip/tests/test_icflow_tools.py`).
