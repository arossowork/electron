// Cycles of the control die per layer and phase, with tiles that answer without delay (RTL only: it reads the state of
// the sequencer through the hierarchy). The checks of the bench are the same as in tb_moe_ctrl.v; the numbers are printed
// as `info:` lines before the verdict. Phases (docs/moe-tile.md 4.2): norm = steps 1 to 3 (DOT, normalization factor,
// RSQ lookup, SCALE), router = step 4, top2 = steps 5 and 6 (scan, gate), dispatch = steps 7 and 8 (issue of the ACTs and
// PREFETCHes), collect = wait for the two RES (round trip over the links with a tile that answers at once), sum = step 10.
`timescale 1ns/1ps
module tb_moe_ctrl_cycles;
`define BENCH_CYCLES
`include "moe_ctrl_bench.vh"
    integer c_norm = 0, c_router = 0, c_top2 = 0, c_disp = 0, c_col = 0, c_sum = 0, c_layers = 0;
    always @(posedge clk) if (models_on && rst_n) begin
        case (dut.st_q)
            5'd6, 5'd7, 5'd8, 5'd9, 5'd10, 5'd11, 5'd12: c_norm = c_norm + 1;
            5'd13, 5'd14:                                  c_router = c_router + 1;
            5'd15, 5'd16:                                  c_top2 = c_top2 + 1;
            5'd17, 5'd18, 5'd19, 5'd20:                    c_disp = c_disp + 1;
            5'd21:                                         c_col = c_col + 1;
            5'd22, 5'd23, 5'd24, 5'd25, 5'd26, 5'd27, 5'd28, 5'd29: c_sum = c_sum + 1;
            default: ;
        endcase
        if (dut.st_q == 5'd6) c_layers = c_layers + 1;
    end
    task report_cycles;
        begin
            $display("info: layers %0d; cycles per layer (average): norm %0d.%02d router %0d.%02d top2 %0d.%02d dispatch %0d.%02d collect %0d.%02d sum %0d.%02d",
                c_layers, c_norm / c_layers, (c_norm * 100 / c_layers) % 100, c_router / c_layers, (c_router * 100 / c_layers) % 100,
                c_top2 / c_layers, (c_top2 * 100 / c_layers) % 100, c_disp / c_layers, (c_disp * 100 / c_layers) % 100,
                c_col / c_layers, (c_col * 100 / c_layers) % 100, c_sum / c_layers, (c_sum * 100 / c_layers) % 100);
            $display("info: total per layer %0d.%02d",
                (c_norm + c_router + c_top2 + c_disp + c_col + c_sum) / c_layers,
                ((c_norm + c_router + c_top2 + c_disp + c_col + c_sum) * 100 / c_layers) % 100);
        end
    endtask
endmodule
