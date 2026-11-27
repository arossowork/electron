// Self-checking bench of the control die moe_ctrl with four behavioral tiles (body: moe_ctrl_bench.vh, options in its
// header). It uses ports only, so the same file runs on the routed gate-level netlist. Prints exactly one PASS line at
// the end, or lines starting with FAIL.
`timescale 1ns/1ps
module tb_moe_ctrl;
`include "moe_ctrl_bench.vh"
endmodule
