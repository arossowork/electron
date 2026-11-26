# moe-tile: a tiled mixture-of-experts accelerator, demonstrator on open PDKs

This note is the contract for the demonstrator. Sections 1 to 10 are the architecture (written first; hardware, firmware and golden model all follow it bit for bit). Section 11 holds the measurements and section 12 the extrapolation; both are filled in from builds and simulations, never from memory.

Status words: **fixed** = decided and binding. **to be recorded** = the RTL author fixes it and writes it into the section named.

## 1. The idea in plain words

A mixture-of-experts (MoE) model has many feed-forward experts per layer; for each token a small router picks `k` of `N`. Only the picked experts are read. The weights are huge, the activation vector is small. So the experts stay where they are stored (in the tiles), and only activation vectors travel.

- Many identical small dies ("tiles"), each with a compute unit, a small programmable controller, a fast memory and an interface to a large slow memory.
- The fast memory holds the hot experts of the tile. It is managed as a cache of the slow memory.
- One control die routes: router, dispatch of the activation to the tiles that own the picked experts, summation of the results, prefetch requests.
- Weights are quantized to 2, 4 or 8 bits with one piece of hardware (bit-serial: one weight bit-plane per cycle, so cycles per weight are proportional to the bit width).
- Real product target (decision of the product person, 2026-11-26): a local LLM for one user, on a large MoE model (reference: DeepSeek-V3 class, 671 billion parameters, about 37 billion read per token). **The constraint is cost: 3,500 USD total cost of the finished unit (cost, not selling price). The goal is the highest single-user token/s that fits in that cost.** 300 token/s is a reference point, not a target; multi-user throughput is not a goal. The fast memory tier is HBM (HBM3E or HBM4 stacks next to the tiles in the package), not LPDDR. SRAM only where strictly necessary: small data read on every token (router weights, normalization, lookup tables, hot embeddings); no SRAM level for expert weights. Flash is for capacity and start-up only, out of the per-token fast path.
- How the demonstrator maps to that product: the tile's fast-memory slots (flip-flops here) stand for the share of the HBM that belongs to that tile; the serial slow memory in the testbench stands for the capacity tier (flash). The cache and its policy, the packets, the formats and the operations are the demonstrator's contract and do not change with the target. What the demonstrator cannot say about the product is listed in section 12.

Out of scope of the tiny model, stated plainly: attention (the compute unit has the operations for it, section 3, and tests them alone, but the tiny model has no attention layer and therefore no KV cache), a language-model head, training. Tokens of the tiny model are independent of each other.

## 2. The tiny model (fixed)

| name | symbol | value | why |
|---|---|---|---|
| layers | L | 2 | smallest value that has a "next layer" for prefetch |
| hidden size | D | 16 | two groups of 8 lanes; a vector is 16 bytes |
| expert hidden size | F | 8 | one group of 8 lanes for the second matrix |
| experts per layer | N | 8 | |
| experts per token and layer | K | 2 | softmax of two is a sigmoid, see 4.6 |
| tiles | T | 4 | tile `e mod 4` owns expert `e` of every layer: 2 experts per layer, 4 per tile |
| fast-memory slots per tile | S | 2 | half of the 4 experts a tile owns; hits and evictions both happen |
| lanes | P | 8 | one weight bit-plane word is 8 bits |
| vocabulary (embedding rows) | V | 16 | |

An expert is `y = W2 · silu(W1 · x)`, `W1` is F x D (8 x 16), `W2` is D x F (16 x 8): 256 weights. One layer is
`x' = x + sum over the K picked experts of gate * expert(rmsnorm(x))`. Sizes are chosen so that one expert at 8 bits is 2064 bits of fast memory (258 words of 8 bits), two slots are 4128 flip-flops, and a token takes some thousand cycles: RTL simulation of a few tokens is seconds to minutes.

### 2.1 Golden model

The golden model is `chip/examples/moe_tile/model/` (`moe_model.py` is the entry point). Where the sections above left a point open, it does this; testbenches and hardware follow these choices.

- **Messages and tags.** The model records the control die's sends in send order: at `start` CONFIG(0) to tiles 0, 1, 2, 3 (the payload byte is reserved and 0, 4.4) and the clearing of `last`; per token EMBED to tile 0, then per layer ACT(a), ACT(bb), then the PREFETCH requests of 4.4. A packet's byte count includes the header: ACT 19, PREFETCH 3, CONFIG 2, EMBED 2, RES 19, ROW 18, ACK 1. The header tag (8.2) is not modelled: it is the sender's choice and the testbench checks only that the reply echoes it.
- **Prefetch edge cases.** The rule of 4.4 is applied literally: for the last layer the next layer is layer 0 (the next token's), and its PREFETCH requests are also sent after the last token of a run; `last[l]` is empty at `start`, so the first token sends no PREFETCH for layer 1. PREFETCH goes to every owner of a remembered expert; if `a` and `bb` are on one tile, that tile gets two ACTs (two different records, 2 slots), then its PREFETCHes. With the host input `pf_en` = 0 no PREFETCH is sent at all (`Model(..., prefetch=False)`, `run(..., prefetch=False)`, `gen --prefetch`); the token outputs do not depend on it, the cache counters and traces do.
- **Finding that led to the rule of 4.4 (kept for the record).** In the first version PREFETCH skipped the tiles that had just got an ACT. Then PREFETCH never loaded in the tiny model: such a tile has had no traffic since layer `l'` last ran there, so the remembered record is still resident, every PREFETCH is a `pf_hit`, and the hit rate and slow-memory words are the same with and without prefetch (measured on the real model and on synthetic traces; still available as the exploration option `skip_busy=True`). With the note's rule PREFETCH loads. Measured, 2 slots, seed 1, 256 tokens (8 tokens in brackets), without / with prefetch: 8 bits uniform hit rate 0.518 / 0.549 (0.312 / 0.375), slow-memory words 131548 / 195274 (5804 / 8642); 8 bits skewed 0.866 / 0.895 (0.781 / 0.781), words 39442 / 64726 (1934 / 1934). Prefetch buys a few points of hit rate for 30 to 65 % more slow-memory traffic at 2 slots, and does nothing once the 4 slots hold all records of a tile; the full table is printed by `moe_model.py report`.
- **Embedding row and slow memory.** A row is 16 bytes, one two's complement int8 per word. A slow-memory read of `n` words costs `25 + 8n` cycles (7). The model counts per tile `words_read` (`sm_words` is the same number under its older name): 4 index words at every CONFIG (one read of 4 words from 0x0FFC, 57 cycles), 16 per EMBED (tile 0), and `2 + 32*b_n` words per record load (ACT miss or PREFETCH that loads) with the `b_n` of that record, split in `words_index`, `words_embed`, `words_records`. The trace entry of a load carries the record's start address (`sm_addr`, the packed offset of 4.3), its length and its precision `bits`.
- **Precision per record (4.3, decision A).** `Model(seed, alloc, pattern)`: `alloc` is an int 2, 4 or 8 (or `b2`, `b4`, `b8`: every record at that precision, which reproduces the earlier uniform model: the expected outputs `expect_b*` are byte for byte the same; the images and counters differ only by the new header bits, the index table and the 4 index words), `mixed`, `usage_uniform`, `usage_skewed` (`usage` = the pattern of the model) or an explicit grid `alloc[layer][expert]` of 2, 4, 8. An expert at precision `b` always has the weights of the PRNG stream `(seed, "expert", b, layer, e)` and the calibrated shifts of the uniform model at `b`, so a mixed allocation is a per-expert pick from the uniform models and its run is bit exact per record (tests compare it with direct integer weights). `mixed`: local record `n = l*2 + (e >> 2)` has `(2, 4, 8, 4)[n]` bits, on every tile, so each tile holds records of all three precisions (average 4.5 bits per expert; layer 0 experts 0..3 have 2 bits, 4..7 have 4, layer 1 experts 0..3 have 8, 4..7 have 4). `usage_<pattern>`: the uniform 8-bit model of the router pattern is run on 256 calibration tokens (PRNG stream `(seed, "usage")`, not the tokens of a measurement), the picks of every expert are counted per layer (as `a` or `bb`), the experts of a layer are ranked by picks, most first, a tie going to the lower expert number; the first `N/4` = 2 get 8 bits, the last 2 get 2 bits, the other 4 get 4 bits (average 4.5). Header word 0 = `sh1 | pc << 5` with `pc` = 0, 1, 2 for 2, 4, 8 bits; `expert_forward` reads the precision from it.
- **Slow-memory image of a tile.** The four records packed back to back from word 0 (record `n` at the sum of the lengths of the records before it: for `mixed` 0, 66, 196, 454), zero fill up to the index table at 0x0FFC + n (the `pc` of record `n`), and in tile 0 the embedding table at 0x1000. Image lengths are fixed: tile 0 0x1100 words, tiles 1 to 3 0x1000 words (the index table is the end), dense, one byte per line.
- **Data files** (`chip/examples/moe_tile/data/`, `gen --seed 1`; `<a>` = `b2`, `b4`, `b8`, `mixed`, `<p>` = `uniform`, `skewed`, `<pf>` = 0, 1 for the host input `pf_en`): `slow_<a>_t<t>.hex` (depends on the allocation only), `router_<p>.hex`, `tokens.hex`, `expect_<a>_<p>.hex` (independent of `pf_en`), `layers_<a>_<p>.json`, `cache_<a>_<p>_pf<pf>.json` (counters per tile and totals, with `words_read`), `trace_<a>_<p>_pf<pf>.json` (control-die messages and per-tile ordered traces), `tables.json`, `rom_*.hex`, `meta.json` (tokens, per allocation: precisions, tile precisions, index words, record offsets, shifts, usage histograms; the `usage_<p>` grids). The files for `usage_<p>` are not generated; `mixed-report` measures them.
- **Mixed measurement.** `moe_model.py mixed-report` writes `chip/examples/moe_tile/model/MIXED_RESULTS.md`: words read per token, hit rate and average precision for `b2`, `b4`, `b8`, `mixed`, `usage_<pattern>`, over seeds 1..8, 256 tokens, `lru`, 2 slots, with and without prefetch, with the same noise rule as `POLICY_RESULTS.md`.
- **Calibration (4.7).** One fixed set of 128 vectors of 16 int8 (mean 0, standard deviation 32, PRNG stream `calib`) serves every expert and precision. `sh1` is the smallest shift 0..31 for which fewer than 2 % of the 8 x 128 outputs `RS(acc, sh)` fall outside int8; `sh2` the same on the 16 x 128 outputs of W2 applied to `LUT(silu, SAT8(RS(acc, sh1)))` of that expert.
- **Generated weights, embeddings, router.** Integer weights of `b` bits have a standard deviation of `2^(b-3)` (2 bits: 0.5, so about 68 % are 0), clamped to the `b`-bit range; embeddings and router weights have a standard deviation of 32 (int8). The embedding table has a mean of 32 (a tuning choice, so that the skewed router has a common direction to act on; it is the same table for both router patterns). `uniform`: router rows with exactly zero sum. `skewed`: the same rows, and the two hot experts of each layer (PRNG shuffle) get 22 added to every weight of their row. Routing depends only on the token id, because the vocabulary has 16 entries: a layer's usage histogram is a function of 16 vectors.
- **Table rounding.** `R(x)` is computed in binary floating point from `math.exp` and `math.sqrt`; a test checks that no table entry lies within 1e-6 of a rounding boundary, so another libm gives the same tables.
- **Replacement policies (4.4, decision B).** `Model.run(..., policy=)`, `CacheSim`, `simulate*` and `report --policy` take `lru` (default; the committed data is `lru`), `lfu`, `lfu_age`, `perlayer`. Choices where 4.4 leaves room: the counter of an ACT is incremented when the ACT arrives, before the lookup (so before a victim is chosen; the incoming record is never its own victim); the layer of record `n` in a tile is `n // (N/T)` and `perlayer` picks the victim among the slots `s` with `s*L/S` equal to that layer, the lowest-numbered invalid one first, else the least recently used of them; `lfu` and `lfu_age` differ only once a counter reaches 255 (at 256 tokens they did not differ in any measured cell). The measurement over seeds 1..8 and the rule that separates a real difference from noise are in `chip/examples/moe_tile/model/POLICY_RESULTS.md` (`moe_model.py policy-report`).

## 3. Compute unit

### 3.1 Operations and where they run

Frequency is operations per token and layer in the tiny model; "real" is the order of magnitude for a real model with hidden size H, expert hidden size F, k picked experts, one token.

| operation | tiny model | real model | decision |
|---|---|---|---|
| matrix-vector product, low-precision weights (MAC) | 2 x 256 MAC per expert, K experts per layer | about 99.9 % of all MACs | dedicated bit-serial array (3.2) |
| dot product, int8 x int8 | 1 per layer (sum of squares) | one per cached key per head for attention | dedicated, one 8 x 10 multiplier, 1 element per cycle |
| weighted sum / scale (vector x scalar) | 3 per layer | attention values, normalization, gate weighting | dedicated, same multiplier |
| vector add (residual, sum of experts) | 2 per layer | 2 to 3 per layer | dedicated, 1 element per cycle |
| activation function and exponential | 8 table lookups per expert, 0 exponentials in the tiny model | one per hidden element; one exponential per attention score | dedicated ROM tables, 64 entries each (indexing in 3.4) |
| normalization: sum of squares | 1 DOT per layer | 2 per layer | the dot-product operation |
| normalization: reciprocal square root | 1 scalar per layer | 2 scalars per layer | too rare for a divider or iterator: a 64-entry table plus a shift (4.5) |
| top-k selection | 1 per layer over N = 8 values | 1 per layer over N up to a few hundred | control die, 8 values: a few comparators and a sequencer. In a real die with large N it moves to software on a controller (once per layer, against millions of MACs) |
| table row lookup (embedding) | 1 per token | 1 per token | not a compute operation: the slow-memory loader reads a row (4.9) |
| cache lookup, eviction, command sequencing | per message | per message | software on the tile controller (5): per message, not per MAC |

### 3.2 Configurable precision (bit-serial)

Weights are signed two's complement integers of `b` bits, `b` in {2, 4, 8}: `w = -2^(b-1) w_{b-1} + sum_{j<b-1} 2^j w_j`. Memory holds weights as bit-plane words: one word is 8 bits, bit `lane` of the word is bit `j` of the weight of lane `lane` for one (row, group). A cycle reads one word, adds the activations `x[g*8+lane]` of the lanes whose bit is set (AND gates, adder tree of 8), shifts the sum by `j` and adds it to the accumulator (subtracts it for `j = b-1`). There is no weight multiplier. A matrix-vector product of R rows and G groups takes `R*G*b` cycles plus a fixed overhead per row: the cycles per weight are proportional to `b` and the hardware is the same for 2, 4 and 8 bits.

Word address of (row `r`, group `g`, plane `j`) is `base + (r*G + g)*b + j`. Plane `j = 0` is the least significant bit.

Weight word layout of one expert record (identical in the slow memory and in a fast-memory slot), `2 + 32*b` words of 8 bits:

| words | content |
|---|---|
| 0 | `[4:0]` `sh1`: requantization shift of W1; `[6:5]` precision code `pc` of this record (0: 2 bits, 1: 4 bits, 2: 8 bits; 3 reserved); `[7]` 0. *Decision of 2026-11-26 (A): the precision belongs to the record, not to the tile; the record length is `2 + 32*b` with `b` from `pc`.* |
| 1 | `sh2`: requantization shift of W2 |
| 2 .. 2+16b-1 | W1, R = 8 rows, G = 2 groups, `(r*2+g)*b + j` |
| 2+16b .. 2+32b-1 | W2, R = 16 rows, G = 1 group, `r*b + j` |

Record length: 66 words (2 bits), 130 (4 bits), 258 (8 bits). A fast-memory slot always has 258 words (the 8-bit size). **Consequence, stated as a limit of the demonstrator:** at 2 and 4 bits a slot is only partly used, so the number of cached experts does not grow when the precision falls; what falls is the number of bits read from the slow memory per miss. A packed slot allocator is an obvious next step and is not done.

### 3.3 Number formats (fixed)

All integers are two's complement and exact (no floating point anywhere in the hardware or in the golden model).

- Activations and vector elements: `int8`, [-128, 127]. Orientation only: real value = q / 16.
- Accumulator `ACC`: `ACC_W = 15 + clog2(max(2*VL, 256) + 1)` bits signed, which is **24 for every vector length `VL` up to 255** (so 24 in the tile, where `VL` = 16, and in the unit at P = 8 to 128 with `VL` up to 128; 25 from `VL` = 256). Largest magnitude: 16 elements x 128 x 128 = 2^18 (matrix-vector, dot); 256 elements x 2^14 = 2^22 (a dot of up to 256 elements, by accumulating several DOT operations): no overflow, no saturation inside the accumulator. Why the formula: one product is at most 2^14 (-128 x -128); a sum of `C` of them needs `15 + clog2(C + 1)` bits (it is below `2^(ACC_W-1)`); `C` = 256 is the longest DOT chain of the model, and `2*VL` leaves room for a MATVEC row of `VL` products (below `2^(ACC_W-2)`) plus the rounding constant `2^(sh-1)` (at most `2^(ACC_W-2)`: it is 0 for `sh >= ACC_W`). The golden model's `acc_width(vl)` is this formula.
- `RS(v, s)` = round half up, then arithmetic shift: `RS(v, 0) = v`, `RS(v, s) = (v + 2^(s-1)) >> s` with `>>` the arithmetic (floor) shift.
- `SAT8(v)` = `min(127, max(-128, v))`.
- Requantization of an accumulator `a` with shift `sh`: `SAT8(RS(a, sh))`.
- Scalar operand `s` of SCALE: signed 10 bits, [-512, 511].

Operation definitions (vector length `len` is 1 to 16; index `i` runs over `0 .. len-1`; `A`, `B`, `Dst` are vector registers):

| op | result |
|---|---|
| MATVEC(R, G, b, base, sh, A -> Dst) | for each row `r`: `acc = sum over g, lane, with j-planes as in 3.2 of w[r][g*8+lane] * A[g*8+lane]`; `Dst[r] = SAT8(RS(acc, sh))` |
| DOT(A, B, len, keep) | `ACC = (keep ? ACC : 0) + sum_i A[i]*B[i]` |
| SCALE(A, s, sh, len -> Dst) | `Dst[i] = SAT8(RS(A[i]*s, sh))` |
| VADD(A, B, len -> Dst) | `Dst[i] = SAT8(A[i] + B[i])` |
| LUT(sel, A, len -> Dst) | `Dst[i] = T_sel[idx(A[i])]`, tables and `idx` in 3.4 |

### 3.4 Tables (fixed)

Three tables of 64 entries, generated by the golden model and committed as a Verilog ROM; a test checks that regenerating gives the same file. `R(x) = floor(x + 0.5)`. Input `a` is an int8.

| sel | name | `idx` | entry `i` |
|---|---|---|---|
| 0 | SILU | `(a >> 2) + 32` (arithmetic shift), 0..63 | `clamp8(R(16 * silu(v)))`, `v = (i-32)/4`, `silu(v) = v/(1+exp(-v))` |
| 1 | EXP | `(a >> 2) + 32` | `R(127 * exp(min(0, v)))`, `v = (i-32)/4` (softmax after subtracting the maximum: inputs are <= 0) |
| 2 | RSQ | `a & 63` (the input is a value 0..63) | `min(255, R(256 / sqrt(max(i,1))))`, read by the consumer as an unsigned byte 0..255 |

### 3.5 Interface and vector registers

`NV` vector registers of `VL` x int8 (NV = 4 in the tile, 8 in the control die; register index field 3 bits; `VL` = 16 in both). The unit has a command port, a vector read and write port, a scalar port (`ACC` out, scalar operand `s` in), a weight-memory read port (address out, `P`-bit data in, combinational read, i.e. data is valid in the same cycle as the address) and `busy`. Port list, command encoding and cycle counts per operation: 3.6.

**Parameters of the width (the unit is modular, the tile uses the defaults).** The RTL `moe_unit` has four parameters; at the defaults the unit is bit-exact and port-identical to the one of the tile.

| parameter | default | meaning and rule |
|---|---|---|
| `NV` | 4 | vector registers, 1 to 8 |
| `P` | 8 | lanes of the adder tree = bits of a weight word. A power of 2, 2 or more; verified at 8, 16, 32 and 128 |
| `VL` | 16 | elements of a vector register (a power of 2 is not required); verified at 16, 32, 48, 64, 128 and 256 |
| `WA` | 10 | bits of the weight-memory word address. Rule: one MATVEC reads `R*G*b` words from `base`, so choose `WA >= clog2(base + R*G*b)` for the biggest weight set; the default 10 holds 1024 words, as many as the tile has (the counter wraps at `2^WA`). Only `WA` = 10 is simulated |

Derived: `G = ceil(VL / P)` groups per row, `EW = clog2(VL)` bits of an element index, `GW = clog2(G)` bits of the group count (1 if `G` = 1), `ACC_W` as in 3.3. The weight layout does not change: the word of (row `r`, group `g`, plane `j`) is word `base + (r*G + g)*b + j`, bit `lane` of it is bit `j` of `W[r][g*P + lane]` (golden model: `pack_matrix(..., lanes=P)`). **What changes if `P > VL`:** `G` is 1 and only the first `VL` lanes carry an activation (the others read 0, so their weight bits are ignored; the memory still delivers `P` bits per word and the packed words of the other lanes should be 0); the unit then does not get faster, the extra lanes only cost area. **What does not scale:** the DOT and SCALE multiplier stays one 8 x 10 and the elementwise ops stay one element per cycle, so only MATVEC speeds up with `P`; the vector registers are `NV*VL*8` flip-flops, which grow with `VL` and not with `P`; `cmd_n` and `vw_idx`/`vr_idx` grow with `EW` and an operation has at most `2^EW` elements (`R` rows for MATVEC).

### 3.6 Compute unit port list, encoding and cycles

Recorded from the RTL `chip/examples/moe_unit/rtl/moe_unit.v` (module `moe_unit`, parameters `NV` 1 to 8, default 4, and `P`, `VL`, `WA` of 3.5; project and README: `chip/examples/moe_unit/`). One clock `clk`, synchronous active-low reset `rst_n`, Verilog-2001, no latch. The tables below give the widths **as functions of the parameters** and, in brackets, their value at the defaults of the tile (`P` = 8, `VL` = 16, `WA` = 10: `EW` = 4, `GW` = 1, `ACC_W` = 24); the ports are the same at the defaults as before the parameters existed. The scalar operand `s` of SCALE is a field of the command (`cmd_imm`), not a port of its own.

**Ports.**

| group | name | dir, width | meaning |
|---|---|---|---|
| | `clk`, `rst_n` | in | reset clears `busy` and `ACC` and abandons the operation (below) |
| command | `cmd_valid` | in | a command is **taken at the clock edge where `cmd_valid = 1` and `busy = 0`** |
| | `cmd_op` | in, 3 | operation, table below; 5 to 7 are reserved and never taken |
| | `cmd_a`, `cmd_b`, `cmd_d` | in, 3 each | register of operand A (MATVEC: the activations), of operand B (DOT, VADD), of the destination |
| | `cmd_n` | in, `EW` (4) | MATVEC: `R - 1`; every other op: `len - 1` |
| | `cmd_sh` | in, 5 | MATVEC, SCALE: requantization shift 0 to 31 (`ACC_W` to 31 give 0, which is also what 3.3 gives: 24 to 31 at `ACC_W` = 24) |
| | `cmd_imm` | in, `max(WA, 10)` (10) | MATVEC: base word address (`WA` bits); SCALE: `s`, signed 10 bits (bits 9:0); LUT: `sel` in bits 1:0 |
| | `cmd_prec` | in, 2 | MATVEC: 0: 2 bits, 1: 4 bits, 2 or 3: 8 bits (the encoding of `prec` in 9) |
| | `cmd_g` | in, `GW` (1) | MATVEC: `G - 1`, `G` = 1 to `ceil(VL/P)` groups (0: G = 1, 1: G = 2 in the tile) |
| | `cmd_keep` | in | DOT: `keep` |
| | `busy` | out | high from the cycle after the command is taken until the result is in the registers and `ACC` |
| vector | `vw_en`, `vw_reg[2:0]`, `vw_idx[EW-1:0]`, `vw_data[7:0]` | in | write one byte (element `vw_idx` of register `vw_reg`) at the clock edge |
| | `vr_reg[2:0]`, `vr_idx[EW-1:0]` | in | read address |
| | `vr_data[7:0]` | out | the byte, combinational (no clock needed) |
| scalar | `acc[ACC_W-1:0]` | out | `ACC`, two's complement; the port is **declared unsigned** (a `signed` port or wire in the synthesized netlist is a syntax error for OpenSTA), so a reader that wants the signed value uses `$signed(acc)` (Verilog) or sign-extends from bit `ACC_W-1`; see the rules |
| weight memory | `wm_addr[WA-1:0]` | out | word address of this cycle (it is a register output) |
| | `wm_data[P-1:0]` | in | the word at `wm_addr`, **in the same cycle** (combinational read); bit `lane` is the weight bit of lane `lane` |

**Command encoding.** The fields not listed for an op are ignored. All `len` are 1 to `VL`, so `cmd_n` is 0 to `VL - 1` (0 to 15 in the tile); a `cmd_n` at or above `VL` (when `VL` is not a power of 2) is not defined.

| `cmd_op` | op | fields | semantics |
|---|---|---|---|
| 0 | MATVEC | `a`, `d`, `n = R-1`, `sh`, `imm = base`, `prec`, `g` | 3.2 and 3.3: rows `0..R-1` of `d`; the weight word of (row `r`, group `g`, plane `j`) is read from `base + (r*G + g)*b + j` (modulo `2^WA`, 1024 by default); `a` holds the activations, `d` must differ from `a` |
| 1 | DOT | `a`, `b`, `n = len-1`, `keep` | `ACC = (keep ? ACC : 0) + sum A[i]*B[i]` |
| 2 | SCALE | `a`, `d`, `n = len-1`, `sh`, `imm = s` | `Dst[i] = SAT8(RS(A[i]*s, sh))`; `d` may equal `a` |
| 3 | VADD | `a`, `b`, `d`, `n = len-1` | `Dst[i] = SAT8(A[i] + B[i])`; `d` may equal `a` or `b` |
| 4 | LUT | `a`, `d`, `n = len-1`, `imm[1:0] = sel` | `Dst[i] = T_sel[idx(A[i])]`; `d` may equal `a`; `sel = 3` reads the RSQ table |

Elements `len..VL-1` of the destination (rows `R..VL-1` for MATVEC) are not written. The registers `a`, `b` are never written.

**Cycles.** `busy` is high for exactly this many cycles after the command is taken; the next command can be taken in the cycle after `busy` falls, so command to command is this number plus 1 (the cycle in which `busy` is low and `cmd_valid` is high).

| op | busy cycles | why |
|---|---|---|
| MATVEC | `R*G*b + 1`, `G = cmd_g + 1` | one weight word per cycle, plus one cycle that writes the last row (the row before is written while the next row accumulates); a row takes `G*b` cycles, so **the cycles per row fall with `P`: `G = ceil(VL/P)`** (`VL` = 16: `G` = 2 at `P` = 8, 1 from `P` = 16 on; `VL` = 128: `G` = 16 at `P` = 8, 1 at `P` = 128); 33 for R = 8, G = 2, b = 2 up to 257 for R = 16, G = 2, b = 8 |
| DOT | `len` | one element per cycle, `ACC` is final when `busy` falls |
| SCALE | `len + 1` | one element per cycle, one cycle to write the last element |
| VADD | `len` | one element per cycle |
| LUT | `len` | one element per cycle |

Cycles as a function of `P` (MATVEC only; the other four ops do not depend on `P`): busy = `R*ceil(VL/P)*b + 1` when the command uses all groups of the vector, for example `R` = 16, `VL` = 16, `b` = 8: 257 at `P` = 8 (`G` = 2), 129 at `P` = 16 and every larger `P` (the extra lanes do not help once `G` = 1, the case `P > VL`). A shorter vector is a smaller `cmd_g`; in the last group of a vector whose `VL` is not a multiple of `P` the lanes past `VL` read 0.

Real shapes of the tiny model: W1 (R = 8, G = 2): 33, 65, 129 cycles at 2, 4, 8 bits; W2 (R = 16, G = 1): 33, 65, 129. An expert (MATVEC, LUT of 8 elements, MATVEC) takes 33 + 8 + 33 = 74 (2 bits), 138 (4 bits) and 266 (8 bits) busy cycles, 77, 141 and 269 with the three command cycles.

**Rules.**

- **Command port.** A command presented while `busy = 1` is not taken at that edge and is not remembered: the outside either keeps `cmd_valid` high and the command is taken in the first cycle `busy` is low (back to back, no idle cycle), or drops it. All fields are latched at the taking edge; the outside need not hold them. A reserved `cmd_op` is ignored (`busy` stays low). Between taking edge and the first data cycle there is no wait: the first data cycle is the cycle after the taking edge.
- **Vector port.** Use it only while `busy = 0`. A write while `busy = 1` is ignored (the port goes to the internal write); the read port is the internal read path of operand B while busy, so `vr_data` means nothing while `busy = 1`. A write may happen in the same cycle `cmd_valid` is high and `busy` is low: the command sees the written byte. Registers `NV..7` read as 0 and ignore writes. The registers have no reset: the outside writes a register before it reads it (and before a command reads it).
- **`ACC`.** One accumulator serves MATVEC, SCALE and DOT, so MATVEC and SCALE overwrite `ACC` (it then holds an internal sum); VADD and LUT leave it alone. `acc` is meaningful when `busy = 0` after a DOT, and `keep` chains DOT operations only (any other MATVEC or SCALE between two DOTs ends the chain). A reset sets `ACC` to 0.
- **Weight memory.** `wm_addr` starts at `base` in the cycle after the command is taken and increments by 1 each MATVEC data cycle (`WA` bits, wraps at `2^WA`; 10 and 1024 by default); `wm_data` is used in the same cycle. It also shows `s` or `sel` during SCALE or LUT (the same register): the memory ignores it.
- **Reset.** `rst_n = 0` at a clock edge clears `busy`, `ACC` and the control and address state (`wm_addr` is 0 afterwards) and ends the operation: the destination of the interrupted op holds an undefined mix of old and new bytes (a byte write that happens at the reset edge itself still completes), nothing is written afterwards, and the next command works. The first command after a reset works on a unit whose vector registers were never written (only its operand must be): the vector registers have no reset and the command latches are loaded at the taking edge, and no unknown (X) from them reaches `wm_addr`, `busy` or a result, in the RTL or in the synthesized netlist of either PDK (README of `chip/examples/moe_unit/`, "Reset and unknowns"). A register that was never written reads as unknown, and a command that reads it gives an unknown result.
- **Not defined, not tested:** MATVEC with `d = a` (rows are written while later rows still read the activations); a register index of 0 to 7 that is at or above `NV` as a source (it reads as 0).

Verification and the measured area are in the README of `chip/examples/moe_unit/`.

## 4. Control die and dataflow

### 4.1 What it does

Per token: ask tile 0 for the embedding row, then for each layer: RMS normalization, router, top-K, gate, dispatch of the normalized vector to the K tiles that own the picked experts, prefetch requests for the next layer, collection of the K results, gate weighting, sum, residual add. After the last layer the vector is the output of the token. It contains one compute unit (NV = 8) used for every vector operation, the router weights, the top-K and gate logic, one link engine per tile and a sequencer. It is a fixed state machine, not a processor: its program never changes for a given model shape; weights change by writing the router memory.

### 4.2 Layer algorithm (fixed; the golden model implements exactly this order)

Let `x` be the int8 residual vector (16).

1. `ss = DOT(x, x, 16)` (ACC), `ms = ss >> 4` (unsigned, <= 16384; `ms = max(ms, 1)`).
2. Normalization factor (4.5): `n = bitlength(ms)`, `q = max(0, (n - 5) >> 1)`, `m6 = ms >> (2*q)` (0..63; `n <= 6` gives `q = 0`; for `n >= 7`, `m6` is 16..63), `r = RSQ[m6]` (an unsigned byte, via LUT sel 2).
3. `xn = SCALE(x, r, 3 + q)`, so `xn[i] = SAT8(RS(x[i]*r, 3+q))`. (Calculation: `r ~ 256/sqrt(m6)`, and `/8` gives `32/sqrt(m6)`, then `/2^q` restores the scale: the normalized vector has an RMS of about 32, i.e. 2.0 in real value.)
4. `logits = MATVEC(router[l], R=8, G=2, b=8, sh=9, xn)`, int8. Shift 9: calculation in 4.7.
5. Top-2: `a` = index of the largest logit (lowest index wins a tie), `bb` = index of the largest of the other seven (lowest index wins a tie). `dlt = logit[a] - logit[bb]` (0..255).
6. Gate: `i = min(dlt, 31)`, `ga = SIG[i]`, `gb = 256 - ga`. `SIG[i] = R(256 / (1 + exp(-i/4)))`, i = 0..31, committed as a table. (Softmax over two values is `sigmoid(difference)`: `ga` is the weight of `a`, `ga` + `gb` = 256 exactly.)
7. Dispatch: send ACT(l, a, xn) to tile `a mod 4` and ACT(l, bb, xn) to tile `bb mod 4`, in this order, `a` first.
8. Prefetch (4.4).
9. Collect `ya`, `yb` (int8 x 16 each; the tile replies in the order it received).
10. `ta = SCALE(ya, ga, 8)`, `tb = SCALE(yb, gb, 8)`, `o = VADD(ta, tb)`, `x = VADD(x, o)`.

Token: `x = embed[token]`, layers 0 and 1 in order, output `x`.

### 4.3 Expert placement

Expert `e` of layer `l` lives in tile `e mod 4`, local record index `n = l*2 + (e >> 2)` (0..3). The slow memory of tile `t` (word addresses, 24 bit): the four records `n = 0..3` packed one after the other from word 0, record `n` starting at the sum of the lengths `2 + 32*b_i` of the records `i < n` (each record has its own `b_n`, see below); an **index table** of four words at word addresses `0x0FFC + n`, word `n` = precision code `pc` of record `n` (0, 1 or 2); the embedding table in tile 0 only, at word address `0x1000`, row `v` at `0x1000 + 16*v` (16 words, one int8 per word; it does not depend on `b`). The largest possible extent of the records, 4 x 258 words = `0x408`, ends below the index table.

*Decision of 2026-11-26 (A), precision per expert record.* Each record carries its own precision (header word 0, 3.2), so sensitive experts can have 8 bits and rarely used ones 2. The tile finds a record of variable length through the index table, which it reads once at CONFIG (4 words, `25 + 32 = 57` cycles on the serial interface, kept in firmware registers as the four start offsets and the four `pc`); a miss then reads exactly `2 + 32*b_n` words. The control die does not know any precision. Cost, stated: 57 cycles and 4 words per CONFIG, a few more instructions per CONFIG (offsets are sums of at most three table values; there is no multiplier) and per miss (offset and length by table lookup); the fast-memory slot stays 258 words (3.2), so a record of 2 or 4 bits still uses only part of its slot. Uniform precision is the special case of an index table with four equal codes.

### 4.4 Cache policy and prefetch (fixed)

Each tile has 2 slots, each with a valid bit and a tag `n` (local record index). Messages are processed in arrival order, one at a time.

- ACT(l, e): `n = l*2 + (e>>2)`. Hit (a valid slot has tag `n`): that slot becomes most recently used; no load. Miss: the victim is the lowest-numbered invalid slot, else the least recently used valid slot; the record is loaded into the victim, the tag is set, the victim becomes most recently used. Then compute.
- PREFETCH(l, e): the same lookup and load, no compute, no reply. A prefetch of a resident record only marks it most recently used.
- Least recently used with two slots: one bit `mru` (the slot used last).
- CONFIG(0): reads the four index words from the slow memory (4.3), clears all valid bits, resets `mru` to 0 and the use counters (below). The payload byte is reserved and 0 (2026-11-26, A: the precision is no longer a message field).
- **Replacement policy (decision of 2026-11-26, B).** The victim rule above is policy `lru`, the policy of the tile hardware so far. The golden model's cache simulator takes the policy as a parameter and measures the alternatives (section 11): `lfu` (a use counter per record `n`, 8 bits, saturating at 255, counted at every ACT of that record, whether it hit or missed, never by PREFETCH, kept also while the record is not resident, cleared by CONFIG; victim = the lowest-numbered invalid slot, else the resident record with the lowest counter, a tie going to the least recently used of the tied records; no ageing), `lfu_age` (the same, and when a counter would pass 255 every counter is halved first, rounding down), and `perlayer` (the slots are divided equally among the layers, slot `s` serves layer `s*L/S`; the policy inside a partition is `lru`; needs `S` a multiple of `L`). The tile hardware keeps `lru` unless the measurement shows a policy that differs by more than the spread over seeds; the decision and the firmware cost are recorded in section 11.
- Control die prediction: it remembers, for each layer, the experts picked the last time that layer ran (`last[l]` = `a`, `bb`; empty at start). After step 7 of layer `l`, for the next layer `l' = (l+1) mod L`, for each remembered expert `e` of `l'`, it sends PREFETCH(l', e) to the tile that owns `e`, also when that tile has just been given an ACT (the tile handles its messages in order, so the prefetch runs after the ACT and overlaps the control die's own work of the next layer). Order: `last[l'].a` first, then `last[l'].bb`. The host input `pf_en` (section 9) turns all prefetch off. *Decision of 2026-11-26:* a first version skipped the tiles that had just received an ACT; the golden model showed that then no PREFETCH ever loads (the remembered record is always still resident, see 2.1), so the mechanism could not be tested or measured. Sending to every owner makes prefetch load; its measured cost and gain are reported in section 11. A layer's `last` is updated when its router has decided (step 5 of that layer).
- Counters the golden model reports and the testbench checks: per tile `act_hit`, `act_miss`, `pf_load` (PREFETCH that loaded), `pf_hit`, `evictions` (loads into a valid slot).

### 4.5 Why a table and a shift for the reciprocal square root

It runs once per layer. An iteration (Newton) would need a multiplier sequence and a start value from a table anyway; a division would need a divider. With a 64-entry table the index step is at most 1/16 of the argument at the low end of the normalized range (index 16), which is a relative error of about 3 % in the reciprocal square root, plus under 1 % from rounding the 8-bit entry (entry 64 at index 16: 0.5/64); the normalized vector only needs to be about the right size. This is a demonstration choice and a source of model error the note does not hide; it does not affect bit-exactness because the golden model uses the same table.

### 4.6 Router and gate details

Router weights are int8 (`b = 8` layout of 3.2), 128 words per layer, 256 words in total, written by a configuration port of the control die. The gate for K = 2 is a sigmoid of the logit difference (above). Larger K needs the EXP table, a sum and a reciprocal: not built, listed as a limit.

### 4.7 Calculations for the constants

- Router shift 9: `xn` has an RMS of about 32 (4.2 step 3); router weights drawn with a standard deviation of about 32; a dot of 16 terms has a standard deviation of about `4 * 32 * 32 = 4096 = 2^12`; shifting by 9 gives about 2^3 = 8 per logit: differences of two or three units, `i` mostly below 31, so the sigmoid is not saturated.
- Expert shifts: the generator picks `sh1` and `sh2` per expert from a deterministic calibration (golden model) so that fewer than 2 % of outputs saturate on typical inputs; they are stored in the record header.

## 5. Tile controller (decision)

Candidates, compared for this demonstrator:

| | `rv32i_core` + memory-mapped accelerator | RISC-V custom instructions | small custom sequencer |
|---|---|---|---|
| area | measured: 4918 cells, 63386 um2, 1058 flip-flops (sky130A, `rv32i_core` README); plus a program ROM | the same plus decoder changes | estimate, not measured: a few hundred to about a thousand cells |
| flexibility | any program: cache policy, message types, new operation sequences by recompiling | the same, fewer instructions per operation | a new model shape or policy means new microcode or a new state machine |
| verification effort | core already verified (40 official tests, gate level); new work is the firmware and the accelerator registers | a modified core must be re-verified: decoder, compiler support | new state machine and its own checks, nothing reusable |
| cost per command | about 2 cycles per instruction (CPI 2.06 measured), a few hundred instructions per message | fewer | fewest |
| fit with "stay generic as models change" | best | good | worst |

**Choice (fixed): `rv32i_core` (shared by path, not copied) with a memory-mapped accelerator.** Reasons: the lowest verification effort for the most flexibility; the controller's cycles per message are small against the load of an expert from the slow memory (about 1000 cycles for 4 bits) and the compute (100 to 300 cycles), so a CPI of 2 does not matter. What it costs is stated here and measured in section 11: the core's flip-flops (1058) are a minor part of the tile, the larger part is the fast memory. In the product the controller would be the one in the tile's own area budget; custom instructions or a sequencer would be the next area optimization, not needed for the principle.

Program ROM: the firmware is compiled with the container's `riscv64-unknown-elf-gcc` (as in `rv32i_core/fw`) and turned into a Verilog ROM (combinational, no flip-flops). The firmware uses registers and memory-mapped I/O only; there is no data RAM and no stack (hand-written assembly or C without stack use). The memory map and the register list are **to be recorded** in 6 by the tile author.

## 6. Tile

Recorded from the RTL `chip/examples/moe_tile/rtl/` (top module `moe_tile`), the firmware `chip/examples/moe_tile/fw/moe_tile_fw.S` and the measurements of `chip/examples/moe_tile/measure.py`; project, tapes, bench and mutation list: `chip/examples/moe_tile/` (README). Requirements fixed before the build, all met:

- Ports: `clk`, `rst_n` (synchronous, active low), link receive and transmit (8.1), slow-memory interface (7), three one-cycle event pulses `evt_act_hit`, `evt_act_miss`, `evt_pf_load` (set by the firmware through memory-mapped writes; they exist so that the testbench counts cache events at gate level too).
- Contents: compute unit (NV = 4), `rv32i_core`, program ROM, fast memory (2 slots x 258 words x 8 bits, flip-flops), slow-memory loader, link receive and transmit engines, MMIO.
- Link receive stalls (`ready` low) while the previous message has not been consumed by the firmware: this is the backpressure.
- A tile does not need its own id: what a tile holds is decided by its slow-memory image (tile 0 holds the embedding table; the 4 records of a tile are packed back to back from word 0, each with its own precision, and the index table at `0x0FFC` says which, 4.3). *Decision of 2026-11-26 (A), tile side:* the precision is a property of the record. CONFIG reads the index table and computes where every record starts and how long it is; a miss loads exactly `2 + 32*b_n` words; the unit runs each record at the precision of its header word 0.

### 6.1 Block diagram, in words

`rv32i_core` (shared by path from `chip/examples/rv32i_core/rtl`, 1058 flip-flops, one valid/ready bus) fetches its instructions from a combinational ROM (`moe_tile_rom.v`, 256 words, 154 of them used, generated from the firmware hex by `fw/mkrom.py`) and reaches everything else through memory-mapped registers (`moe_tile.v`). There is no data RAM and no stack: state lives in the core's registers (the two tags, `mru` and the summary of the index table are in registers `s1` to `s4`). Blocks:

- **Receive engine** (`moe_tile_rx.v`): takes a packet byte by byte (a byte moves at the edge where `rx_v` and `rx_r` are 1), keeps byte 0 (type, tag), byte 1 and byte 2 for the firmware, and writes bytes 3 to 18 (the 16 `xn` of an ACT) into vector register 0 of the compute unit, one byte per cycle through the unit's vector port. `l` sets `pending` and deasserts `rx_r`; `rx_r` stays low until the firmware writes POP. The packet length is not checked here.
- **Transmit engine** (`moe_tile_tx.v`): on TX_GO sends a RES (header, layer, expert, 16 bytes of register 2), a ROW (header, token, 16 bytes of register 3) or an ACK (header only). Header tag, layer, expert and token are the received bytes (the receive registers stay valid until POP, so the engine has no copy of them). It reads the registers through the unit's vector read port, so the unit must be idle while it runs (TX_GO and POP wait for this, below). `tx_d`, `tx_v`, `tx_l` do not change until the byte moved.
- **Slow-memory loader** (`moe_tile_sm.v`): one transaction of note 7 per SM_GO: 24 cycles of address (bits 23 to 16 are sent as 0), then `8n` data cycles, sampled at the edge that ends each cycle, then one cycle with `sm_cs_n` high; busy for exactly `25 + 8n` cycles. A completed word is written one cycle later to the fast memory (slot 0 or 1, word `w` at `slot*258 + w`) or to element `w mod 16` of vector register 3 of the unit (an embedding row).
- **Fast memory** (`moe_tile_fmem.v`): 516 words of 8 bits in flip-flops (4128 of them), one write port (the loader), the unit's weight-memory read port (`wm_addr[9:0]`, combinational data, addresses above 515 read 0) and the peek of the first four words of each slot (below).
- **Compute unit** `moe_unit` (NV = 4, section 3.6, by path from `chip/examples/moe_unit/rtl`). Register use by the firmware: 0 activations `xn` (written by the receive engine), 1 the hidden vector (MATVEC W1 writes it, SILU works in place on it), 2 the result `y` (MATVEC W2, sent as RES), 3 the embedding row (written by the loader, sent as ROW).
- **MMIO block** (`moe_tile.v`): address decode, the three event registers, the vector write port shared by the loader (register 3) and the receive engine (register 0; they never run at the same time), and the waits (6.3).

### 6.2 Ports

| name | dir, width | meaning |
|---|---|---|
| `clk`, `rst_n` | in | one clock; synchronous reset, active low: resets the core (restart at address 0), the unit (its busy flag and accumulator, not its address counter: see 6.4), the loader (`sm_cs_n` = 1), the engines and the event registers; the fast memory has no reset |
| `rx_d[7:0]`, `rx_v`, `rx_l` | in | link from the control die (8.1): byte, valid, last byte of the packet |
| `rx_r` | out | ready: 0 while a received message has not been consumed (POP), else 1 |
| `tx_d[7:0]`, `tx_v`, `tx_l` | out | link to the control die; held until the byte moved |
| `tx_r` | in | the control die's ready |
| `sm_cs_n`, `sm_mosi` | out | slow-memory chip select and address (note 7) |
| `sm_miso` | in | slow-memory data |
| `evt_act_hit`, `evt_act_miss`, `evt_pf_load` | out | one-cycle pulses: ACT that hit, ACT that missed, PREFETCH that loaded (a PREFETCH of a resident record raises nothing); they are raised by the firmware (EVT write) after the lookup of the message |

### 6.3 Memory map and MMIO registers

Instruction fetches (`mem_instr` = 1) read the ROM: reset vector 0, 256 words (address bits 9:2 are decoded). Data accesses with `mem_addr[31:28] = 4` go to the MMIO block (address bits 7:2 select the register, bits 27:8 are not decoded: `0x4000_0000` is the base the firmware uses); any other data access reads 0 and its write is lost. All accesses are 32-bit; read values are zero-extended. The bus of the core has no wait state except where a register says "waits" (`mem_ready` low, the core stays in its bus cycle).

| address | name | access | meaning |
|---|---|---|---|
| `0x00` | `RX_HDR` | R | header byte of the pending message, `[7:4]` type (1 ACT, 2 PREFETCH, 3 CONFIG, 5 EMBED), `[3:0]` tag. **Waits until a message is pending**: this is how the firmware sees the `pending` flag |
| `0x04` | `RX_B1` | R | byte 1: layer (ACT, PREFETCH), reserved 0 (CONFIG: not read), token id (EMBED) |
| `0x08` | `RX_B2` | R | byte 2: expert (ACT, PREFETCH); stale for CONFIG and EMBED |
| `0x10` | `POP` | W | the message is consumed: `pending` = 0, `rx_r` rises. **Waits while the transmitter is busy** (the reply is read from the receive registers and the unit) |
| `0x14` | `TX_GO` | W | `[2:0]` type of the reply: 4 RES, 6 ROW, 7 ACK; starts the transmitter. **Waits while the unit is busy** (the last MATVEC must have finished) or the transmitter is busy |
| `0x18` | `CMD` | W | command word of the unit (below), taken at the edge where the unit is not busy. **Waits while the unit is busy**: the command is taken in the first free cycle, back to back |
| `0x1C` | `SM_GO` | W | command word of the loader (below); starts the transaction. **Waits while the loader is busy** |
| `0x20` | `SM_WAIT` | R | reads 0. **Waits while the loader is busy** (the load, and the last word written, are finished) |
| `0x24` | `EVT` | W | bits 0, 1, 2: a one-cycle pulse on `evt_act_hit`, `evt_act_miss`, `evt_pf_load` (the cycle after the write) |
| `0x40 + 16s + 4k` | `PEEK` | R | word `k` (0 to 3) of slot `s` (0 or 1) of the fast memory, zero-extended. After a load of a record: `k` = 0 is header word 0, `sh1 \| pc << 5` (3.2: `[4:0]` the shift, `[6:5]` the precision code, which is also the `cmd_prec` of the unit), `k` = 1 is `sh2`. After the load of the index table by CONFIG (into slot 0): `k` = 0 to 3 are the codes `pc` of the records 0 to 3. Addresses `0x40` to `0x5F`. (Until 2026-11-26, A, the window was `0x40 + 8s + 4k` with `k` = 0, 1.) |

`CMD` word (the unit's `cmd_b` and `cmd_keep` are 0: the firmware uses MATVEC and LUT only; `cmd_prec` as in 3.6): `[2:0]` op, `[5:3]` a, `[8:6]` d, `[12:9]` n, `[17:13]` sh, `[27:18]` imm, `[29:28]` prec (`b / 4`: 0, 1, 2), `[30]` g.

`SM_GO` word: `[15:0]` word address `A` (bits 23 to 16 are sent as 0: the images of the demonstrator are below 64 Ki words), `[24:16]` number of words `n` (1 to 511), `[26:25]` destination: 0 slot 0, 1 slot 1, 2 vector register 3 of the unit (element `w mod 16`).

### 6.4 Firmware

`fw/moe_tile_fw.S`, RV32I, 154 words, no stack and no data section (`fw/build.sh` builds `fw/hex/moe_tile_fw.hex` and the ROM with the container's `riscv64-unknown-elf-gcc`, `-march=rv32i -mabi=ilp32 -nostdlib`; both are committed). Registers: `s0` MMIO base, `s1` and `s2` tag `n` of slot 0 and 1 (-1: invalid), `s3` `mru`, `s4` the **summary of the index table**, `s5` and `s6` the MATVEC command words of W1 and W2 without `sh`, base and precision (constants). `s4` holds one byte per record `n`, at bits `[8n+7:8n]`: bits `[3:0]` `P_n`, the sum of `1 << pc_i` over the records `i < n` (so `P_n` <= 12), and bits `[5:4]` `pc_n`. From it, record `n` starts at word `2n + 64 P_n` (a record of `pc` has `2 + (64 << pc)` words: 66, 130, 258) and is `2 + (64 << pc_n)` words long: shifts and adds only, no multiplier.

Main loop: read `RX_HDR` (waits for a message), `RX_B1`, `RX_B2`; compute `n = layer*2 + (expert >> 2)`; dispatch on the type; every handler ends with POP (waits for the reply to be sent) and a jump back. An unknown type is dropped.

- **Lookup** (ACT and PREFETCH, 4.4): hit if `n` equals a tag; the slot becomes `mru`. Miss: victim = slot 0 if invalid, else slot 1 if invalid, else the slot that is not `mru`; the tag is set, the victim becomes `mru`, and SM_GO starts the load of exactly the record `n`: address and length from `s4` as above (15 instructions), into the victim slot.
- **ACT**: lookup; EVT (1 on a hit, 2 on a miss); SM_WAIT (the load is finished); read header words 0 and 1 of the slot with PEEK: `sh1 = word0 & 31`, `pc = (word0 >> 5) & 3` (the precision of the record that is in the slot now, whatever the slot held before), `sh2 = word1`; CMD MATVEC W1 (register 0 to 1, R = 8, G = 2, base `slot*258 + 2`, `sh1`, `prec = pc`); CMD LUT SILU (register 1, in place, 8 elements); CMD MATVEC W2 (register 1 to 2, R = 16, G = 1, base `slot*258 + 2 + (32 << pc)`, `sh2`, `prec = pc`); TX_GO 4 (waits for W2); POP.
- **PREFETCH**: lookup; on a miss EVT 4 and SM_WAIT (the next message must not see a half-loaded slot); POP. No reply. A resident record is only marked most recently used.
- **CONFIG** (the payload byte is reserved and ignored): SM_GO of 4 words from `0x0FFC` into slot 0 (words 0 to 3, which CONFIG empties anyway); both tags -1, `mru` 0; SM_WAIT; four PEEK reads give `pc_0 .. pc_3`; `s4` is built from them with three additions (`P_1 = 1 << pc_0`, `P_2 = P_1 + (1 << pc_1)`, `P_3 = P_2 + (1 << pc_2)`); TX_GO 7 (ACK); POP. The index is read at every CONFIG and nothing is kept from the previous one.
- **EMBED**: SM_GO of the 16 words at `0x1000 + 16 token` into vector register 3; SM_WAIT; TX_GO 6 (ROW); POP. The cache is not used. A tile whose image has no table reads zeros.

At reset the firmware initializes its registers (`s4` = 0: no index yet) and then sends ten LUT commands to the unit (register 3, one element, `imm` = 0). Reason, found at gate level on gf180mcuD: the unit's MATVEC address counter has no reset; in the synthesized netlist its next-state logic does not mask the carry of the incrementer while a command loads it, so a counter that starts unknown stays unknown in bits 2 to 9 through the first MATVEC and the first RES comes back as X (in RTL the load of the command hides this). Ten commands (one bit more known per command in the worst case; the counter has 10 bits) make it known. This costs about 75 cycles after reset (the first CONFIG answers in 241 cycles instead of 167); a message that arrives meanwhile waits pending. The unit is shared and unchanged; resetting its address counter there would make the commands unnecessary.

Instructions executed per message (RV32I, counted with an interpreter of the committed hex, `fw/count_insns.py`: from the read of `RX_HDR` to the next one, the whole handling including POP; the same for every precision):

| message | before A (precision from CONFIG) | now (precision per record) | difference |
|---|---|---|---|
| ACT hit | 46 | 54 | +8 |
| ACT miss (an eviction costs one more instruction) | 65 | 77 | +12 |
| PREFETCH that loads | 41 | 45 | +4 |
| PREFETCH of a resident record | 21 | 21 | 0 |
| CONFIG | 33 | 48 | +15 |
| EMBED | 27 | 27 | 0 |

The cost of A in the firmware is these instructions (the core executes about 2.06 cycles per instruction); in the slow memory it is 4 words and 57 cycles per CONFIG (4.3). An ACT pays for decoding the header of the slot (the precision is read per ACT instead of kept per tile), a miss for the lookup of address and length in `s4`, CONFIG for building `s4`.

### 6.5 Cycles per message (measured, RTL simulation, link without gaps and backpressure)

`chip/examples/moe_tile/measure.py` runs the tile bench with `+stat=1` on the real-model tapes (tiles 0 and 1, the allocations b2, b4, b8, in which every record has that precision, and mixed, where the messages that load are sorted by the length of the record; both routing patterns, prefetch on and off; n = number of messages of that class) and on the directed tapes for CONFIG. **reply** = cycles from the cycle in which the first byte of the message is accepted to the cycle in which the last byte of its reply is accepted, both cycles counted (so a message of `r` bytes with a reply of `t` bytes spends at least `r + t` of them on the link). **occupancy** = cycles from the first byte of the message to the first byte of the next message when the sender has it ready (receiver busy time; the only measure of a PREFETCH, which has no reply). The gate-level netlist gives the same numbers (same clock, zero-delay simulation).

| message | bits | n | reply cycles | occupancy | load `25 + 8n` | unit busy | rx + tx bytes | firmware etc. |
|---|---|---|---|---|---|---|---|---|
| CONFIG (index read) | any | 1 each | 152 | 156 | 57 | 0 | 3 | 92 |
| EMBED | 2 | 30 | 225 | 226 | 153 | 0 | 20 | 52 |
| EMBED | 4 | 28 | 225 | 226 | 153 | 0 | 20 | 52 |
| EMBED | 8 | 30 | 225 | 226 | 153 | 0 | 20 | 52 |
| ACT hit | 2 | 46 | 205..207 | 206..208 | 0 | 74 | 38 | 93 |
| ACT hit | 4 | 41 | 269..271 | 270..272 | 0 | 138 | 38 | 93 |
| ACT hit | 8 | 36 | 397..399 | 398..400 | 0 | 266 | 38 | 93 |
| ACT miss | 2 | 32 | 788..792 | 789..793 | 553 | 74 | 38 | 125 |
| ACT miss | 4 | 44 | 1364..1368 | 1365..1369 | 1065 | 138 | 38 | 125 |
| ACT miss | 8 | 30 | 2516..2520 | 2517..2521 | 2089 | 266 | 38 | 125 |
| PREFETCH, resident | 2, 4, 8 | 31, 30, 25 | - | 44..46 | 0 | 0 | 3 | 41 |
| PREFETCH, loads | 2 | 2 | - | 639..641 | 553 | 0 | 3 | 84 |
| PREFETCH, loads | 4 | 6 | - | 1151..1153 | 1065 | 0 | 3 | 85 |
| PREFETCH, loads | 8 | 4 | - | 2175 | 2089 | 0 | 3 | 83 |

"Bits" is the precision of the record that is loaded or that computes (a hit on a record of the mixed allocation is not in the table: the tape line does not say which precision the resident record has; it takes the cycles of that precision). "Unit busy" is the sum of the busy cycles of the three commands (74, 138, 266: section 3.6); "firmware etc." is what is left: reply (or occupancy minus the receive bytes for a PREFETCH) minus the link bytes, the load and the unit's busy cycles. It contains the firmware's instructions that run while nothing else does (header read, lookup, building the command words: CPI of the core 2.06 at 2 cycles per instruction, 3 for a load or store), the three command cycles of the unit and the cycles of the MMIO waits. A miss costs 32 more cycles of firmware (the load command) than a hit; the cost of a miss is the load: 553, 1065 or 2089 cycles. A hit at 8 bits takes 399 cycles, of which 266 are the unit's. The link is not the bottleneck: 19 + 19 cycles of an ACT against 205 to 399.

What decision A (precision per record) costs, against the measurement of the same tiles with the precision from CONFIG (the previous version of this table): ACT hit +16 cycles at every precision (189..191, 253..255, 381..383 before; 8 % at 2 bits, 4 % at 8 bits), ACT miss +24 (764..768, 1340..1344, 2492..2496 before), a PREFETCH that loads +8, a resident PREFETCH and an EMBED +0, and a CONFIG 152 cycles instead of 67 (+85: 57 for the index read, the rest firmware). The slow-memory words per run are the golden `words_read` (4 per CONFIG more than before, and the records of 2 and 4 bits are read at their own length).

### 6.6 Limits and choices

- No message is received while the previous one is not completely handled (POP comes after the reply): the receive of the next message and the send of the previous reply do not overlap, and a PREFETCH holds the receiver until its load is finished. This is the backpressure of the note, and it costs 19 cycles per message at most.
- The cache is the one of 4.4 only for 2 slots and 258-word slots (3.2): a record of 2 or 4 bits uses a part of its slot.
- The loader sends address bits 23 to 16 as 0 and cannot address images above 64 Ki words; a transaction is at most 511 words.
- The index table is read at CONFIG only. An ACT or a PREFETCH before the first CONFIG finds an empty summary (every record taken as 2 bits at word 0): the control die sends CONFIG first. An index word above 2 (the reserved code 3) is not defined; the image of the demonstrator never has one.
- The receive engine writes the payload into register 0 whatever the packet type (an ACT is the only one with more than 3 bytes) and does not check the length; a sender that violates the protocol of 8.2 is not handled.
- State without a reset that a netlist simulation sees as X: the fast memory, the vector registers and the unwritten registers of the core are written before they are read; the unit's address counter is made known by the ten start-up commands (6.4). A gate-level run of 27000 cycles ends with X in exactly the registers of the core that the firmware never writes and in the 8 hidden-vector elements that no command reads.
- `trap` of the core is not brought out: a trapped core would show as a tile that does not answer. The firmware has no illegal instruction, no misaligned access and no `ecall`.
- Verification of the tile and the numbers of the synthesis: `chip/examples/moe_tile/README.md`.

## 7. Slow-memory interface (fixed)

Serial, one bit per cycle, synchronous to the tile clock (the memory model is in the testbench; a real flash needs its own clock and a divider, which is an assumption of this demonstrator: it models an optimistic serial flash that runs at the tile clock).

Ports of the tile: `sm_cs_n` (out), `sm_mosi` (out), `sm_miso` (in).

- Idle: `sm_cs_n = 1`.
- Read of `n` words from word address `A` (24 bits): `sm_cs_n` goes low; cycle 0 to 23 of the transaction `sm_mosi` shows `A[23]` down to `A[0]`; cycles 24 to `24 + 8n - 1` the memory drives `sm_miso` with the data bits, word after word, bit 7 of each word first; the tile samples `sm_miso` at the clock edge that ends each of these cycles; then `sm_cs_n` goes high for at least one cycle.
- Cost: `25 + 8n` cycles including the cycle with `cs_n` high; for a 4-bit expert (130 words) 1065 cycles, for an 8-bit expert (258 words) 2089, for a 2-bit expert (66 words) 553.

## 8. Inter-tile link (fixed)

### 8.1 Physical layer

One link between the control die and each tile. Each direction has `d[7:0]`, `v` (valid), `l` (last byte of a packet), and the opposite direction carries `r` (ready). A byte moves at the clock edge where `v` and `r` are both 1. The sender holds `d`, `v`, `l` unchanged until the byte moves. 11 wires per direction pair plus 11, i.e. 22 per tile.

Clock assumption (stated): in the demonstrator both ends run on the same clock net, so `v/d/l/r` are sampled directly. The packet protocol itself needs no clock-edge relation beyond the byte handshake; crossing a package needs either a source-synchronous clock with a small elastic buffer on each side, or credit-based flow control in place of `r`. Neither is built here.

### 8.2 Packets

Byte 0 is the header: `[7:4]` type, `[3:0]` tag (the sender's sequence number, echoed in the reply). The length is fixed by the type; `l` marks the last byte. A receiver that sees `l` early or late is in error (testbench check).

| type | name | direction | bytes after the header |
|---|---|---|---|
| 1 | ACT | control to tile | layer, expert, 16 x int8 `xn` (18 bytes) |
| 2 | PREFETCH | control to tile | layer, expert (2) |
| 3 | CONFIG | control to tile | reserved, 0 (1 byte; until 2026-11-26 the precision `b`: see 4.3, A) |
| 4 | RES | tile to control | layer, expert, 16 x int8 `y` (18) |
| 5 | EMBED | control to tile 0 | token id (1) |
| 6 | ROW | tile 0 to control | token id, 16 x int8 (17) |
| 7 | ACK | tile to control | 0 (header only): reply to CONFIG |

Largest packet 19 bytes; at 1 byte per cycle an ACT takes 19 cycles, a RES 19.

## 9. Host interface of the control die (fixed; port names recorded from `chip/examples/moe_ctrl/rtl/moe_ctrl.v`)

Module `moe_ctrl` (no parameters), one clock, synchronous active-low reset, Verilog-2001. `T` = 4 tiles; the link buses are concatenated, tile `t` on bits `[8t+7:8t]` of a byte bus and on bit `t` of the others, so four identical tiles connect by slicing. Link naming is from the die's side: `tx_*` goes to the tiles, `rx_*` comes from them (the tile's own `rx` and `tx` are the other way round).

| group | ports | meaning |
|---|---|---|
| clock | `clk`, `rst_n` | `rst_n` low at an edge: state machine to its start state, link engines idle, no prediction; the router memory and the vector registers have no reset |
| router memory | `cfg_we`, `cfg_addr[7:0]`, `cfg_data[7:0]` | one word per edge where `cfg_we` is 1; 256 words, layer `l` uses words `128 l .. 128 l + 127` (b = 8 layout, R = 8, G = 2); write it before `start` |
| run control | `pf_en`, `start` | `start` is a pulse, taken only while `idle` is 1; it samples `pf_en` (1: prefetch on), forgets the predictions and sends CONFIG(0) to tiles 0 to 3 (the `prec` input was removed on 2026-11-26, A: the die does not know the precision of any expert); the die takes a token only after the four ACK. A `start` while a token runs is ignored |
| token | `tok_valid`, `tok_ready`, `tok_id[3:0]` | one token is taken at the edge where `tok_valid` and `tok_ready` are both 1; `tok_ready` is high only after the four ACK and between tokens |
| result | `out_valid`, `out_data[7:0]`, `out_last` | 16 bytes of the final `x` per token (element 0 first), one per cycle, registered outputs, always ready; `out_last` on the 16th. `tok_ready` is already high in the cycle of the last byte |
| status | `idle`, `err` | `idle`: waiting for `start` or for a token. `err`: sticky until reset, set when a tile sent a packet that matches nothing the die waits for (unknown type, wrong length or `l`, RES whose tag, layer and expert match no outstanding ACT, ROW or a RES nobody asked for); such a packet is thrown away and the die then waits for the answer that never comes |
| to the tiles | `tx_d[31:0]`, `tx_v[3:0]`, `tx_l[3:0]`, `tx_r[3:0]` (in) | 8.1, registered outputs: a byte is held until it moves |
| from the tiles | `rx_d[31:0]`, `rx_v[3:0]`, `rx_l[3:0]`, `rx_r[3:0]` (out) | 8.1; `rx_r` is 1 for the header bytes of a packet and for any byte that is thrown away; for the 16 payload bytes of a RES or a ROW it is 1 only in a cycle in which the die can store the byte (the two RES of a layer, or a ROW, can arrive at the same time and the unit has one write port, so one tile at a time, at most one cycle of wait per byte), and it may depend on `rx_v` in the same cycle: **a tile must not make its `v` depend on `r`** |

Behaviour that the tile authors rely on:

- **Tags.** The tag of a message is a 4-bit sequence number, incremented after every message the die sends (CONFIG, EMBED, ACT, PREFETCH); the two ACTs of a layer have consecutive tags. The tile echoes the tag of a message in the header of its answer. The die matches a RES by tag, layer and expert, a ROW by tag and token id; the tag of an ACK is not checked.
- **Order.** Messages to one tile are sent in the order of 2.1. The die sends to the four tiles through four independent link engines (a descriptor can wait while one packet is being sent), so a tile that is not ready stalls only its own messages and a message to a tile that is idle is not held up by a busy one, except that the die issues its messages in the order of 2.1 and issues the next one only when the engine of its tile has a free slot (two packets per tile at most in flight in the die).
- **Receive.** The die takes the RES of a layer in any order and with any delay; if `a` and `bb` are on one tile the tile answers in the order it got the ACTs. Receiving is independent of transmitting, so a tile can send its RES while its own `rx` is blocked or while the die is stalled on another tile (no deadlock).
- **Unit commands.** The die starts a unit command only while it is not waiting for a RES (the unit is idle whenever a RES byte is stored).

## 10. Verification plan (summary)

| level | what | bit-exact against |
|---|---|---|
| golden model | unit tests for each operation, a token run at 2, 4 and 8 bits, cache simulator | itself, hand-computed cases, properties |
| compute unit | self-checking bench, each operation, three precisions, random and corner cases | golden operations |
| tile | link in, expert compute, cache hits, misses, evictions, prefetch, backpressure, three precisions; RTL and gate level | golden tile trace |
| system | control die plus four tiles, several tokens, three precisions, skewed and uniform routing | golden tokens, golden cache counters |
| mutation | at least 8 deliberate bugs, each caught | |

## 11. Measurements

*Filled from builds and simulations (milestone 5).*

## 12. Extrapolation

*Filled at milestone 5, clearly labelled as extrapolation.*
