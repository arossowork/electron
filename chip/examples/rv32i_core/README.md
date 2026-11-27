# rv32i_core

A small RV32I core written from scratch (no code from any other core), hardened as a standalone block: no pad ring, no
Tiny Tapeout wrapper, die sized by `die.utilization`. It is the first building block of a system of several cores,
memories and other blocks as separate dies, so it is tied to no memory and no pinout: all it has is one valid/ready bus.

```
uv run icflow build chip/examples/rv32i_core                    # sky130A
uv run icflow build chip/examples/rv32i_core --pdk gf180mcuD
uv run icflow trace chip/examples/rv32i_core --pdk <pdk>
```

## What is and is not implemented

Implemented: RV32I base integer ISA, unprivileged: `lui auipc jal jalr`, the six branches, `lb lh lw lbu lhu`,
`sb sh sw`, the nine OP-IMM and ten OP instructions. `fence` (funct3 = 0) is a no-op.

Not implemented, and every one of them traps: M, A, F, D, C (a 16-bit instruction is an illegal instruction), the CSR
instructions and `fence.i` (Zifencei), `mret`, `wfi`. There are no CSRs, no interrupts, no privilege modes.

`trap` is raised, and the core stops, on: `ecall`, `ebreak` (and any other SYSTEM encoding), any illegal or unsupported
encoding, a load or store whose address is not aligned to its size (`lh lhu sh` need address bit 0 = 0; `lw sw` need
bits 1:0 = 0), and a taken `jal`, `jalr` or branch whose target is not a multiple of 4 (there is no C extension, so a
2-byte aligned target is still misaligned). A branch that is not taken never traps. The trapping instruction has no side
effect (no store, no register write, `pc` stays on it). `trap` stays set until `rst_n`. The bus is idle while it is set.
This is a deliberate simplification: it is not RISC-V trap behaviour (there is no `mtvec`, no `mcause`).

The register file has no reset (flip-flops with an enable, 31 x 32 bits). Software must not read a register before it has
written it; the test environment clears x1..x31 first.

## Block diagram, in words

`rv32i_core.v` holds the state machine, the instruction decoder, `pc` (30 bits, bits 1:0 are always 0), the instruction
register `ir` and the bus logic. It uses two blocks:

- `rv32i_regfile.v`: 31 registers of 32 flip-flops (x0 is a constant), two asynchronous read ports, one write port.
- `rv32i_alu.v`: adder/subtractor, barrel shifter (one cycle), logic, and the compare flags `eq lt ltu` that serve the
  branches and `slt`. It also computes addresses of loads, stores and `jalr`.

A second adder (`pc` + immediate) gives the branch, `jal` and `auipc` targets; `pc` + 4 is the link value and the next
`pc`. Load data goes through a shifter and sign extender, store data through a replicator and a strobe decoder.

## State machine

```
         ready                 any trap condition (illegal, misaligned, ecall, ...)
 FETCH ----------> EXEC ----------------------------------------------> TRAP (until rst_n)
   ^                 | ALU, LUI, AUIPC, JAL, JALR, branch, fence: write rd, update pc
   |                 +--------------------------------------------------> FETCH
   |                 | load or store (address aligned)
   |   ready         v
   +-------------- MEM
```

- `FETCH`: `mem_valid = 1, mem_instr = 1, mem_addr = pc`. At the clock edge with `mem_ready` the word goes to `ir`.
- `EXEC`: decode, read registers, ALU, write `rd`, set `pc` (target if a jump is taken, else `pc` + 4). One cycle.
  A load or store only goes on to `MEM`.
- `MEM`: one data transfer. A load writes `rd` at the clock edge with `mem_ready`; `pc` moves on.
- `TRAP`: `trap = 1`, `mem_valid = 0`.
- `rst_n` (synchronous, low) sets `FETCH`, `pc = RESET_VECTOR` (parameter, default 0; bits 1:0 are ignored) and clears `trap`.

Cycles with an always-ready memory: 2 per instruction (fetch, exec), 3 for loads and stores (jumps and branches have no
penalty). Measured on the ISA tests: 12791 instructions in 26432 cycles, CPI 2.06. Every wait state of the memory adds
one cycle to each transfer.

## Bus

Names: `mem_valid`, `mem_instr`, `mem_ready`, `mem_addr[31:0]`, `mem_wdata[31:0]`, `mem_wstrb[3:0]`, `mem_rdata[31:0]`.

```
clk        _/-\_/-\_/-\_/-\_/-\_/-\_
mem_valid  _____/-----------------\__
mem_addr   -----< A                >--
mem_ready  _____________/-----\_____        the transfer completes at the edge where valid and ready are both 1
mem_rdata  -------------< D    >----        read: sampled at that edge
```

- A transfer completes at the rising clock edge where `mem_valid` and `mem_ready` are both high. `mem_ready` may be high
  while `mem_valid` is low (it is ignored) and may be high in the same cycle `mem_valid` rises (no wait state).
- Until it completes, `mem_valid`, `mem_instr`, `mem_addr`, `mem_wstrb` and (for a write) `mem_wdata` do not change.
- `mem_addr` is a word address (bits 1:0 are 0). `mem_wstrb` selects the bytes of a write (`sb`: one bit, `sh`: two
  adjacent, `sw`: all four); it is 0 for a read and for every instruction fetch. `mem_wdata` is meaningful only with a
  non-zero `mem_wstrb`; it holds the register value copied to every position that can take it. `mem_rdata` is read as a
  whole word; the core picks and extends the bytes itself.
- `mem_instr` = 1 marks an instruction fetch. One bus, so no bridge between instruction and data side is needed; a
  memory that is slower than the core (serial flash, a link to another die) only holds `mem_ready` low.
- The core never has more than one request in flight and does not prefetch.

## Verification

`tb/tb_rv32i_core.v` is one self-checking bench. It uses ports only, so the same file runs on the RTL and on the routed
gate-level netlist (it relies on the default `RESET_VECTOR` of 0). It prints `PASS`, or lines that start with `FAIL`.

1. The 40 programs of `rv32ui`, in three bus modes: always ready; `mem_ready` random every cycle (also while
   `mem_valid` is low); a random 0 to 7 cycle latency per transfer. The random generator has a fixed seed. A program
   ends with a store to `0x1000_0000` (1 = pass, 2n+1 = test case n failed); the limit is 200000 cycles.
2. Directed tests, in the same three modes: `ecall`, `ebreak`, 24 illegal encodings (zero, all ones, CSR, `mret`, `wfi`,
   M, compressed, `fence.i`, bad funct7/funct3, other opcodes), misaligned `lw lh lhu sw sh`, misaligned `jal`, taken
   `beq`, `bge`, `jalr` (and the cases that must not trap: a not-taken branch to a misaligned target, `lh`, `lb`, `sb`, `sh`
   at legal addresses, `fence`, `jalr` with bit 0 set), x0 stays zero after ALU, load, `lui`, `auipc`, `jal`, `jalr`
   writes, reset while a store waits on the bus (no write, restart at 0), reset after a trap.
3. A protocol check on every cycle: a request that was not accepted does not change, `mem_addr[1:0]` = 0, no write
   strobe on a fetch, no request while `trap` is set.

Plusargs: `+hexdir=<dir>` (the folder of the `.hex` files; `chip.yaml` sets it to `{project}/fw/hex`) and `+modes=<mask>`
(bit i runs bus mode i; default 7), `+list=<file>` (the ISA programs to run, one name per line, read from the hex folder;
default `tests.txt`) and `+directed=0` (skip the directed tests). By hand, from this folder:
`iverilog -g2012 -o /tmp/tb.vvp tb/tb_rv32i_core.v rtl/*.v && vvp -n /tmp/tb.vvp`.

Skipped from `rv32ui`: `fence_i` (needs Zifencei, outside the ISA of this version) and `ma_data` (needs misaligned data
access; this core traps instead). The other 40 programs run, in RTL and at gate level, in all three bus modes.

Time: the whole bench takes 2.5 s on the RTL and 28 s (sky130A) and 45 s (gf180mcuD) on the routed netlist (zero delay), so the functional
gate-level test runs everything; the SDF test uses a subset (below).

### Test programs: `fw/`

`fw/riscv-tests/` is a copy of the `rv32ui` set of riscv-tests (URL, commit, license: `fw/riscv-tests/SOURCE.md`).
`fw/env/riscv_test.h` and `fw/link.ld` are written for this project (no CSRs, the verdict is one store to a fixed address).
The `.hex` files in `fw/hex/` are committed, so `icflow build` needs no compiler; `fw/hex/tests.txt` lists the programs.
To regenerate them (needs `riscv64-unknown-elf-gcc`, or docker with the pinned image, which the script uses itself):

```
chip/examples/rv32i_core/fw/build.sh      # -march=rv32i -mabi=ilp32 -nostdlib; GCC 16.1.0 of the image
```

A fast test (`chip/tests/test_rv32i_core_example.py`) fails when a vendored `.S` has no `.hex`, or the reverse.

`chip.yaml` uses two optional fields of `tests[]` that `icflow` gained for this example (`plusargs`, `data`, `timeout_s`;
`docs/chip-yaml.md`): the bench reads the `.hex` files from the read-only project folder.

## Clock

The clock is not a product decision yet. The period in `chip.yaml` is the measured closing point of the unmodified design,
not a target, and carries no margin; it is pending a product decision. The search per PDK started at a relaxed period and
stopped when the next period was within 10 % of the last passing one or failed. The setup slack is the worst over all
corners of the PDK, after extraction.

The numbers changed with the repair settings of `icflow` (the resizer now repairs in the slowest corner with the extracted
wire capacitance; `docs/chip-flow.md`, "Why max-slew and max-cap violations appeared"): the earlier flow gave 30 ns on
`sky130A` and 50 ns on `gf180mcuD`, with 2659 and 106 slew and capacitance violations that nothing blocked.

| PDK | periods tried (ns) | result |
|---|---|---|
| sky130A | 30, 24, 22, 23 | 30 pass (+6.24), 24 pass (+1.44), 22 fail (-0.16), 23 pass (+0.64) |
| gf180mcuD | 50, 46, 45 | 50 pass (+3.60, one run outside `icflow` with the same repair settings), 46 pass (+0.40), 45 pass (+0.19) |

The value in `chip.yaml` is 45 ns, the one the slower PDK closes at: 44 was not tried (the slack falls 0.21 ns per ns, so
about 44 would be the limit, within 2 %). `sky130A` closes at 23 ns. Utilization 0.5 worked on both PDKs at every period
(final utilization after repair buffers and fillers 0.697 and 0.674); it was not tuned.

## Results

Build at 45 ns, `die.utilization: 0.5`, verdict PASS and 9/9 requirements verified on both PDKs.

| | sky130A | gf180mcuD |
|---|---|---|
| shortest passing period / fmax from it | 23 ns / 43 MHz (slack 0.64 ns) | 45 ns / 22 MHz (slack 0.19 ns) |
| setup / hold slack at 45 ns (worst corner) | 18.24 ns (`max_ss`) / 0.068 ns (`min_ff`) | 0.19 ns (`max_ss`) / 0.230 ns (`min_ff`) |
| max-slew / max-cap violations, every corner | 0 / 0 | 0 / 0 |
| max-fanout violations (a warning) | 2 (`max_ff`) | 0 |
| cells after synthesis | 4918 | 7948 |
| flip-flops | 1058 | 1058 |
| cell area after synthesis | 63386 um2 | 250205 um2 |
| die area / final utilization | 138690 um2 / 0.697 | 532520 um2 / 0.674 |
| worst IR drop (nominal corner), fraction of the supply | 0.0104 % (VGND) | 0.0272 % (VSS) |
| DRC / LVS / antenna / XOR | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |
| wall time (s): sim, synth, pnr, sta, signoff incl. both gate simulations | 5, 30, 1613, 56, 1678 | 6, 64, 456, 119, 2532 |

The wall times were taken with five to ten other builds running on the machine; they are an upper bound.

## Timing simulation

`tb/tb_rv32i_core.v` also runs as `timing: sdf` test `rv32i_sdf`: the routed netlist with the PDK timing models and the
post-extraction SDF, at the 45 ns of `chip.yaml`, in the slowest and the fastest corner, with `icflow`'s setup, hold, width
and period checks (`docs/chip-flow.md`, "Timing simulation"). It runs a subset of the ISA tests, the 13 programs of
`fw/hex/sdf_tests.txt` (`add sub addi lui sll slt beq bne jal jalr lw sw st_ld`), in the always-ready bus mode, without the
directed tests (`+list=sdf_tests.txt +modes=1 +directed=0`), plus the register-file-as-X check: 4027 instructions in 8257
cycles instead of 12791 in 26432 per mode. On `sky130A` it needs about 16 minutes per corner on a loaded machine (958 s
`max_ss`, 897 s `min_ff`).
On `sky130A` the run has 4164 setup/hold windows and 2116 width checks per corner and two INTERCONNECT entries of a
constant output bit that the simulator cannot annotate; the test passes with no violation.

## Uninitialised state

The register file has no reset. `x_start_test` in the bench runs first, while the register file still holds X: one
18-instruction program with `lui`, `auipc`, `jal`, `addi`, `andi`, `xori`, `slti` and a not-taken `bne`, whose unused
`rs1` and `rs2` fields point at registers that were never written (x8, x20 to x25), then stores the results; the bench
checks that the bus, the control and the stored results stay known and have the right values. A control program that stores a register
nobody wrote confirms that the X does appear there, so the test is not vacuous. The result, in RTL, on the routed netlist
(functional) and in the SDF run (both corners): X reaches only the data of a register a program reads without having written it, never the
control, the address, the strobes or the PC (in this program and in the 13 ISA programs of the SDF run, which also run with
the register file as X). That is a software contract (a program must write a register before it reads
it), not a hardware fault, and no reset was added.
