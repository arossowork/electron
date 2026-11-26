// Top of the width sweep: moe_unit with P = 128 lanes and vectors of 128 elements (one group), same ports as moe_unit.
module moe_unit_p128 (
    input  wire clk, input wire rst_n,
    input  wire cmd_valid, input wire [2:0] cmd_op, input wire [2:0] cmd_a, input wire [2:0] cmd_b, input wire [2:0] cmd_d,
    input  wire [6:0] cmd_n, input wire [4:0] cmd_sh, input wire [9:0] cmd_imm, input wire [1:0] cmd_prec,
    input  wire cmd_g, input wire cmd_keep, output wire busy,
    input  wire vw_en, input wire [2:0] vw_reg, input wire [6:0] vw_idx, input wire [7:0] vw_data,
    input  wire [2:0] vr_reg, input wire [6:0] vr_idx, output wire [7:0] vr_data,
    output wire [23:0] acc, output wire [9:0] wm_addr, input wire [127:0] wm_data
);
    moe_unit #(.P(128), .VL(128)) u (
        .clk(clk), .rst_n(rst_n), .cmd_valid(cmd_valid), .cmd_op(cmd_op), .cmd_a(cmd_a), .cmd_b(cmd_b), .cmd_d(cmd_d),
        .cmd_n(cmd_n), .cmd_sh(cmd_sh), .cmd_imm(cmd_imm), .cmd_prec(cmd_prec), .cmd_g(cmd_g), .cmd_keep(cmd_keep),
        .busy(busy), .vw_en(vw_en), .vw_reg(vw_reg), .vw_idx(vw_idx), .vw_data(vw_data), .vr_reg(vr_reg),
        .vr_idx(vr_idx), .vr_data(vr_data), .acc(acc), .wm_addr(wm_addr), .wm_data(wm_data));
endmodule
