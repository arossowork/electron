// Start-up scenario of moe_unit (default width): the very first command after reset is a MATVEC (or, with +first=1..4,
// a DOT, SCALE, VADD or LUT, followed by a MATVEC as the second command) on a unit whose registers were never written
// (only the activation register 0 is written, through the vector port). Ports only, so the
// same file runs on the synthesized netlist of each PDK: an unknown (X) in a register that the first command does not
// load, and that the mapping lets into the address, the busy flag or the result, makes it print FAIL (every compare
// is `!==`). Plusargs: +first=<op of the first command, 0 MATVEC (default) or 1 DOT, 2 SCALE, 3 VADD, 4 LUT>,
// +base=<weight base address, default 0>, +b=<2|4|8>, +g=<1|2>, +rows=<1..16>, +sh=<shift>.
// The weight word at address base + i is a fixed function of i, so a wrong or unknown address changes the result.
`timescale 1ns/1ps
module tb_moe_unit_start;
    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst_n = 1'b0;
    reg        cmd_valid = 1'b0;
    reg [2:0]  cmd_op = 0, cmd_a = 0, cmd_b = 0, cmd_d = 0;
    reg [3:0]  cmd_n = 0;
    reg [4:0]  cmd_sh = 0;
    reg [9:0]  cmd_imm = 0;
    reg [1:0]  cmd_prec = 0;
    reg        cmd_g = 0, cmd_keep = 0;
    reg        vw_en = 1'b0;
    reg [2:0]  vw_reg = 0;
    reg [3:0]  vw_idx = 0;
    reg [7:0]  vw_data = 0;
    reg [2:0]  vr_reg = 0;
    reg [3:0]  vr_idx = 0;
    wire       busy;
    wire [7:0] vr_data;
    wire [23:0] acc;
    wire [9:0] wm_addr;
    wire [7:0] wm_data;

    moe_unit dut (
        .clk(clk), .rst_n(rst_n),
        .cmd_valid(cmd_valid), .cmd_op(cmd_op), .cmd_a(cmd_a), .cmd_b(cmd_b), .cmd_d(cmd_d), .cmd_n(cmd_n),
        .cmd_sh(cmd_sh), .cmd_imm(cmd_imm), .cmd_prec(cmd_prec), .cmd_g(cmd_g), .cmd_keep(cmd_keep), .busy(busy),
        .vw_en(vw_en), .vw_reg(vw_reg), .vw_idx(vw_idx), .vw_data(vw_data), .vr_reg(vr_reg), .vr_idx(vr_idx),
        .vr_data(vr_data), .acc(acc), .wm_addr(wm_addr), .wm_data(wm_data));

    integer base, bits, groups, rows, sh, first;
    integer errors = 0;
    task fail;
        input [255:0] what;
        input [31:0] got;
        input [31:0] want;
        begin
            errors = errors + 1;
            if (errors < 10) $display("FAIL %0s: got %0h expected %0h", what, got, want);
        end
    endtask

    // the weight memory: word i (the offset from base) is a hash of i; combinational, X in gives X out
    function [7:0] word;
        input integer i;
        reg [31:0] h;
        begin
            h = (i + 1) * 32'h9E3779B1;
            word = h[31:24] ^ h[15:8];
        end
    endfunction
    assign wm_data = word((wm_addr - base) & 1023);

    // the activation of element i
    function signed [7:0] act;
        input integer i;
        begin
            act = (i * 37 + 11) % 256 - 128;
        end
    endfunction

    function integer sat8;
        input integer v;
        begin
            sat8 = v > 127 ? 127 : (v < -128 ? -128 : v);
        end
    endfunction

    // golden MATVEC row r (bit-plane words, rounding, shift, saturation): the definition of docs/moe-tile.md 3.2/3.3
    function integer row_expected;
        input integer r;
        integer g, j, l, acc_i, s, w;
        begin
            acc_i = (sh == 0) ? 0 : (1 << (sh - 1));
            for (g = 0; g < groups; g = g + 1)
                for (j = 0; j < bits; j = j + 1) begin
                    w = word((r * groups + g) * bits + j);
                    s = 0;
                    for (l = 0; l < 8; l = l + 1) if (w[l]) s = s + act(g * 8 + l);
                    if (j == bits - 1) acc_i = acc_i - (s << j);
                    else               acc_i = acc_i + (s << j);
                end
            row_expected = sat8(acc_i >>> sh);
        end
    endfunction

    task step;
        begin
            @(negedge clk);
        end
    endtask

    integer i, n, cyc;
    reg [31:0] expv;
    integer dsum;
    initial begin
        if (!$value$plusargs("first=%d", first)) first = 0;
        if (!$value$plusargs("base=%d", base)) base = 0;
        if (!$value$plusargs("b=%d", bits)) bits = 2;
        if (!$value$plusargs("g=%d", groups)) groups = 2;
        if (!$value$plusargs("rows=%d", rows)) rows = 8;
        if (!$value$plusargs("sh=%d", sh)) sh = 3;
        rst_n = 1'b0;
        repeat (3) @(negedge clk);
        rst_n = 1'b1;
        step;
        if (busy !== 1'b0) fail("busy after reset", busy, 0);
        if (wm_addr !== 10'd0) fail("wm_addr after reset", wm_addr, 0);
        if (acc !== 24'd0) fail("acc after reset", acc, 0);
        // only register 0 is written (the activations); registers 1..3 stay unknown
        for (i = 0; i < 16; i = i + 1) begin
            vw_en = 1'b1; vw_reg = 3'd0; vw_idx = i; vw_data = act(i);
            step;
        end
        vw_en = 1'b0;
        // the very first command
        if (first != 0) begin
            cmd_valid = 1'b1; cmd_op = first; cmd_a = 3'd0; cmd_b = 3'd0; cmd_d = 3'd1; cmd_n = 15; cmd_sh = 3;
            cmd_imm = (first == 2) ? 10'd3 : 10'd0; cmd_keep = 1'b0;
            step;
            cmd_valid = 1'b0;
            for (cyc = 0; cyc < 17; cyc = cyc + 1) begin
                if (busy !== 1'b1 && busy !== 1'b0) fail("busy unknown", busy, 0);
                step;
            end
            if (busy !== 1'b0) fail("busy after the first command", busy, 0);
            if (^wm_addr === 1'bx) fail("wm_addr unknown while idle", wm_addr, 0);
            for (i = 0; i < 16; i = i + 1) begin
                vr_reg = 3'd1; vr_idx = i;
                #0.1;
                expv = sat8(2 * act(i));
                if (first != 1 && ^vr_data === 1'bx) fail("result byte unknown", vr_data, 0);     // DOT writes ACC only
                if (first == 3 && vr_data !== expv[7:0]) fail("vadd", vr_data, expv[7:0]);
                step;
            end
            if (first == 1) begin
                dsum = 0;
                for (i = 0; i < 16; i = i + 1) dsum = dsum + act(i) * act(i);
                expv = dsum;
                if (acc !== expv[23:0]) fail("dot", acc, expv[23:0]);
            end
        end
        // MATVEC, activations in register 0, result in register 1 (the very first command when first = 0)
        cmd_valid = 1'b1; cmd_op = 3'd0; cmd_a = 3'd0; cmd_d = 3'd1; cmd_n = rows - 1; cmd_sh = sh;
        cmd_imm = base; cmd_prec = (bits == 2) ? 2'd0 : ((bits == 4) ? 2'd1 : 2'd2); cmd_g = (groups == 2);
        step;
        cmd_valid = 1'b0;
        n = rows * groups * bits + 1;
        for (cyc = 0; cyc < n; cyc = cyc + 1) begin
            if (busy !== 1'b1) fail("busy while running", busy, 1);
            if (^wm_addr === 1'bx && cyc < n - 1) fail("wm_addr unknown", wm_addr, 0);
            if (cyc < n - 1 && wm_addr !== ((base + cyc) & 1023)) fail("wm_addr", wm_addr, (base + cyc) & 1023);
            step;
        end
        if (busy !== 1'b0) fail("busy after the last cycle", busy, 0);
        for (i = 0; i < rows; i = i + 1) begin
            vr_reg = 3'd1; vr_idx = i;
            #0.1;
            expv = row_expected(i);
            if (vr_data !== expv[7:0]) fail("vector element", vr_data, expv[7:0]);
            step;
        end
        if (errors == 0) $display("PASS");
        else $display("FAIL %0d errors", errors);
        $finish;
    end
    initial begin
        #1_000_000;
        $display("FAIL watchdog");
        $finish;
    end
endmodule
