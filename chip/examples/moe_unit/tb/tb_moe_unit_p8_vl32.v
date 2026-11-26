// The bench of moe_unit_bench.vh on the unit with P = 8 lanes and vectors of 32 elements (RTL only): the tape
// tape_sw_p8_vl32.hex of model/gen_vectors.py. The default unit is covered by tb_moe_unit.v.
`timescale 1ns/1ps
`define BENCH_P 8
`define BENCH_VL 32
`define BENCH_DUT moe_unit #(.P(8), .VL(32))
`define BENCH_TAPE "sw_p8_vl32"
module tb_moe_unit_p8_vl32;
`include "moe_unit_bench.vh"
endmodule
