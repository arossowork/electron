// The bench of moe_unit_bench.vh on the wrapper module moe_unit_p32 of the project chip/examples/moe_unit_p32
// (P = 32, VL = 32), same tape as tb_moe_unit_p32_vl32.v.
`timescale 1ns/1ps
`define BENCH_P 32
`define BENCH_VL 32
`define BENCH_DUT moe_unit_p32
`define BENCH_TAPE "sw_p32_vl32"
module tb_moe_unit_p32w;
`include "moe_unit_bench.vh"
endmodule
