// The bench of moe_unit_bench.vh on the unit with P = 32 lanes and vectors of 64 elements (RTL only): the tape
// tape_sw_p32_vl64.hex of model/gen_vectors.py. The default unit is covered by tb_moe_unit.v.
`timescale 1ns/1ps
`define BENCH_P 32
`define BENCH_VL 64
`define BENCH_DUT moe_unit #(.P(32), .VL(64))
`define BENCH_TAPE "sw_p32_vl64"
module tb_moe_unit_p32_vl64;
`include "moe_unit_bench.vh"
endmodule
