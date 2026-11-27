// The same bench with NV = 8 (RTL only: the netlist has no parameter). Every tape runs twice, once on registers 4..7
// and once on registers 0..3, while the other four registers hold marker bytes that must not change.
`timescale 1ns/1ps
`define BENCH_NV8
`define BENCH_DUT moe_unit #(.NV(8))
module tb_moe_unit_nv8;
`include "moe_unit_bench.vh"
endmodule
