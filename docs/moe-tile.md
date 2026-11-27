# moe-tile: a tiled mixture-of-experts accelerator, demonstrator on open PDKs

This note is the contract for the demonstrator. Sections 1 to 10 are the architecture (written first; hardware, firmware and golden model all follow it bit for bit). Section 11 holds the measurements and section 12 the extrapolation; both are filled in from builds and simulations, never from memory.

Status words: **fixed** = decided and binding. **to be recorded** = the RTL author fixes it and writes it into the section named.

## 1. The idea in plain words

A mixture-of-experts (MoE) model has many feed-forward experts per layer; for each token a small router picks `k` of `N`. Only the picked experts are read. The weights are huge, the activation vector is small. So the experts stay where they are stored (in the tiles), and only activation vectors travel.

- Many identical small dies ("tiles"), each with a compute unit, a small programmable controller, a fast memory and an interface to a large slow memory.
- The fast memory holds the hot experts of the tile. It is managed as a cache of the slow memory.
- One control die routes: router, dispatch of the activation to the tiles that own the picked experts, summation of the results, prefetch requests.
- Weights are quantized to 2, 4 or 8 bits with one piece of hardware (bit-serial: one weight bit-plane per cycle, so cycles per weight are proportional to the bit width).
- Real product target (decision of the product person, 2026-11-26): a local LLM for one user, on a large MoE model (reference, user decision of 2026-11-27: the latest DeepSeek open-weight model, DeepSeek-V4.1-Flash, checkpoint -1017: a backbone of 552 billion parameters, 16 billion active per token in decode, plus 196 billion parameters of lookup tables ("Engram"); until 2026-11-26 the reference was a DeepSeek-V3 class model, 671 billion parameters, 37 billion read per token; figures and sources in 12.2). **The constraint is cost: 3,500 USD total cost of the finished unit (cost, not selling price). The goal is the highest single-user token/s that fits in that cost.** 300 token/s is a reference point, not a target; multi-user throughput is not a goal. The fast memory tier is HBM (HBM3E or HBM4 stacks next to the tiles in the package), not LPDDR. SRAM only where strictly necessary: small data read on every token (router weights, normalization, lookup tables, hot embeddings); no SRAM level for expert weights. Flash is for capacity and start-up only, out of the per-token fast path.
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
| `clk`, `rst_n` | in | one clock; synchronous reset, active low: resets the core (restart at address 0), the unit (its control and address state, `moe_unit` commit 9f260bb), the loader (`sm_cs_n` = 1), the engines and the event registers; the fast memory has no reset |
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

At reset the firmware initializes its registers (`s4` = 0: no index yet; about 100 cycles); a message that arrives meanwhile waits pending.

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
- State without a reset that a netlist simulation sees as X: the fast memory, the vector registers and the unwritten registers of the core are written before they are read, and the unit resets its control and address state (until that commit its MATVEC address counter had no reset and the first RES was X in the gf180mcuD netlist; see the README, "Gate level and unknowns"). A gate-level run of 27000 cycles ends with X only in the registers of the core that the firmware never writes and in the 8 hidden-vector elements that no command reads.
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

Everything in this section comes from builds, simulations and the golden model of this repository. The numbers of the physical builds are collected by `chip/examples/moe_tile/collect_measure.py` into `chip/examples/moe_tile/measurements/*.json`, and the tables 11.1 and 11.2 are printed from those files by `uv run python chip/examples/moe_tile/extrapolate.py --measured`. Nothing here is an extrapolation: section 12 is.

**Flow version.** All builds were made with the `icflow` of this branch (base commit 791835e) and its pinned image (LibreLane 3.1.0.dev6). In this version the maximum slew and maximum capacitance violations and the IR drop are reported but do not fail the build, and the wire-capacitance repair fix is missing. A later `icflow` (merged in another worktree, 2026-11-27) gates on max slew, max capacitance and IR drop and fixes that repair. **The closing periods and the slew and capacitance counts below are therefore not comparable with numbers from the merged flow**; with blocking slew and capacitance checks the same designs would probably need a longer period (not measured). The columns "max-slew / max-cap violations" are the counts the tool reports; the sky130A rows have thousands of slew violations, so those netlists would probably fail a blocking slew check as built (not tried with the merged flow).

**Build budget.** 29 full builds of the 30 allowed: compute unit 14 (period search on both PDKs, two RTL versions), tile 9 (gf180mcuD 6, sky130A 3), control die 5 (gf180mcuD 4 including a 60 ns failure and an aborted 72 ns run on the earlier RTL, sky130A 1), width sweep 1 (P = 32, sky130A, 50 ns: timing passes, signoff fails on one antenna net, see 11.2). Synthesis-only runs (check, sim, synth) are not counted as full builds.

### 11.1 Physical results, per block and PDK

Every row is the last build of the final RTL (the unit reset fix 9f260bb, the control die 6e6e853, the tile 43fd7af) at the period shown, not a search for the shortest period (see "Closing periods" below). A row says PASS only when all seven stages passed and every `must` requirement is verified by `icflow trace`.

| block | PDK | period ns of the build | verdict | stages run | synth cell area um2 | cells | flip-flops | die area um2 | instances | power mW | setup slack ns | hold slack ns | DRC / LVS / antenna / XOR | max-slew / max-cap violations (not gated) | build wall time min |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| unit P=8 | sky130A | 62 | PASS | 7/7 | 44295 | 4789 | 582 | 98592.4 | 12775 | 1.79 | 20.48 | 0.137 | 0 / 0 / 0 / 0 | 2696 / 24 | 28 |
| unit P=8 | gf180mcuD | 62 | PASS | 7/7 | 152639 | 6215 | 582 | 330453.0 | 20073 | 49.34 | 3.09 | 0.254 | 0 / 0 / 0 / 0 | 258 / 22 | 14 |
| tile | sky130A | 72 | not a pass | 5/7 | 270911 | 17578 | 5875 | 566205.0 | 60441 | 15.77 | 24.76 | 0.124 | 0 / 0 / 11 / 0 | 9774 / 277 | 63 |
| tile | gf180mcuD | 72 | PASS | 7/7 | 959441 | 30843 | 5875 | 1981360.0 | 102232 | 164.91 | 4.21 | 0.245 | 0 / 0 / 0 / 0 | 1655 / 490 | 50 |
| control die | sky130A | 68 | PASS | 7/7 | 164062 | 11808 | 3545 | 347151.0 | 38051 | 5.36 | 13.26 | 0.117 | 0 / 0 / 0 / 0 | 5436 / 79 | 46 |
| control die | gf180mcuD | 68 | PASS | 7/7 | 571242 | 18885 | 3545 | 1190790.0 | 62495 | 81.24 | 3.17 | 0.238 | 0 / 0 / 0 / 0 | 737 / 145 | 43 |
| unit P=32 | sky130A | 50 | not a pass | 5/7 | 79578 | 7526 | 1096 | 172479.0 | 21186 | 5.15 | 7.34 | 0.141 | 0 / 0 / 1 / 0 | 4040 / 59 | 33 |
| unit P=32 | gf180mcuD | 40 (placeholder) | not a pass | 3/7 | 277482 | 10422 | 1096 | - | - | - | - | - | - | - | 1 |
| unit P=128 | sky130A | 40 (placeholder) | not a pass | 3/7 | 298488 | 28229 | 4172 | - | - | - | - | - | - | - | 2 |
| unit P=128 | gf180mcuD | 40 (placeholder) | not a pass | 3/7 | 950686 | 37387 | 4172 | - | - | - | - | - | - | - | 13 |

Notes on the table:

- **Sources.** `measurements/<project>_<pdk>.json`; area, cell count, flip-flops from synthesis (`synth`, the Yosys netlist: flip-flops counted in the final netlist, latches 0 everywhere); die area, instances from `pnr` (the die is sized by `die.utilization`, placed utilization 0.59 to 0.62 after repair buffers); power is `sta.power_total_w` of OpenSTA at the nominal corner with the tool's default switching activity, not a measurement. Wall time is the sum of the stages on a 16-core machine, one build at a time (the sim stage is part of it).
- **Zero violations.** Every PASS row has 0 DRC (Magic and KLayout), 0 LVS mismatches, 0 antenna violations and 0 XOR differences, gate-level tests included (the gate-level tests of the tile and control die ran on the routed netlist at `signoff`).
- **The tile on sky130A does not close: signoff fails.** At 72 ns (slack +24.8 ns, hold +0.12 ns, so the period is not the limit) the router's antenna check finds 11 nets with violations (all on met2 or met3, partial area ratio of 1.0 to 3.3 times the limit on the side area; DRC, LVS and XOR are 0). The antenna repair after global routing reaches 0 violations in its own estimate, then the check after detailed routing finds 11 nets: the detailed wires are longer than the estimate. One generic option was added to `icflow` for this, `pnr.antenna_repair_iterations` (LibreLane `GRT_ANTENNA_REPAIR_ITERS`, default 3; section "Changes to icflow" below). With 6 iterations the check found 7 nets (build wall time 63 min: pnr 3193 s). A second attempt with 6 iterations and a 50 % repair margin (`GRT_ANTENNA_REPAIR_MARGIN`, also added as `pnr.antenna_repair_margin_pct`) did not finish: the `pnr` stage hit the 3600 s limit of the flow. No further attempt was possible in the build budget (and a changed `chip.yaml` would have made the gf180mcuD tile result stale), so **the tile does not meet "zero antenna violations" on sky130A and is not a PASS there.** `chip.yaml` of the tile has the unchanged config (72 ns, no `pnr` key) that passes on gf180mcuD. What is left to try, not tried: a lower die utilization (more room, shorter detours), more iterations with the default margin and a longer `pnr` timeout, or diode insertion on the tile's inputs.
- **The compute unit at 62 ns on sky130A** is a common period, not the sky130A closing point: slack at 62 is +20.5 ns. With the RTL before the reset fix the sky130A unit closed at 38 ns (slack +1.09, +4.32 at 42, -2.11 at 34, -4.85 at 26, -5.02 at 20); the final RTL was built once on sky130A (at 62). On gf180mcuD, final RTL: -2.75 ns at 54, -0.11 at 58, PASS at 62 (slack +3.09).
- **Critical paths.** Unit, both PDKs: an input port (`vr_idx[0]` on sky130A, `vr_idx[3]` on gf180mcuD) to a register of the vector read path through the address of the vector registers; on sky130A the repair inserted 36 hold-fix delay cells in that path (the port has an input delay and a hold constraint), so the path shows the constraint and the hold fix more than the logic. Control die sky130A: the input `tx_r[2]` to a register, with 70 delay cells; control die gf180mcuD and tile gf180mcuD: register to register inside the design (netlist names, no hold-fix cells on the path). The timing repair is tuned at the nominal corner and the worst corner path lengthens as the period is relaxed, so the slack grows slowly with the period (unit sky130A: -5 ns at 20 ns and +4.3 ns at 42 ns).
- **Closing periods.** A closing period is the shortest period at which the build passes. Searched (at most 5 builds per PDK): unit sky130A (old RTL) 38 ns, unit gf180mcuD (final RTL) 62 ns, tile gf180mcuD (RTL before the last unit fix) 68 ns (62 failed at -4.54, 66 at -0.54; 70 passed at +3.46) and 72 for the final RTL, one build; control die gf180mcuD 68 ns (60 failed on the earlier RTL at -5.0, 64 failed at -0.83, 68 passed at +3.17), control die sky130A 68 ns, one build, no search. **The value written in each `chip.yaml` passes on both PDKs for the unit (62) and the control die (68); for the tile it passes only on gf180mcuD (72).** The unit's and control die's periods on sky130A are not the shortest that would pass there.


### 11.2 Throughput, area and power per operation, and the width sweep

Throughput of the demonstrator at the closing clock (MEASURED busy cycles of an expert: 74, 138, 266 at 2, 4, 8 bits for 256 MACs, note 3.6; power is the OpenSTA estimate of the final netlist with the tool's default switching activity, not a measurement of a chip):

| block | PDK | clock MHz | bits | MAC/s | MAC/s per mm2 of die | MAC/s per W |
|---|---|---|---|---|---|---|
| unit P=8 | sky130A | 16.1 | 2 | 55.80 M | 565.94 M | 31246.1 M |
| unit P=8 | sky130A | 16.1 | 4 | 29.92 M | 303.48 M | 16755.2 M |
| unit P=8 | sky130A | 16.1 | 8 | 15.52 M | 157.44 M | 8692.5 M |
| unit P=8 | gf180mcuD | 16.1 | 2 | 55.80 M | 168.85 M | 1130.8 M |
| unit P=8 | gf180mcuD | 16.1 | 4 | 29.92 M | 90.54 M | 606.4 M |
| unit P=8 | gf180mcuD | 16.1 | 8 | 15.52 M | 46.97 M | 314.6 M |
| tile (its unit, ACT hit not included) | gf180mcuD | 13.9 | 2 | 48.05 M | 24.25 M | 291.4 M |
| tile (its unit, ACT hit not included) | gf180mcuD | 13.9 | 4 | 25.76 M | 13.00 M | 156.2 M |
| tile (its unit, ACT hit not included) | gf180mcuD | 13.9 | 8 | 13.37 M | 6.75 M | 81.1 M |

How the throughput is computed: an expert of the tiny model is 256 multiply-accumulates (MAC) and takes 74, 138 and 266 busy cycles of the unit at 2, 4 and 8 bits (measured, note 3.6; the three commands add 3 cycles). MAC/s = 256 x clock / cycles, at the clock of the build in the row (one MAC counted as one operation; two operations per MAC doubles the numbers). The per-mm2 figure divides by the die area of the build, the per-W figure by the OpenSTA power of that build. The compute unit alone is used for the tile: the tile's own cycles per message (note 6.5; 205 cycles for an ACT hit at 2 bits against 74 for its unit) and the slow memory are what the system loses; section 11.3 has the system's cycles per token. The sky130A row of the tile does not exist (no PASS).

**Width sweep (P = 8, 32, 128 lanes).** `moe_unit` takes the lane count `P` and the vector length `VL` as parameters (note 3.6); the accumulator width and the adder tree follow from them (`ACC_W = 24`, lane sum `SW = 11` bits at the default; the sweep benches check the derived widths). The RTL is bit-exact against the golden model at P = 8, 32 and 128 for the ops (each of the five and the three precisions; one mutation caught at P != 8 — see 11.6 and 11.7). Cycles of a MATVEC with `R` rows: `R * ceil(VL / P) * b + 1`. The area per lane is measured after synthesis (a width P = 8 unit has `VL = 16`; P = 32 and P = 128 are built with `VL = P`, so their vector registers are 2 and 8 times larger; the flip-flop count grows with `VL`, not only with `P`):

| P (VL) | PDK | cells | cell area um2 (synth) | area per lane um2 | flip-flops | physical build |
|---|---|---|---|---|---|---|
| 8 (16) | sky130A | 4789 | 44295 | 5537 | 582 | PASS at 62 ns, slack +20.48 ns, 1.79 mW |
| 8 (16) | gf180mcuD | 6215 | 152639 | 19080 | 582 | PASS at 62 ns, slack +3.09 ns, 49.34 mW |
| 32 (32) | sky130A | 7526 | 79578 | 2487 | 1096 | 50 ns: sta PASS (+7.34 ns, 5.15 mW), signoff FAIL (1 antenna net) |
| 32 (32) | gf180mcuD | 10422 | 277482 | 8671 | 1096 | not built (synthesis only) |
| 128 (128) | sky130A | 28229 | 298488 | 2332 | 4172 | not built (synthesis only) |
| 128 (128) | gf180mcuD | 37387 | 950686 | 7427 | 4172 | not built (synthesis only) |

- **What this says.** The cell area per lane falls from 5537 um2 (P = 8) to 2487 (P = 32) and 2332 (P = 128) on sky130A (19080, 8671, 7427 on gf180mcuD): the part that does not depend on `P` (control, tables, address counters) is shared among more lanes. Past P = 32 the area per lane is flat, so the cost of one more lane is the lane itself (adder, accumulator share, and its vector-register bytes).
- **P = 32 on sky130A, one full build at 50 ns** (no period search): check, sim, synth, pnr and sta pass, with setup slack +7.34 ns (hold +0.14 ns), die 172479 um2 (utilization 0.593), 5.15 mW. **Signoff fails: one net with an antenna violation** (DRC, LVS and XOR are 0), the same class of failure as the tile (11.1) with the default antenna repair. The worst setup path is the same as that of the P = 8 unit: the input `vr_idx[0]` to a register with 30 hold-fix delay cells, not the adder tree of the lanes. So the slack at 50 ns shows that the period of the P = 32 unit is not set by the lane array on sky130A; its closing period is below 50 ns (not searched).
- **What is not measured.** P = 128 was not built physically (the budget was 29 full builds of 30; the 128-lane synthesis alone took 92 s on sky130A and 747 s on gf180mcuD), and P = 32 was not built on gf180mcuD: there is no closing period, critical path or power for P = 128, and none for P = 32 on gf180mcuD. The width wrappers keep a placeholder period in their `chip.yaml` (40 ns for P = 128, 50 ns for P = 32 where it is the period of the one build); neither is a closing point. The expected critical path at large `P` is the adder tree of the lane sums (a log2(P) deep tree in one cycle), and a pipeline stage after the tree is the option if it limits the clock; at P = 32 the measurement above shows it does not yet. **Whether 128 lanes fit, and at which period, is therefore not answered by this work.**

### 11.3 System cycles per token and cache hit rates

These numbers come from the testbench run of the control die with four real tiles (`tb/tb_moe_system.v`), measured by `measure_system.py` on 32 tokens of the golden token stream: cycles per token, ACT hit rate and slow-memory words per token for each router pattern, prefetch setting (`pf`) and precision allocation.

How they are measured (from the README of `moe_ctrl`):

- Every run is also compared with the golden model, so the numbers come from runs that agree with it.
- The window starts when the die takes token 4 (the caches are warm) and ends with the last output byte. The CONFIG phase (157 cycles) and the cold start (token 0 takes 2400 to 5800 cycles) are not in the per-token numbers.
- **The cycles are testbench cycles. The clock of the die is not part of these numbers (it closes at 68 ns, 11.1).** There is no conversion to time in this table.
- `of which sm load`: cycles per token in which the slow-memory loader of the tile that answers last is active (its `cs_n` is low). It is part of the `collect` time.
- The slow memory in the bench is serial, one bit per cycle. A record costs 25 + 8 n cycles (2089 for an 8-bit record, 553 for 2 bits).
- Allocation `b2`, `b4`, `b8`: every expert record at that precision. `mixed`: 2, 4, 8 and 4 bits per record, 4.5 bits on average (section 11.5).

| router | pf | alloc | cycles/token | of which sm load | hit rate | words/token |
|---|---|---|---|---|---|---|
| skewed | 0 | b2 | 1443 | 177 | 0.920 | 37 |
| skewed | 0 | b4 | 1629 | 266 | 0.929 | 53 |
| skewed | 0 | b8 | 2507 | 820 | 0.893 | 127 |
| skewed | 0 | mixed | 1745 | 341 | 0.911 | 65 |
| skewed | 1 | b2 | 1482 | 214 | 0.929 | 51 |
| skewed | 1 | b4 | 1651 | 286 | 0.946 | 76 |
| skewed | 1 | b8 | 2752 | 1023 | 0.911 | 191 |
| skewed | 1 | mixed | 1751 | 348 | 0.920 | 86 |
| uniform | 0 | b2 | 1889 | 631 | 0.634 | 113 |
| uniform | 0 | b4 | 2886 | 1444 | 0.518 | 267 |
| uniform | 0 | b8 | 5085 | 3281 | 0.527 | 504 |
| uniform | 0 | mixed | 2664 | 1251 | 0.625 | 204 |
| uniform | 1 | b2 | 1953 | 696 | 0.661 | 153 |
| uniform | 1 | b4 | 3152 | 1570 | 0.554 | 378 |
| uniform | 1 | b8 | 6092 | 3915 | 0.562 | 827 |
| uniform | 1 | mixed | 2879 | 1450 | 0.652 | 322 |

Source: `chip/examples/moe_ctrl/README.md`, section "System: the die and four real tiles", subsection "Measurements" (first table; output of `chip/examples/moe_ctrl/measure_system.py --tokens 32 --warm 4 --jobs 6`). The README table has more columns (embed, die, collect, tile compute, tile other, link bytes, ACT, PREFETCH, pf loads, busiest tile, cold token 0 cycles); they are not copied here.

What the README concludes, in its words:

- **The slow memory, not the compute and not the links.** With uniform routing the critical tile spends 3300 of 5100 cycles per token (65 %) at 8 bits, 1400 of 2900 (50 %) at 4 bits and 630 of 1900 (33 %) at 2 bits waiting for its slow-memory loader. The unit is busy only 150 (2 bits), 300 (4) and 650 (8) cycles per token on the critical tile, linear in the precision (bit-serial). The links carry 172 bytes per token (PREFETCH adds 12), so each link is idle most of the time.
- **A token has a floor of about 1100 cycles** that does not depend on precision or cache: the embedding row (226 cycles), the die's own work (537) and the firmware and link handling in the tile (320 to 410 per token). With skewed routing at 2 bits (hit rate 0.92) the floor is 76 % of the 1443 cycles per token.
- **The cache decides the rest.** Skewed routing gives hit rates 0.89 to 0.95 and costs 1450 (b2) to 2750 (b8) cycles per token. Uniform routing gives 0.52 to 0.66 and costs 1900 to 6100. The mixed allocation costs about what 4 bits costs and half of what 8 bits costs: 1745 skewed and 2664 uniform (pf off) against 1629 and 2886 at b4 and 2507 and 5085 at b8. It reads 204 words per token (uniform, pf off) against 267 at b4 and 504 at b8.
- **Prefetch makes every case slower in cycles.** For the eight pairs, pf 1 costs 0.3 % to 20 % more cycles per token (largest at uniform b8: 5085 to 6092) and 32 to 64 % more slow-memory words, for a gain of 0.9 to 3.6 points of hit rate. The tile handles one message at a time, and a PREFETCH that loads blocks its loader for the whole record, so the next ACT, or the next token's EMBED to tile 0, waits behind it. A prefetch that does not hide behind the die's own work (537 cycles per token) only moves the load into the critical path.

Checks of the README text against its own table (simple arithmetic on the rows above, pf 0 to pf 1 on cycles/token): skewed b2 1443 to 1482 (+2.7 %), uniform b8 5085 to 6092 (+19.8 %), skewed mixed 1745 to 1751 (+0.3 %). Hit rate gain, uniform b4: 0.554 - 0.518 = 0.036.

Limit: the tiny model has 4 records per tile and routing that depends only on the token id, and the numbers are from one model instance (seed 1) and 28 warm tokens per run. They show where the time goes, not the speed of a real model.

### 11.4 Cache policies

These numbers are the hit rate and the slow-memory words read for four replacement policies of the tile cache (LRU, LFU, LFU with ageing, per-layer), measured in the golden model's cache simulator over 8 seeds and 256 tokens per run, with prefetch off and on.

Method (from `POLICY_RESULTS.md`):

- Seeds 1 to 8 are 8 different model instances (weights, routers, embeddings, token list). 4 tiles. Counters are summed over the tiles. Cells are the mean over the seeds.
- Policies: `lru` (the tile hardware), `lfu` (a use counter per record, 8 bits, saturating at 255), `lfu_age` (the same, with all counters halved before one would pass 255), `perlayer` (the slots are divided equally among the layers; LRU inside a partition).
- Sources: `model` = the tiny model at 4 or 8 bits with its uniform or skewed router; `zipf s` = a synthetic routing trace with Zipf exponent s (s = 0 is uniform), 8 bits.
- A policy is **better** than LRU only if its mean beats the LRU mean by more than the larger of the two half-ranges over the seeds (half-range = (max - min) / 2) AND it wins on a strict majority of the seeds, paired by seed. **Worse** is the mirror image. Otherwise it is `=` (a difference inside the spread). The verdict is shown in brackets only when it is not `=`.
- `lfu` and `lfu_age` have identical cells in every row (at 256 tokens no counter reaches 255), so they share a column.
- `words` = words read from the slow memory over the run, sum over the tiles, embedding rows included.

2 slots per tile (the tile hardware):

| source | bits | router | pf | hit lru | hit lfu, lfu_age | hit perlayer | words lru | words lfu, lfu_age | words perlayer |
|---|---|---|---|---|---|---|---|---|---|
| model | 4 | uniform | off | 0.499 | 0.551 | 0.524 | 70770 | 63880 | 67438 |
| model | 4 | uniform | on | 0.531 | 0.586 | 0.524 | 99987 | 99922 | 84923 |
| model | 4 | skewed | off | 0.827 | 0.852 | 0.819 | 27122 | 23758 | 28162 |
| model | 4 | skewed | on | 0.905 | 0.900 | 0.819 | 38741 | 36482 | 45094 |
| model | 8 | uniform | off | 0.492 | 0.550 | 0.521 | 138401 | 123082 | 130693 |
| model | 8 | uniform | on | 0.522 | 0.584 | 0.521 | 196806 | 197257 | 166233 |
| model | 8 | skewed | off | 0.799 | 0.837 | 0.805 | 57196 | 47134 | 55648 |
| model | 8 | skewed | on | 0.901 | 0.906 | 0.805 | 84672 | 68290 | 97444 |
| zipf 0 | 8 | - | off | 0.430 | 0.430 | 0.451 | 154720 | 154816 | 149237 |
| zipf 0 | 8 | - | on | 0.453 | 0.476 | 0.451 | 214640 | 243149 (worse) | 189034 (better) |
| zipf 1 | 8 | - | off | 0.548 | 0.607 (better) | 0.591 (better) | 123469 | 107892 (better) | 112117 (better) |
| zipf 1 | 8 | - | on | 0.589 | 0.628 (better) | 0.591 | 173328 | 166878 | 145722 (better) |
| zipf 2 | 8 | - | off | 0.743 | 0.791 (better) | 0.787 (better) | 71998 | 59324 (better) | 60453 (better) |
| zipf 2 | 8 | - | on | 0.806 | 0.813 | 0.787 | 101023 | 89671 | 82060 (better) |

With 4 slots a tile holds all its 4 records. Every policy gives the same hit rate and words in every group (for example 0.984 and 8240 words at 8 bits on the zipf traces, 0.992 and 5217 words for the skewed router at 4 bits). Policy cannot matter there. The 4-slot groups are in `POLICY_RESULTS.md` only.

Summary over the 28 cell groups (verdict against LRU):

| policy | metric | better | = | worse |
|---|---|---|---|---|
| lfu | hit | 3 | 25 | 0 |
| lfu | words | 2 | 25 | 1 |
| lfu_age | hit | 3 | 25 | 0 |
| lfu_age | words | 2 | 25 | 1 |
| perlayer | hit | 2 | 26 | 0 |
| perlayer | words | 5 | 23 | 0 |

Source: `chip/examples/moe_tile/model/POLICY_RESULTS.md` (generated by `moe_model.py policy-report --seeds 8 --tokens 256`). The first table keeps the 2-slot groups; hit rates and words are the means printed there, and the verdicts are the columns `verdict hit` and `verdict words` of that file. The summary table is copied from it.

**Decision and cost of the alternatives (decision B).** LRU stays in the tile. The rule of 4.4 was: put in the firmware only a policy that beats LRU by more than noise. On the tiny model with its own two routers (uniform and skewed, 2 and 4 slots, 4 and 8 bits, with and without prefetch) no policy is better than LRU on hit rate or on words; the "better" verdicts are on the synthetic Zipf traces only, which are not the routing of this model. **Cost in the firmware, an estimate made by counting operations, not implemented and not measured:** the tile has no RAM, so the 4 use counters of 8 bits of LFU would be 4 registers in the MMIO block (4 x 8 flip-flops). On every ACT the firmware would add a read, an increment with saturation and a write of the counter of the record (about 6 instructions); on every miss it would read two counters and compare them to pick the victim (about 6 more). That is about +6 instructions for an ACT hit (54 now) and +12 for an ACT miss (77 now), 10 to 15 % more instructions, or about 12 and 25 cycles at 2.06 cycles per instruction, against 1000 to 2500 cycles of the slow-memory load that a miss costs. The ageing variant costs the same on the cycle count and adds a halving loop that runs once per 255 counts of one record. The per-layer variant needs no counter: the victim is chosen among the slots of the layer's partition (about +3 instructions per miss).

What the table shows:

- On the tiny model with its own routers (`model` rows, uniform and skewed), no policy is better than LRU on hit rate or on words: all 96 verdicts (3 policies x 2 metrics x 16 groups, 2 and 4 slots) are `=`. LFU has a higher mean hit rate on the uniform router (paired difference +0.052 to +0.061, higher on 7 or 8 of 8 seeds), but the difference is inside the spread over the seeds, so the rule counts it as `=`.
- All the `better` verdicts are on synthetic Zipf traces with skew (`zipf 1`, `zipf 2`), 2 slots, 8 bits. LFU and per-layer are better there on hit rate and on words with prefetch off. With prefetch on, per-layer reads fewer words in the 3 zipf groups, but its hit rate is not better; LFU reads 13 % more words at `zipf 0` with prefetch on (243149 against 214640; verdict worse).
- `perlayer` with prefetch on is clearly lower in hit rate than LRU on the skewed router (0.819 against 0.905 at 4 bits, 0.805 against 0.901 at 8 bits; paired difference -0.086 and -0.096, lower on 7 of 8 and 6 of 8 seeds), though the rule marks it `=`.

The honest limit, stated in `POLICY_RESULTS.md`: a tile owns only 4 records, and routing depends only on the token id (16 vocabulary entries). These numbers show the mechanism and the method, not the behaviour of a real model with hundreds of experts and a context-dependent router.

Decision: **LRU stays.** The note (4.4) says the tile hardware keeps LRU unless the measurement shows a policy that differs by more than the spread over seeds. On the tiny model no policy does. Only on synthetic Zipf traces do LFU and per-layer beat LRU outside the noise, and those traces are not the model's routing. LRU is also the policy of the tile hardware so far and of the committed golden data (`docs/moe-tile.md`, replacement-policies bullet: "the committed data is `lru`").

### 11.5 Mixed precision allocation

These numbers are the slow-memory words read per token for a mixed allocation of precision per expert record, against uniform 2, 4 and 8 bits, for the uniform and the skewed router.

Method (from `MIXED_RESULTS.md`): seeds 1 to 8, 256 tokens, policy `lru`, 2 slots, 4 tiles. `words/token` = words read from the slow memory per token in steady state: records loaded (misses and prefetch loads) plus the 16-word embedding row; the 4 index words per tile at CONFIG are left out. Cells show the mean (min..max over the seeds). `bits/expert` is the average precision over the 16 expert records; `bits/pick` the average precision of the experts that were actually picked. The two ratio columns are the mean words per token divided by that of uniform 4 or 8 bits, with the verdict of the same noise rule as in 11.4 in brackets.

Allocations: `b2`, `b4`, `b8` (every record at that precision); `mixed` (the local record n = l*2 + (e >> 2) has 2, 4, 8, 4 bits, so every tile has records of all three precisions: 4.50 bits per expert on average, 4.54 bits per picked expert with the uniform router and 4.49 with the skewed one); `usage_<router>` (data-driven: per layer the 2 most picked experts get 8 bits, the 2 least picked get 2 bits, the others 4 bits; 4.50 bits per expert).

| router | alloc | pf | bits/expert | bits/pick | words/token | hit | words vs b4 | words vs b8 |
|---|---|---|---|---|---|---|---|---|
| uniform | b2 | off | 2.00 | 2.00 | 148 (115..175) | 0.500 (0.396..0.625) | 0.54 (less) | 0.27 (less) |
| uniform | b2 | on | 2.00 | 2.00 | 207 (156..260) | 0.538 (0.504..0.631) | 0.53 (less) | 0.27 (less) |
| uniform | b4 | off | 4.00 | 4.00 | 276 (245..311) | 0.499 (0.433..0.561) | - | 0.51 (less) |
| uniform | b4 | on | 4.00 | 4.00 | 391 (335..472) | 0.531 (0.495..0.586) | - | 0.51 (less) |
| uniform | b8 | off | 8.00 | 8.00 | 541 (488..618) | 0.492 (0.417..0.543) | 1.96 (more) | - |
| uniform | b8 | on | 8.00 | 8.00 | 769 (651..897) | 0.522 (0.455..0.594) | 1.97 (more) | - |
| uniform | mixed | off | 4.50 | 4.54 | 304 (249..367) | 0.500 (0.396..0.593) | 1.10 (=) | 0.56 (less) |
| uniform | mixed | on | 4.50 | 4.54 | 428 (365..562) | 0.531 (0.489..0.604) | 1.09 (=) | 0.56 (less) |
| uniform | usage_uniform | off | 4.50 | 5.17 | 328 (295..389) | 0.494 (0.436..0.553) | 1.19 (more) | 0.61 (less) |
| uniform | usage_uniform | on | 4.50 | 5.17 | 471 (401..582) | 0.526 (0.488..0.568) | 1.21 (=) | 0.61 (less) |
| skewed | b2 | off | 2.00 | 2.00 | 75 (28..166) | 0.777 (0.432..0.955) | 0.71 (=) | 0.33 (=) |
| skewed | b2 | on | 2.00 | 2.00 | 103 (29..224) | 0.897 (0.823..0.955) | 0.68 (=) | 0.31 (=) |
| skewed | b4 | off | 4.00 | 4.00 | 106 (19..330) | 0.827 (0.396..0.995) | - | 0.47 (=) |
| skewed | b4 | on | 4.00 | 4.00 | 151 (19..443) | 0.905 (0.714..0.995) | - | 0.46 (=) |
| skewed | b8 | off | 8.00 | 8.00 | 223 (22..615) | 0.799 (0.420..0.994) | 2.11 (=) | - |
| skewed | b8 | on | 8.00 | 8.00 | 331 (22..907) | 0.901 (0.801..0.994) | 2.19 (=) | - |
| skewed | mixed | off | 4.50 | 4.49 | 125 (20..292) | 0.806 (0.409..0.994) | 1.18 (=) | 0.56 (=) |
| skewed | mixed | on | 4.50 | 4.49 | 182 (20..396) | 0.888 (0.714..0.994) | 1.20 (=) | 0.55 (=) |
| skewed | usage_skewed | off | 4.50 | 7.43 | 200 (21..565) | 0.793 (0.442..0.994) | 1.89 (=) | 0.89 (=) |
| skewed | usage_skewed | on | 4.50 | 7.43 | 297 (21..809) | 0.901 (0.806..0.994) | 1.96 (=) | 0.90 (=) |

Source: `chip/examples/moe_tile/model/MIXED_RESULTS.md` (generated by `moe_model.py mixed-report --seeds 8 --tokens 256`), both tables. The `-` in the b4 rows means "not applicable" in that file.

What the table shows:

- Words per token grow with the precision. Uniform router, pf off: b2 148, b4 276, b8 541. The mixed allocation reads 304 words, 1.10 times b4 (verdict `=`, inside the spread) and 0.56 times b8 (less).
- The mixed allocation has 4.50 bits per expert on average, 0.50 bits more than b4. Its words per token are within the noise of b4 and about half of b8 on the uniform router. On the skewed router every verdict of the mixed row is `=`.
- The data-driven `usage_uniform` allocation reads more words than `mixed` (328 against 304, pf off), because it gives the 8-bit records to the experts that are picked most, and 5.17 bits per picked expert instead of 4.54. The report does not measure accuracy, so it does not show what those extra bits buy.
- A slot is 258 words whatever the precision, so the cache holds as many records at 2 bits as at 8 bits. The hit rate depends on the allocation only through the routing.

Limit (the file's own words): a tile owns only 4 records and the routing of the tiny model depends only on the token id, so this shows the mechanism and its order of magnitude, not a real model.

Note on two sources: the system measurement (11.3, one seed, 28 warm tokens) reads 204 words per token for `mixed` and 267 for `b4` on the uniform router with pf off. The 8-seed report here gives 304 and 276. The order of the two differs between the sources. The 8-seed result is the one with the noise rule, and it finds no difference between `mixed` and `b4`.

### 11.6 Mutation testing

These numbers are the deliberate bugs ("mutations") planted one at a time in the RTL or firmware, and how many the benches caught: a mutation is caught when at least one test prints `FAIL`.

| block | list file | mutations | caught | missed | notes |
|---|---|---|---|---|---|
| compute unit (`moe_unit`) | `chip/examples/moe_unit/mutations.json` | 34 | 34 | 0 | 623 s with 4 jobs |
| tile (`moe_tile`) | `chip/examples/moe_tile/mutations.json` | 52 | 52 | 0 | 31 in the firmware, 21 in the RTL; 272 s with 6 jobs |
| control die (`moe_ctrl`) | `chip/examples/moe_ctrl/mutations.json` | 32 | 32 | 0 | 4 minutes with 6 jobs |
| control die, system bugs (`moe_ctrl`) | `chip/examples/moe_ctrl/system_mutations.json` | 10 | 10 | 0 | caught by the system bench with four real tiles; 3 of the 10 are missed by the die's own 21 benches |
| total | | 128 | 128 | 0 | 34 + 52 + 32 + 10 |

Sources: the counts of mutations are the lengths of the four json files (34, 52, 32, 10; ids are unique in each). The caught and missed counts are quoted from the README of each folder, section "Mutation testing" (`moe_unit`: "34 mutations, 34 caught, 0 missed"; `moe_tile`: "52 mutations, 52 caught, 0 missed"; `moe_ctrl`: "32 mutations, 32 caught, 0 missed" and "10 mutations, 10 caught"). The json files hold the mutations, not the results. The 31 and 21 for the tile are counted from the `in` column of the table in the tile README. For the tile, the ignored local file `build/dev/mut_result2.json` lists the same 52 ids, all `CAUGHT`; it is not committed.

Survivors: none. These cases are worth knowing:

- Tile: the first list of 34 bugs (before decision A) had one escape, `sh2_read_from_slot_0`: the experts of the model have the same `sh2` in almost every record, so reading the header word of the wrong slot gave the right result. The directed images with a different `sh1` and `sh2` in every record fix it, and `sh1_read_from_slot_0` was added; both are caught now. Four of the new tile mutations are not caught by any test with a uniform allocation (`index_words_0_and_1_swapped`, `offset_sum_after_8_bit_record_wrong`, `peek_word_index_one_bit` fail first in `rtl_dir_mixed_t0`; `index_kept_from_first_config` only in `rtl_dircfg_t0`). Bugs that are equivalent by symmetry (victim choice when both slots are invalid) were left out of the list.
- Control die: one mutation of the first list was **equivalent**, not missed: dropping `ms = max(ms, 1)` changes nothing, because `RSQ[0] = RSQ[1]` and `q = 0` for both. It was replaced by `norm_step_shift_1`. The unit is shared from a sibling folder and cannot be mutated in this folder; the unit has its own list. `res_matched_by_arrival` is caught only because tile delays make the answer of `bb` arrive before that of `a`.
- Control die, system bugs: 3 of the 10 (`sys_res_wait_gives_up_after_1024`, `sys_row_wait_gives_up_after_512`, `sys_second_res_wait_gives_up_after_512`) are missed by the die's own 21 benches. Their tiles are behavioral and answer after at most about 300 cycles. A real tile answers after up to 2100 cycles plus the loads queued in front of it. They are bugs only the system run sees. This is a coverage statement for the die bench; the system bench catches all 10.
- Compute unit: the three last mutations (`lane_sum_11_bits`, `group_index_1_bit`, `acc_width_24_fixed`) are not bugs at the default width (`SW = 11`, `GW = 1`, `ACC_W = 24` are what the formulas give), so only the width-sweep tests catch them. A missing reset on the registers `op_q`, `cnt_q`, `j_q`, `gi_q` cannot be seen by any RTL test (the unknown stays inside the unit in RTL; only a netlist lets it out), so no mutation exists for them; only `ws_q_not_reset` is visible, through the port `wm_addr`. The unit README says none was missed, so the tapes were not strengthened after this run.

### 11.7 Verification summary

These numbers count the tests that are defined for each block: tests in `chip.yaml` (testbench runs, by level) and test functions of the golden-model and example checks in `chip/tests`.

Tests in `chip.yaml` (counted from the `tests:` list of each file):

| block | tests in chip.yaml | RTL | gate level | precisions and what they run |
|---|---|---|---|---|
| compute unit (`chip/examples/moe_unit`) | 24 | 16 | 8 | tapes at 2, 4, 8 bits (MATVEC and expert forward sequences); NV = 4 and NV = 8 registers; 7 width sweeps (P = 8 to 128); 7 start scenarios at RTL and the same 7 at gate level, plus the main bench at gate level |
| width sweeps (`moe_unit_p32`, `moe_unit_p128`) | 1 + 1 | 1 + 1 | 0 | the sweep bench on the wrapper at P = 32 and P = 128 |
| tile (`chip/examples/moe_tile`) | 49 | 44 | 5 | allocations `b2`, `b4`, `b8`, `mixed`; 44 RTL tapes (8 directed, 2 mixed-image, 2 CONFIG-switch, 32 real: 4 allocations x 2 routers x pf 0, 1 x 2 tiles); 5 gate-level tests (a subset: 2, 4, 8 bits and the mixed allocation) |
| control die (`chip/examples/moe_ctrl`) | 60 | 40 | 20 | 21 die benches at RTL (16 combinations of b2, b4, b8, mixed x uniform, skewed x pf 0, 1; 2 edge runs; 1 restart run; the wrong-tag run; the cycle measurement) and 19 system runs with four real tiles (RTL only); the same 20 die runs at gate level (not the cycle measurement) |

Sources: `chip/examples/moe_unit/chip.yaml`, `moe_unit_p32/chip.yaml`, `moe_unit_p128/chip.yaml`, `moe_tile/chip.yaml`, `moe_ctrl/chip.yaml` (level of each test), and the "Verification" and "Tests in chip.yaml" sections of the three READMEs for what each test runs. The control die README gives "21 RTL tests" and "20 runs at gate level", and "19" system runs; 21 + 19 = 40 RTL tests and 20 gate tests agree with the yaml. The tile README gives "44 RTL tests, 5 gate-level tests". The system run has no gate level.

Golden model and example checks (Python tests, no docker; counted with `grep -c "^def test"` on the file, so this is the count of test functions and not of pytest cases; parametrized tests expand to more cases when pytest runs them):

| file | test functions | what it checks |
|---|---|---|
| `chip/tests/test_moe_model.py` | 63 | the golden model: operations against hand-computed cases and properties, tables, layouts, cache policy, the whole model, committed generated files |
| `chip/tests/test_moe_cache_policy.py` | 26 | LRU, LFU, LFU with ageing and per-layer on hand-written traces, an independent reference on random traces, the policy report |
| `chip/tests/test_moe_alloc.py` | 20 | precision per expert record: header word, packed images, index table, b2, b4, b8, mixed and usage allocations, bit-exactness of mixed runs, word accounting, the mixed report |
| `chip/tests/test_moe_unit_example.py` | 12 | unit and sweeps: tapes equal the generator output, `icflow check`, wrapper ports, no `signed` port, the mutation list applies |
| `chip/tests/test_moe_tile_example.py` | 13 | tile: tapes, program ROM equal to the firmware, `icflow check`, the mutation list applies |
| `chip/tests/test_moe_ctrl_example.py` | 19 | control die: tapes, coverage facts, `icflow check`, mutation list, port list of the note |
| total | 153 | 63 + 26 + 20 = 109 for the golden model; 12 + 13 + 19 = 44 for the examples |

Source: `grep -c "^def test"` on each file; the descriptions are the first lines of each file. Some of the example tests are slow tests that need the tool container (stated in the docstring of each example test file); the counts above include them.

### 11.8 Changes to `icflow`, and what the flow got wrong

Nothing in `chip/src/icflow/` mentions these examples. Each change is a generic, documented feature with a test (`docs/chip-yaml.md`, `docs/chip-flow.md`, `chip/tests/`).

| commit | change | why it is generic |
|---|---|---|
| e83ba55, 8cc14b7 | `sources`, `tests[].bench`, `tests[].data` and `tests[].extra_sources` may reach sibling folders of the project inside the workspace folder (`../other/rtl/*.v`); the workspace folder is mounted at `/workspace`; the plusarg `{workspace}`; include files (`-I`, `VERILOG_INCLUDE_DIRS`) are found next to the bench, the project and the sources and count for the project hash | any project that shares a block with another one needs it (here the tile shares `rv32i_core` and `moe_unit` by path instead of copying them) |
| 1f8c37d | `pnr.antenna_repair_iterations` (a whole number 1 to 20) becomes `GRT_ANTENNA_REPAIR_ITERS` | the antenna repair of the router has a default of 3 iterations that a design with long routes can exhaust |
| a5167bb | `pnr.antenna_repair_margin_pct` (0 to below 100) becomes `GRT_ANTENNA_REPAIR_MARGIN` | the same: the repair on the global route misses the longer wires of the detailed route |

Both `pnr` keys leave the signoff antenna check on: they give the repair more rounds, they do not relax a limit. Neither fixed the tile on sky130A (11.1).

Findings in the flow and the tools, none fixed here (the flow is not part of this work beyond the table above):

- **`signed` output port.** OpenSTA cannot read a `signed` range in the Yosys netlist: the `pnr` stage stops in `OpenROAD.STAPrePNR` with a syntax error. The compute unit's `acc` port is unsigned for that reason (a fast test guards it). The error text does not name the port.
- **An unreset register can show X at gate level on one cell mapping and not on another.** The unreset `ws_q` of the unit made the first RES byte of the tile unknown only on the gf180mcuD netlist (the incrementer carry stayed in the cone of the load). The RTL simulation and sky130A were clean. The fix is in the RTL (reset of every control and address register of the unit, with a start-up bench on RTL and netlist, 9f260bb); a gate-level test at the tile level found it, the unit's own gate-level tests did not.
- **The project hash includes the requirement text.** Editing a sentence of `requirements.yaml` (not a number, not a test) makes every build of the project stale. The unit's R5 text still quotes the old closing points of 54 and 38 ns for that reason (README of the unit); rewording it needs a rebuild.
- **Slew and capacitance violations are reported, not gated, in this version of the flow.** The counts are in the table 11.1 (hundreds to thousands per build).
- **The timing repair is tuned at the nominal corner.** The path at the worst corner lengthens as the period grows, so the slack does not follow the period (unit on sky130A, RTL before the reset fix: -5.02 ns at 20 ns, -4.85 at 26, -2.11 at 34, +1.09 at 38, +4.32 at 42), and the period search needs many builds.
- **The antenna repair and the check after detailed routing disagree** (11.1): the repair reaches 0 violations on the global route, then 7 to 11 nets of the tile are over the limit after detailed routing.
- **The `pnr` stage has a fixed limit of 3600 s.** The tile on sky130A needs about 3000 to 3200 s for `pnr` with the default repair and exceeded the limit with a 50 % margin; the same limit applies to every design. There is no key in `chip.yaml` to raise it.
- **A long build and the harness.** A foreground command that runs longer than the tool's timeout is moved to the background and may be stopped after 30 minutes; the builds here (30 to 70 minutes) were run detached, with `nohup`.

## 12. Extrapolation (not a measurement)

**Everything in this section except the rows tagged MEASURED is an extrapolation or an assumption.** The demonstrator is built in 130 nm (sky130A) and 180 nm (gf180mcuD) at clocks of 14 to 16 MHz, with an HBM-less, flash-less test bench for memory. A product needs a modern node, HBM and a package; no part of that was built or measured here. The tables are printed by `uv run python chip/examples/moe_tile/extrapolate.py` (arithmetic only; it decides nothing) and every input has a tag. **The script's `USER` dictionary still holds the earlier reference (`params_total` 671e9, `params_active` 37e9, `layers` 61); the tables below were printed with `params_total = 552e9`, `params_active = 16e9`, `layers = 40` set over it (same code, same other inputs). Set the three values in the script to reproduce them.**

- **MEASURED**: read from `chip/examples/moe_tile/measurements/*.json` (builds of this branch) or computed by the golden model's cache simulator in the run of the script.
- **USER**: a figure given by the product person on 2026-11-26. Not verified here. Checked only for internal consistency: for the reference model of 2026-11-27, 8.0 GB per token at 4 bits is 16 G active parameters x 0.5 byte; 2.4 TB/s at 300 token/s is 8.0 GB x 300; the backbone is 552 G x 0.5 byte = 276 GB at 4 bits and 172.5 GB at 2.5 bits; they agree. (The figures of the earlier reference, 671 G and 37 G, were checked the same way: 18.5 GB per token, 335 GB and 210 GB.)
- **THIRD-PARTY**: a figure about the reference model read from the third-party pages listed under the table of 12.2 (Hugging Face model page, the arXiv paper, the vLLM and NVIDIA NeMo pages). The official model card was not opened for this note. Not verified.
- **EST**: an estimate of the author of this note, with the source named. Not verified: the environment of this run has no access to price lists or data sheets, so the EST values come from the author's recollection of public figures and **must be checked before any decision**.

The product architecture and its model at the real dimensions of the reference model are in `docs/moe-product.md`.

### 12.1 Product target and how the demonstrator maps to it

The goal (section 1): a local, single-user LLM, **the highest token/s that fits in 3,500 USD of total cost** (cost of the finished unit, not selling price), with HBM as the fast tier, SRAM only where strictly necessary, and flash for capacity and start-up. 300 token/s is a reference point, not the target. The demonstrator's levels map as follows (details in section 1): the slow memory of a tile (serial, `25 + 8n` cycles per read, note 7) stands for the flash tier; the fast-memory slots of a tile (flip-flops, 2 x 258 words) stand for HBM, where a product keeps the weights of the experts that are resident; a tile stands for one compute stack under an HBM stack; the control die stands for the routing and cache-management logic. The lanes of the unit (P) are the product's multiply-accumulate lanes: one lane consumes one weight bit per cycle, so P lanes at a clock `f` read `P x f / 8` bytes per second from the fast tier. Three consequences, used below: the lanes needed for a token rate follow from the weight bytes per token; the compute area is small against the memory cost; and what limits the product is the memory, not the arithmetic.

### 12.2 Inputs

| input | value | tag and source |
|---|---|---|
| reference model | DeepSeek-V4.1-Flash (checkpoint -1017), MIT licence. Backbone 552 G parameters, MoE, 40 layers (20 causal encoder + 20 decoder), hidden dimension 5120, per MoE layer 384 routed experts + 1 shared expert, 6 routed experts per token. Active parameters per token: 16 G in decode, 8 G in prefill. Hugging Face lists 763 G parameters in total, which includes a 32-layer vision tower (about 15 G by difference: 763 - 552 - 196; not used for text and not counted here) | USER chose the model on 2026-11-27; the figures are THIRD-PARTY: https://huggingface.co/deepseek-ai/DeepSeek-V4.1-Flash , https://arxiv.org/html/2609.19969v1 , https://recipes.vllm.ai/deepseek-ai/DeepSeek-V4.1-Flash , https://docs.nvidia.com/nemo/automodel/model-coverage/large-language-models/deepseek-ai/deepseek-v41-flash |
| Engram | 196 G more parameters in two token-dependent N-gram lookup tables (layers 1 and 14), read sparsely by lookup; 183.1 GiB at FP8 (= 196.6 GB) | THIRD-PARTY (same pages) |
| not known | the expert intermediate dimension; how many of the 16 G active parameters are the same on every token (attention, shared expert, router); the Engram table dimensions and the lookups per token; which weights the 8 G of prefill are | not in the sources read; **not assumed**, see 12.6 |
| flash latency and rate of small reads (for Engram only) | about 80 us per 4 KiB random read at queue depth 1, about 1.0 M reads/s at high queue depth | EST (recollection of NVMe data sheets, not checked); the flash model of 12.4 has no latency |
| HBM3E stack | 36 GB, 1.18 TB/s, 400 / 450 / 500 USD (low / mid / high) | USER |
| HBM4 stack | 36 GB, 2.05 TB/s, 600 USD | USER |
| package (interposer, assembly) | 500 / 800 / 1100 USD (the midpoint 800 is the author's choice) | USER (published figures are for datacenter-size packages; none found for a small one) |
| board, power, flash, enclosure, assembly | 400 USD | USER |
| usable share of the HBM bandwidth | 80 % | USER |
| budget | 3,500 USD total cost | USER |
| capacity tier (flash) | 14 GB/s sequential read, one PCIe 5.0 x4 NVMe SSD | EST: the data sheets of such drives quote about 12 to 14 GB/s for large reads; the experts are large chunks |
| lane area | measured cell area per lane of the P = 128 unit on sky130A: 2332 um2 | MEASURED (synthesis, 11.2) |
| node scaling of the logic | density gain 129 x over sky130A (a NAND2 of 3.75 um2 in sky130_fd_sc_hd, MEASURED from the PDK, against 0.029 um2 for an N5-class process at about 138 million transistors per mm2 and 4 transistors per NAND2) | EST for the N5 figure; the ratio is arithmetic |
| die overhead | 1 / 0.62 (placed utilization 0.59 to 0.62 in the builds) | MEASURED |
| clock of the product logic | 1.0 GHz | EST, and a design target: no measurement here supports it (the demonstrator closes at 14 to 16 MHz in 130 nm and 180 nm). Lanes needed are inversely proportional to it |
| silicon price | 0.35 USD per mm2 (a wafer of 17,000 USD, about 60,000 mm2 usable, yield 0.8) | EST: public estimates for an N5-class wafer |
| lane utilization | 128 / 138 = 0.93 at 4 bits | MEASURED (an expert of 256 MAC takes 138 busy cycles; ideal 128) |
| hit-rate curve of the capacity tier | LRU, no prefetch: the golden cache simulator on 4-record tiles with 1 to 4 slots, uniform and Zipf routing, 2000 tokens, seed 1, reused as the shape of the curve against the share of the model that is resident | MEASURED on the tiny model; see the limit in 12.5 |
| per-expert precision mix | 4.5 bits per expert on average (2, 4, 8, 4 bits) | MEASURED allocation of the demonstrator (11.5); a model with a different mix has another average |
| 2.5 bits on average | 172.5 GB for the backbone (552 G x 2.5 / 8; the user's earlier figure of 210 GB was for 671 G) | USER (published per-expert allocations on a different model; a reference, not our measurement; whether it holds for this model is unknown) |

### 12.3 What the measured clock gives

The same lane arithmetic at the clock the demonstrator closes at (no assumption on the node or on HBM) shows why the numbers below depend on a modern node. A lane does one MAC in `bits` cycles. Lanes needed = active parameters x bits x token/s / (clock x utilization) = `16e9 x 4 x S / (16.1e6 x 0.9275)`, with S the token/s (the table is printed by `demo_lanes_table` with the 16 G active parameters of the new reference model):

| PDK | clock MHz (unit P=8) | token/s target | bits | lanes needed | cell area at the measured node mm2 (P = 128 area per lane) |
|---|---|---|---|---|---|
| sky130A | 16.1 | 1 | 4 | 4278.0 | 10 |
| sky130A | 16.1 | 300 | 4 | 1.28 M | 2993 |
| gf180mcuD | 16.1 | 1 | 4 | 4278.0 | 32 |
| gf180mcuD | 16.1 | 300 | 4 | 1.28 M | 9532 |

At 16.1 MHz a single token per second at 4 bits needs about 4.3 thousand lanes (10 mm2 of sky130A cells, 32 mm2 on gf180mcuD, as measured at P = 128); 300 token/s needs 1.28 million lanes, about 3,000 mm2 of 130 nm cells. So the speed of a 130 nm or 180 nm version of this design is far below the target, whatever the lane count one could afford. This is about the arithmetic only, not memory. (With the old 37 G reference the same table needed 9.9 thousand lanes and 6,900 mm2: the 16 G active parameters of the new reference model cut the lanes per token/s by 2.3 times.)

### 12.4 Cost-constrained sizing: HBM3E x 3, 4, 5 and HBM4 x 2, 3

For each configuration: the capacity and bandwidth of the stacks; the share of the reference model that fits in HBM; the speed if every weight were in HBM (bandwidth at 80 %); the speed when the rest of the model comes from the capacity tier at the hit rate of the measured cache curve; the lanes and the logic silicon area needed to keep up with the HBM (at 1 GHz, 129 x density); the hit rate the capacity tier needs to reach 10, 30 and 100 token/s; and the total cost (the mid price, then the low and high price with the low and high package, as a range). A configuration marked "(over)" costs more than 3,500 USD at the mid price. The rows are for the model as a whole at the precision in the title (4 bits for every expert, the measured mix of 4.5 bits, or 2.5 bits); routing is uniform or Zipf 1 (a skewed, more cache-friendly pattern).

**Inputs that come from builds or simulation (MEASURED):**

| width P (VL) | PDK | cell area um2 (synth) | area per lane um2 | flip-flops |
|---|---|---|---|---|
| 8 | sky130A | 44295 | 5537 | 582 |
| 32 | sky130A | 79578 | 2487 | 1096 |
| 128 | sky130A | 298488 | 2332 | 4172 |
| 8 | gf180mcuD | 152639 | 19080 | 582 |
| 32 | gf180mcuD | 277482 | 8671 | 1096 |
| 128 | gf180mcuD | 950686 | 7427 | 4172 |

Hit rate against the share of records that fit (4 records per tile; LRU, no prefetch, 2000 tokens, seed 1):

| share of records resident | uniform | zipf 1 | zipf 2 |
|---|---|---|---|
| 0.25 | 0.161 | 0.185 | 0.175 |
| 0.50 | 0.438 | 0.556 | 0.746 |
| 0.75 | 0.713 | 0.825 | 0.926 |
| 1.00 | 0.998 | 0.998 | 0.998 |

**4 bits for every expert, uniform routing** (model 276 GB, 8.0 GB read per token; lanes of the P = 128 unit, sky130A areas scaled to the assumed node, 1.0 GHz)

| configuration | capacity GB | bandwidth TB/s | share of model in HBM | hit rate | token/s if all weights were in HBM | token/s (HBM and flash) | limited by | lanes to keep up with the HBM | logic silicon mm2 | hit rate needed for 10 / 30 / 100 token/s | total cost USD (mid; low to high) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HBM3E x3 | 108 | 3.54 | 0.39 | 0.32 | 354 | 2.6 | flash/hit rate | 24 k | 0.71 | 0.8250 / 0.9417 / 0.9825 | 2550 (2100 to 3000) |
| HBM3E x4 | 144 | 4.72 | 0.52 | 0.46 | 472 | 3.3 | flash/hit rate | 33 k | 0.95 | 0.8250 / 0.9417 / 0.9825 | 3000 (2500 to 3500) |
| HBM3E x5 | 180 | 5.90 | 0.65 | 0.61 | 590 | 4.4 | flash/hit rate | 41 k | 1.19 | 0.8250 / 0.9417 / 0.9825 | 3450 (2900 to 4000) |
| HBM4 x2 | 72 | 4.10 | 0.26 | 0.17 | 410 | 2.1 | flash/hit rate | 28 k | 0.82 | 0.8250 / 0.9417 / 0.9825 | 2400 (2100 to 2700) |
| HBM4 x3 | 108 | 6.15 | 0.39 | 0.32 | 615 | 2.6 | flash/hit rate | 42 k | 1.24 | 0.8250 / 0.9417 / 0.9825 | 3000 (2700 to 3300) |

**4 bits for every expert, zipf 1 routing** (model 276 GB, 8.0 GB read per token; lanes of the P = 128 unit, sky130A areas scaled to the assumed node, 1.0 GHz)

| configuration | capacity GB | bandwidth TB/s | share of model in HBM | hit rate | token/s if all weights were in HBM | token/s (HBM and flash) | limited by | lanes to keep up with the HBM | logic silicon mm2 | hit rate needed for 10 / 30 / 100 token/s | total cost USD (mid; low to high) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HBM3E x3 | 108 | 3.54 | 0.39 | 0.39 | 354 | 2.9 | flash/hit rate | 24 k | 0.71 | 0.8250 / 0.9417 / 0.9825 | 2550 (2100 to 3000) |
| HBM3E x4 | 144 | 4.72 | 0.52 | 0.58 | 472 | 4.2 | flash/hit rate | 33 k | 0.95 | 0.8250 / 0.9417 / 0.9825 | 3000 (2500 to 3500) |
| HBM3E x5 | 180 | 5.90 | 0.65 | 0.72 | 590 | 6.2 | flash/hit rate | 41 k | 1.19 | 0.8250 / 0.9417 / 0.9825 | 3450 (2900 to 4000) |
| HBM4 x2 | 72 | 4.10 | 0.26 | 0.20 | 410 | 2.2 | flash/hit rate | 28 k | 0.82 | 0.8250 / 0.9417 / 0.9825 | 2400 (2100 to 2700) |
| HBM4 x3 | 108 | 6.15 | 0.39 | 0.39 | 615 | 2.9 | flash/hit rate | 42 k | 1.24 | 0.8250 / 0.9417 / 0.9825 | 3000 (2700 to 3300) |

**the measured mixed allocation (4.5 bits per expert on average), uniform routing** (model 310 GB, 9.0 GB read per token; lanes of the P = 128 unit, sky130A areas scaled to the assumed node, 1.0 GHz)

| configuration | capacity GB | bandwidth TB/s | share of model in HBM | hit rate | token/s if all weights were in HBM | token/s (HBM and flash) | limited by | lanes to keep up with the HBM | logic silicon mm2 | hit rate needed for 10 / 30 / 100 token/s | total cost USD (mid; low to high) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HBM3E x3 | 108 | 3.54 | 0.35 | 0.27 | 315 | 2.1 | flash/hit rate | 24 k | 0.71 | 0.8444 / 0.9481 / 0.9844 | 2550 (2100 to 3000) |
| HBM3E x4 | 144 | 4.72 | 0.46 | 0.40 | 420 | 2.6 | flash/hit rate | 33 k | 0.95 | 0.8444 / 0.9481 / 0.9844 | 3000 (2500 to 3500) |
| HBM3E x5 | 180 | 5.90 | 0.58 | 0.53 | 524 | 3.3 | flash/hit rate | 41 k | 1.19 | 0.8444 / 0.9481 / 0.9844 | 3450 (2900 to 4000) |
| HBM4 x2 | 72 | 4.10 | 0.23 | 0.15 | 364 | 1.8 | flash/hit rate | 28 k | 0.82 | 0.8444 / 0.9481 / 0.9844 | 2400 (2100 to 2700) |
| HBM4 x3 | 108 | 6.15 | 0.35 | 0.27 | 547 | 2.1 | flash/hit rate | 42 k | 1.24 | 0.8444 / 0.9481 / 0.9844 | 3000 (2700 to 3300) |

**the measured mixed allocation (4.5 bits per expert on average), zipf 1 routing** (model 310 GB, 9.0 GB read per token; lanes of the P = 128 unit, sky130A areas scaled to the assumed node, 1.0 GHz)

| configuration | capacity GB | bandwidth TB/s | share of model in HBM | hit rate | token/s if all weights were in HBM | token/s (HBM and flash) | limited by | lanes to keep up with the HBM | logic silicon mm2 | hit rate needed for 10 / 30 / 100 token/s | total cost USD (mid; low to high) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HBM3E x3 | 108 | 3.54 | 0.35 | 0.33 | 315 | 2.3 | flash/hit rate | 24 k | 0.71 | 0.8444 / 0.9481 / 0.9844 | 2550 (2100 to 3000) |
| HBM3E x4 | 144 | 4.72 | 0.46 | 0.50 | 420 | 3.1 | flash/hit rate | 33 k | 0.95 | 0.8444 / 0.9481 / 0.9844 | 3000 (2500 to 3500) |
| HBM3E x5 | 180 | 5.90 | 0.58 | 0.64 | 524 | 4.3 | flash/hit rate | 41 k | 1.19 | 0.8444 / 0.9481 / 0.9844 | 3450 (2900 to 4000) |
| HBM4 x2 | 72 | 4.10 | 0.23 | 0.17 | 364 | 1.9 | flash/hit rate | 28 k | 0.82 | 0.8444 / 0.9481 / 0.9844 | 2400 (2100 to 2700) |
| HBM4 x3 | 108 | 6.15 | 0.35 | 0.33 | 547 | 2.3 | flash/hit rate | 42 k | 1.24 | 0.8444 / 0.9481 / 0.9844 | 3000 (2700 to 3300) |

**2.5 bits on average (the user's reference from published results, not our measurement), uniform routing** (model 172 GB, 5.0 GB read per token; lanes of the P = 128 unit, sky130A areas scaled to the assumed node, 1.0 GHz)

| configuration | capacity GB | bandwidth TB/s | share of model in HBM | hit rate | token/s if all weights were in HBM | token/s (HBM and flash) | limited by | lanes to keep up with the HBM | logic silicon mm2 | hit rate needed for 10 / 30 / 100 token/s | total cost USD (mid; low to high) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HBM3E x3 | 108 | 3.54 | 0.63 | 0.58 | 566 | 6.6 | flash/hit rate | 24 k | 0.71 | 0.7200 / 0.9067 / 0.9720 | 2550 (2100 to 3000) |
| HBM3E x4 | 144 | 4.72 | 0.83 | 0.81 | 755 | 14.7 | flash/hit rate | 33 k | 0.95 | 0.7200 / 0.9067 / 0.9720 | 3000 (2500 to 3500) |
| HBM3E x5 | 180 | 5.90 | 1.00 | 1.00 | 944 | 944.0 | HBM bandwidth | 41 k | 1.19 | 0.7200 / 0.9067 / 0.9720 | 3450 (2900 to 4000) |
| HBM4 x2 | 72 | 4.10 | 0.42 | 0.35 | 656 | 4.3 | flash/hit rate | 28 k | 0.82 | 0.7200 / 0.9067 / 0.9720 | 2400 (2100 to 2700) |
| HBM4 x3 | 108 | 6.15 | 0.63 | 0.58 | 984 | 6.6 | flash/hit rate | 42 k | 1.24 | 0.7200 / 0.9067 / 0.9720 | 3000 (2700 to 3300) |

**2.5 bits on average (the user's reference from published results, not our measurement), zipf 1 routing** (model 172 GB, 5.0 GB read per token; lanes of the P = 128 unit, sky130A areas scaled to the assumed node, 1.0 GHz)

| configuration | capacity GB | bandwidth TB/s | share of model in HBM | hit rate | token/s if all weights were in HBM | token/s (HBM and flash) | limited by | lanes to keep up with the HBM | logic silicon mm2 | hit rate needed for 10 / 30 / 100 token/s | total cost USD (mid; low to high) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| HBM3E x3 | 108 | 3.54 | 0.63 | 0.69 | 566 | 9.1 | flash/hit rate | 24 k | 0.71 | 0.7200 / 0.9067 / 0.9720 | 2550 (2100 to 3000) |
| HBM3E x4 | 144 | 4.72 | 0.83 | 0.88 | 755 | 24.0 | flash/hit rate | 33 k | 0.95 | 0.7200 / 0.9067 / 0.9720 | 3000 (2500 to 3500) |
| HBM3E x5 | 180 | 5.90 | 1.00 | 1.00 | 944 | 944.0 | HBM bandwidth | 41 k | 1.19 | 0.7200 / 0.9067 / 0.9720 | 3450 (2900 to 4000) |
| HBM4 x2 | 72 | 4.10 | 0.42 | 0.43 | 656 | 4.9 | flash/hit rate | 28 k | 0.82 | 0.7200 / 0.9067 / 0.9720 | 2400 (2100 to 2700) |
| HBM4 x3 | 108 | 6.15 | 0.63 | 0.69 | 984 | 9.1 | flash/hit rate | 42 k | 1.24 | 0.7200 / 0.9067 / 0.9720 | 3000 (2700 to 3300) |

### 12.4.1 Model size, bytes per token, and whether the backbone fits

Sizes of the backbone (552 G parameters) and bytes read per token (decode: 16 G active; prefill: 8 G active) at each bit width: `parameters x bits / 8`. Prefill bytes per token are what one token would read if it were processed alone; a prompt is processed in chunks, and a chunk reads the weights once for all of its tokens, so the real prefill traffic per token is lower (and the lanes, not the memory, limit it; see 12.4.3).

| bits per weight | backbone GB (552 G x bits / 8) | decode GB per token (16 G x bits / 8) | prefill GB per token, unbatched (8 G x bits / 8) |
|---|---|---|---|
| 8 | 552 | 16.0 | 8.0 |
| 4.5 (measured mix, 11.5) | 310.5 | 9.0 | 4.5 |
| 4 | 276 | 8.0 | 4.0 |
| 2.5 (user reference) | 172.5 | 5.0 | 2.5 |
| 2 | 138 | 4.0 | 2.0 |

Fit, speed and limit per configuration (cost from the cost model of the script: mid prices; the HBM columns count 1 GB = 1e9 bytes as the script does; KV cache, activations and the 15 G parameters of the vision tower (763 G - 552 G - 196 G, by difference; not needed for text) are **not** reserved in the capacity). Token/s is uniform routing / Zipf 1 routing where the backbone does not fit (flash tier at 14 GB/s, hit rate from the curve above); where it fits, one number: the HBM bandwidth ceiling (80 % of the bandwidth), set by `bytes per token / (0.8 x bandwidth)`. Example, HBM3E x 5 at 2.5 bits: `0.8 x 5.9 TB/s / 5.0 GB = 944 token/s`.

| configuration | capacity GB | total cost USD (mid; low to high) | highest average bits that fit: capacity x 8 / 552 | 4 bits: 276 GB | 4.5 bits: 310.5 GB | 2.5 bits: 172.5 GB | 2 bits: 138 GB |
|---|---|---|---|---|---|---|---|
| HBM3E x3 | 108 | 2550 (2100 to 3000) | 1.57 | no: 2.6 / 2.9 (flash) | no: 2.1 / 2.3 (flash) | no: 6.6 / 9.1 (flash) | no: 14.0 / 22.9 (flash) |
| HBM3E x4 | 144 | 3000 (2500 to 3500) | 2.09 | no: 3.3 / 4.2 (flash) | no: 2.6 / 3.1 (flash) | no: 14.7 / 24.0 (flash) | **fits: 944 (HBM bandwidth)** |
| HBM3E x5 | 180 | 3450 (2900 to 4000) | 2.61 | no: 4.4 / 6.2 (flash) | no: 3.3 / 4.3 (flash) | **fits: 944 (HBM bandwidth)** | **fits: 1180 (HBM bandwidth)** |
| HBM4 x2 | 72 | 2400 (2100 to 2700) | 1.04 | no: 2.1 / 2.2 (flash) | no: 1.8 / 1.9 (flash) | no: 4.3 / 4.9 (flash) | no: 6.5 / 8.3 (flash) |
| HBM4 x3 | 108 | 3000 (2700 to 3300) | 1.57 | no: 2.6 / 2.9 (flash) | no: 2.1 / 2.3 (flash) | no: 6.6 / 9.1 (flash) | no: 14.0 / 22.9 (flash) |

The speed if every weight were in HBM (the "token/s if all weights were in HBM" column of the tables above, the same bandwidth ceiling): at 4 bits 354 / 472 / 590 / 410 / 615 token/s for HBM3E x3 / x4 / x5, HBM4 x2 / x3; at 2.5 bits 566 / 755 / 944 / 656 / 984; at 2 bits 708 / 944 / 1180 / 820 / 1230. The 2-bit column is not in the printed tables (the script run for it used the same code with `bits = 2.0`); 2 bits is the next width below the user's 2.5-bit reference, shown only to mark where HBM3E x4 starts to fit. **No quality or accuracy result at 2 or 2.5 bits exists for this model in this note; the 2.5-bit average is the user's reference from published results on another model.**

### 12.4.2 Engram: an open risk, kept apart from the backbone

Engram is 196 G more parameters in two token-dependent N-gram lookup tables (layers 1 and 14), read by lookup, not by matrix product (third-party sources, see 12.2). The sources give 183.1 GiB at FP8; 183.1 x 2^30 = 196.6 GB, which agrees with 196 G parameters x 1 byte. The table dimensions, the number of lookups per token and the bytes per lookup are **not known** to this note.

Size at the precisions used (`196 G x bits / 8`; whether Engram tolerates fewer than 8 bits is unknown):

| bits | 8 (FP8, as published) | 4.5 | 4 | 2.5 | 2 |
|---|---|---|---|---|---|
| Engram GB | 196 | 110.3 | 98 | 61.3 | 49 |

**Placement 1, on flash.** The flash model of this section is a bandwidth (14 GB/s sequential, large chunks) and has **no latency term**: it was built for experts of hundreds of kilobytes. A lookup is a small random read, so a latency and a rate of small reads are needed. Both are new EST inputs of this subsection (recollection of NVMe data sheets, not checked, as for the other EST values): one 4 KiB random read takes about 80 us at queue depth 1, and a drive at high queue depth does about 1.0 M such reads per second (4.1 GB/s, below the 14 GB/s above). Model: the indices depend only on token ids, so the lookups of both tables are issued together at once; the layer-1 result is needed at once, so nothing hides the wait. `extra time per token = 80 us + L x p / 1.0e6 s` for L lookups per token and p pages per lookup (p = 1 below; a row of the hidden size 5120 at FP8 would be 5 KB, p = 2, which doubles the second term; the row size is unknown). If the second table must wait for the first, the 80 us is paid twice. The baseline is the best case of 12.5, HBM3E x 5 at 2.5 bits with the whole backbone in HBM, 944 token/s, 1.059 ms per token:

| lookups per token L (unknown) | extra ms per token | token/s (one wait) | token/s (two waits) | change against 944 |
|---|---|---|---|---|
| 16 | 0.096 | 866 | 810 | -8 % |
| 64 | 0.144 | 831 | 779 | -12 % |
| 256 | 0.336 | 717 | 678 | -24 % |
| 1024 | 1.104 | 462 | 446 | -51 % |
| 4096 | 4.176 | 191 | 188 | -80 % |

So with Engram on flash, the speed is `1 / (1.059 ms + 0.080 ms + L x p / 1.0e6)`: it is set by L, which is unknown. A few tens of lookups cost about 10 %; thousands make flash the limit. If the backbone does not fit in HBM, the same drive also serves the expert misses and the two loads add. A second drive or a faster random-read tier is not priced.

**Placement 2, in HBM.** Stacks needed = ceil((backbone + Engram) / 36 GB), at the same bit width for both; HBM3E at 450 USD (mid), the 800 USD package and 400 USD other cost unchanged (a package for more than 5 stacks will cost more than the user's range; not modeled, so the totals are a floor). Bandwidth ceiling = `n x 1.18 TB/s x 0.8 / (16 G x bits / 8)`, without the Engram reads (unknown):

| bits (both) | backbone GB | Engram GB | total GB | stacks (backbone alone) | stacks (both) | extra stacks | total cost USD at mid (HBM3E) | ceiling token/s |
|---|---|---|---|---|---|---|---|---|
| 4.5 | 310.5 | 110.3 | 420.8 | 9 | 12 | 3 | 6600 | 1259 |
| 4 | 276 | 98 | 374 | 8 | 11 | 3 | 6150 | 1298 |
| 2.5 | 172.5 | 61.3 | 233.8 | 5 | 7 | 2 | 4350 | 1322 |
| 2 | 138 | 49 | 187 | 4 | 6 | 2 | 3900 | 1416 |

Other combinations: backbone at 2.5 bits and Engram at 8 bits: 172.5 + 196 = 368.5 GB, 11 stacks, 6,150 USD. Largest uniform width at which backbone and Engram together fit in 5 stacks (180 GB): `180 x 8 / (552 + 196) = 1.93 bits`; in 4 stacks 1.54 bits; in 6 stacks (216 GB) 2.31 bits. **No placement of Engram in HBM is inside 3,500 USD at the mid price.** Only 2 bits for both, 6 stacks, at the lowest prices (400 USD per stack, 500 USD package) gives `6 x 400 + 500 + 400 = 3,300 USD`; 7 stacks at the lowest prices is 3,700 USD. So under the budget Engram goes to flash, and its cost in token/s is the table above.

**Open risk.** The Engram lookup count and row size are the largest unknown of this reference model for a flash-based product. They need the official model card (not opened for this note) or a measurement on the checkpoint.

### 12.4.3 Compute: where the lanes limit and where the memory does

Lanes needed = `16 G x bits x S / (f x 0.9275)` at f = 1.0 GHz, silicon = lanes x 2332 um2 / 0.62 / 129 (the script's chain: area per lane of the P = 128 unit, die overhead, node density gain).

- **Lanes that keep up with the HBM do not change with the model.** The HBM sets `S = 0.8 x bandwidth / bytes per token`, and `bytes per token` is proportional to the active parameters, so active parameters cancel: 24 k, 33 k and 41 k lanes for HBM3E x 3, 4, 5 and 28 k and 42 k for HBM4 x 2, 3, 0.71 to 1.24 mm2, the same as the 37 G reference (these columns of the tables did not move). What changed is the token/s those lanes deliver: 2.3 times higher (37 / 16).
- **Lanes for a given decode speed:**

| token/s | 4 bits: lanes | 4 bits: silicon mm2 | 2.5 bits: lanes | 2.5 bits: silicon mm2 |
|---|---|---|---|---|
| 10 | 690 | 0.02 | 431 | 0.013 |
| 30 | 2070 | 0.06 | 1294 | 0.038 |
| 100 | 6900 | 0.20 | 4312 | 0.126 |
| 300 | 20700 | 0.60 | 12938 | 0.377 |

  (Example: 300 token/s at 2.5 bits: `16e9 x 2.5 x 300 / (1.0e9 x 0.9275) = 12,938 lanes`.) At 1 GHz and the assumed node, 300 token/s of decode needs less than 1 mm2 of lanes; the memory limits first, as in the earlier reference.
- **Prefill (8 G active).** With the 41 k lanes sized for HBM3E x 5, compute-limited prompt ingestion is `41 k x 1.0e9 x 0.9275 / (bits x 8e9)` = 1,180 token/s at 4 bits and 1,888 token/s at 2.5 bits, if the weights of a chunk are reused for all its tokens (so that HBM bandwidth is not the limit) and the lane utilization stays at the 0.9275 measured for a single vector (not measured for a batch). Unbatched, the HBM limit is the same number by construction (4 GB per token at 4 bits: `0.8 x 5.9 TB/s / 4 GB = 1,180`). More prefill speed is a matter of more lanes (about 34.5 k lanes per 1,000 token/s at 4 bits, about 1.0 mm2), not of memory. Whether prefill and decode use the same lanes, and what the 8 G prefill parameters are, is not in the sources.
- **Which limits first.** With the whole backbone in HBM: the HBM bandwidth, by the choice of the lane count. With the backbone partly on flash: the flash bandwidth, long before the lanes (2.6 to 24 token/s needs under 2 k lanes).

### 12.5 Result: what gives the most token/s under 3,500 USD, and what limits it

Read from the tables above (reference model DeepSeek-V4.1-Flash, backbone 552 G parameters, 16 G active per token in decode; mid prices, 80 % of the bandwidth, flash at 14 GB/s; Engram not included, see 12.4.2):

- **Affordable configurations.** The costs do not depend on the model: HBM3E x 3, 4, 5 cost 2,550, 3,000 and 3,450 USD; HBM4 x 2 and x 3 cost 2,400 and 3,000 USD. All five are under 3,500 USD at the mid price. The range of each is 2,100 to 4,000 USD: **HBM3E x 5 is over budget at the high end (4,000 USD) and HBM4 x 3 reaches 3,300 USD at most**. The logic silicon is not what costs: 0.7 to 1.2 mm2 (about 0.4 USD).
- **The most token/s under the budget is HBM3E x 5 (3,450 USD at the mid price), and the backbone fits in it at 2.5 bits.** 552 G x 2.5 / 8 = 172.5 GB in 180 GB: all weights of the backbone in HBM, no flash on the token path, **944 token/s** (`0.8 x 5.9 TB/s / 5.0 GB`), limited by the HBM bandwidth. Highest average width that fits in the five configurations: 1.57 bits (HBM3E x 3, HBM4 x 3), 2.09 (HBM3E x 4), 2.61 (HBM3E x 5), 1.04 (HBM4 x 2). The fit leaves 7.5 GB for KV cache and activations (not modeled: the fit is real only if they fit there; 2 bits would leave 42 GB). HBM3E x 4 (3,000 USD) fits the backbone at 2 bits (138 GB in 144 GB) and reaches 944 token/s as well, 450 USD cheaper, with 6 GB left.
- **At the user's precisions that do not fit, the speed falls off a cliff.** HBM3E x 5 at 4 bits (276 GB; 65 % in HBM): 4.4 token/s (uniform) to 6.2 (Zipf 1); at the measured 4.5-bit mix: 3.3 to 4.3. HBM3E x 4 at 2.5 bits (83.5 % in HBM): 14.7 to 24.0. A step of 7.5 GB of weights (172.5 GB against 180 GB) separates 24 token/s from 944. The relation is the one of the earlier reference: time per token in the flash-limited regime is `(1 - hit) x 8.0 GB / 14 GB/s` at 4 bits, so the speed is proportional to the flash bandwidth and to `1 / (1 - hit)`.
- **What limits the speed.** Where the backbone fits: the HBM bandwidth (not the capacity tier, not the compute area: 41 k lanes, 1.19 mm2). Where it does not fit: the capacity tier, that is the hit rate and the 14 GB/s. With Engram on flash, a third limit appears: the lookups, 8 to 80 % of the speed for 16 to 4,096 lookups per token (12.4.2); L is unknown.
- **The hit rate the capacity tier needs** (only where the backbone does not fit): 10 token/s needs 0.825 at 4 bits (0.844 at the 4.5-bit mix, 0.720 at 2.5 bits), 30 token/s needs 0.942 (0.907 at 2.5 bits), 100 token/s needs 0.9825 (0.972 at 2.5 bits). The measured curve gives 0.61 to 0.72 at 4 bits for HBM3E x 5 (share 0.65). Reaching 100 token/s at 4 bits with 180 GB needs 98 % of the expert reads to hit although 65 % of the weights are there: out of reach of anything measured here. A model whose size is below the HBM capacity runs at the bandwidth ceiling: in 180 GB, 360 G parameters at 4 bits, 576 G at 2.5 bits; the 552 G backbone is just under the second.
- **The reference point of 300 token/s** is reached inside 3,500 USD when the backbone fits: HBM3E x 5 at 2.5 bits (944 token/s) and HBM3E x 4 at 2 bits (944 token/s) are above it, with 12.9 k lanes (0.38 mm2) needed at 2.5 bits. At 4 bits all five configurations have a bandwidth ceiling of 354 to 615 token/s, but none fits, and the flash limits them to 2 to 6 token/s. Engram on flash lowers the figure by 8 % (16 lookups) to 24 % (256 lookups) (12.4.2).
- **The earlier reference, recorded.** Until 2026-11-26 the section used a DeepSeek-V3 class model, 671 G parameters and 37 G read per token (335 GB at 4 bits, 210 GB at 2.5 bits, 18.5 and 11.6 GB per token). It did not fit in any configuration, and the best case, HBM3E x 5 at 2.5 bits, reached 7.4 to 12.1 token/s (1.5 to 1.9 at 4 bits); the bandwidth ceiling was 255 token/s at 4 bits and 408 at 2.5 bits. The product person changed the reference on 2026-11-27 to the latest DeepSeek open-weight model, DeepSeek-V4.1-Flash. The backbone is 18 % smaller (552 against 671 G) and the active part is 2.3 times smaller (16 against 37 G), so the same hardware now fits the model at 2.5 bits and runs about 80 times faster than the old best case (944 against 12.1 token/s); Engram, a new 196 G item, takes part of that back.

### 12.6 The assumptions that move the answer most

1. **Whether the backbone fits, and the bit width that decides it.** The speed is 944 token/s with HBM3E x 5 at 2.5 bits and 4 to 6 at 4 bits. 2.5 bits on average is the user's reference from published results on another model; nothing here shows that this model keeps its quality at 2.5 bits or at 2 bits. The 7.5 GB left for the KV cache and activations is not checked; a long context or a larger KV cache can move the model out of HBM and into the cliff of 12.5. The sizes of the active parts that every token reads (attention, shared expert, router; not in the sources) are not pinned in the script's model, which treats all 16 G as subject to a miss; if they are pinned in HBM, the hit rates for the non-fitting cases are better than the tables.
2. **Engram.** 196 G parameters, unknown lookups per token, unknown row size. On flash it costs 8 to 80 % of the speed for 16 to 4,096 lookups per token (assuming 80 us per lookup and 1.0 M reads/s, both EST); in HBM it needs 2 to 3 more stacks (900 to 1,350 USD) and puts every configuration over the budget at the mid price (4,350 USD at best at 2.5 bits). Whether Engram can be quantized below FP8 is unknown.
3. **The third-party figures for the model.** The numbers of 12.2 for the model (552 G, 16 G and 8 G active, 40 layers, 384 + 1 experts, 6 per token, 196 G Engram) come from the pages listed there; the official card was not opened. The split of the 16 G, the expert size and the Engram dimensions are missing. A different active figure moves the speed in inverse proportion.
4. **The capacity tier** (14 GB/s, one drive, and the hit rate). It decides the speed only when the backbone does not fit, but then it decides alone: proportional to the flash bandwidth, and `1 / (1 - hit)`. The hit-rate curve comes from a tiny model whose routing depends only on the token id, with 4 records per tile and 2 of 8 experts read per layer and token (25 %); the new model reads 6 of 384 routed experts per layer (1.6 %), a much sparser pattern (see 12.7).
5. **HBM at the price a small customer pays.** The user's range is 400 to 500 USD per HBM3E stack and about 600 USD per HBM4 stack; HBM at contract price for a small customer is **not confirmed**. Each 100 USD per stack moves the HBM3E x 5 total by 500 USD; at 4,000 USD (high end) the best case is out of budget, and HBM3E x 4 at 2 bits (3,000 USD mid, 3,500 USD at the high end) is the fallback.
6. **The package.** 500 to 1,100 USD in the user's range, 600 USD of spread, more than the whole logic silicon. For the Engram-in-HBM case with 6 to 12 stacks the package will exceed the range. Power and cooling of five HBM stacks are not estimated here.
7. **The process node and the clock of the logic.** The logic area at 1 GHz and 129 x the density of sky130A is 0.7 to 1.2 mm2 for the bandwidth of the stacks, and 0.4 mm2 for 300 token/s at 2.5 bits. Even 100 times that area would cost about 40 USD, so the logic area does not limit the cost for any plausible node or clock (the lane count is proportional to `1 / f`). What is not known is whether a lane array of this size streams from HBM at the stack's interface (1024 bits per stack): a data-path and layout problem, not studied.

### 12.7 Limits: what cannot be concluded from the 130 nm and 180 nm measurements

- **Speed and power of a product.** The demonstrator clocks at 14 to 16 MHz and the power figures are the OpenSTA estimate of a 130 nm or 180 nm netlist at default activity. A 1 GHz logic die in an N5-class process, its power, and a timing closure at that clock were not shown; the lane area is a synthesis area at 130 nm scaled by an assumed density ratio, not a layout at that node.
- **The hit-rate curve.** It is the LRU hit rate of the tiny model (16 expert records, 4 per tile, routing that depends only on the token id) as a function of the resident share. A real model has hundreds of experts per layer and a routing that depends on the context. The curve gives the shape of the argument (what share of the weights fits, and the steep climb of the hit rate only near 100 %), not the number for a real model. 11.4 shows that no policy of those tried beats LRU beyond noise on that model, and 11.3 shows that prefetch costs more cycles and 32 to 64 % more slow-memory words in every pair, so the demonstrator gives no support for a cleverer capacity-tier policy.
- **What the demonstrator does show about the product.** The slow memory dominates the time per token in the demonstrator as the capacity tier does in 12.5: with uniform routing the critical tile spends 33 % (2 bits) to 65 % (8 bits) of the cycles per token waiting for the slow memory (11.3). This agrees in kind, not in size, with the result above.
- **The prices and the node figures** are inputs, not results. The ranking of the configurations changes with the HBM and package price (assumption 2 and 3).
