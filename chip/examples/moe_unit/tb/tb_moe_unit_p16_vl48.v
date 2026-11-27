// The bench of moe_unit_bench.vh on the unit with P = 16 lanes and vectors of 48 elements (RTL only): the tape
// tape_sw_p16_vl48.hex of model/gen_vectors.py. The default unit is covered by tb_moe_unit.v.
`timescale 1ns/1ps
`define BENCH_P 16
`define BENCH_VL 48
`define BENCH_DUT moe_unit #(.P(16), .VL(48))
`define BENCH_TAPE "sw_p16_vl48"
module tb_moe_unit_p16_vl48;
`include "moe_unit_bench.vh"
endmodule
