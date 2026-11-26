// Self-checking bench of moe_unit, NV = 4 (the default). The bench is in moe_unit_bench.vh; it uses ports only, so the
// same file runs on the routed gate-level netlist. Prints exactly one PASS line at the end, or lines starting with FAIL.
// Plusargs: +datadir=<folder of tape_*.hex> (default data), +quick=1 (only the first part of every tape).
`timescale 1ns/1ps
module tb_moe_unit;
`include "moe_unit_bench.vh"
endmodule
