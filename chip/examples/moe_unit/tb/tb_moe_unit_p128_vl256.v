// The bench of moe_unit_bench.vh on the unit with P = 128 lanes and vectors of 256 elements (RTL only): the tape
// tape_sw_p128_vl256.hex of model/gen_vectors.py. The default unit is covered by tb_moe_unit.v.
`timescale 1ns/1ps
`define BENCH_P 128
`define BENCH_VL 256
`define BENCH_DUT moe_unit #(.P(128), .VL(256))
`define BENCH_TAPE "sw_p128_vl256"
module tb_moe_unit_p128_vl256;
`include "moe_unit_bench.vh"
endmodule
