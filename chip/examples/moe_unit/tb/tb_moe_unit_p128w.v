// The bench of moe_unit_bench.vh on the wrapper module moe_unit_p128 of the project chip/examples/moe_unit_p128
// (P = 128, VL = 128), same tape as tb_moe_unit_p128_vl128.v.
`timescale 1ns/1ps
`define BENCH_P 128
`define BENCH_VL 128
`define BENCH_DUT moe_unit_p128
`define BENCH_TAPE "sw_p128_vl128"
module tb_moe_unit_p128w;
`include "moe_unit_bench.vh"
endmodule
