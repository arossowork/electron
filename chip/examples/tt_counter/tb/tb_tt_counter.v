// Self-checking testbench for tt_um_icflow_counter. Prints one line, PASS or FAIL, and finishes.
// Runs on the RTL and, unchanged, on the synthesized netlist (which has no parameters and no power ports).
`timescale 1ns/1ps
module tb_tt_counter;
    reg  [7:0] ui_in;
    wire [7:0] uo_out;
    reg  [7:0] uio_in;
    wire [7:0] uio_out;
    wire [7:0] uio_oe;
    reg        ena;
    reg        clk;
    reg        rst_n;

    tt_um_icflow_counter dut (.ui_in(ui_in), .uo_out(uo_out), .uio_in(uio_in), .uio_out(uio_out),
                              .uio_oe(uio_oe), .ena(ena), .clk(clk), .rst_n(rst_n));

    // 20 ns period
    initial clk = 1'b0;
    always #10 clk = ~clk;

    // Reference model, updated on the same edge as the DUT. Inputs change on the falling edge only.
    reg [7:0] expected;
    reg       checking;
    reg       wrapped;
    integer   errors;
    integer   i;

    always @(posedge clk) begin
        if (!rst_n)
            expected <= 8'd0;
        else if (ui_in[0]) begin
            if (expected == 8'd255) wrapped <= 1'b1;
            expected <= expected + 8'd1;
        end
    end

    // Compare on every falling edge, once the first reset has defined both sides.
    always @(negedge clk) begin
        if (checking && (uo_out !== expected))
            errors = errors + 1;
        if (checking && (uio_out !== 8'd0 || uio_oe !== 8'd0))      // the bidirectional pins stay inputs
            errors = errors + 1;
    end

    // Watchdog: the run takes about 30 us.
    initial begin
        #1000000;
        $display("FAIL");
        $finish;
    end

    initial begin
        errors   = 0;
        checking = 1'b0;
        wrapped  = 1'b0;
        ui_in    = 8'd0;
        uio_in   = 8'd0;
        ena      = 1'b1;
        rst_n    = 1'b0;
        repeat (3) @(negedge clk);
        checking = 1'b1;             // two reset edges have passed: count and expected are both 0

        rst_n = 1'b1;
        for (i = 0; i < 1400; i = i + 1) begin
            @(negedge clk);
            ui_in  = {7'd0, (i % 7) != 3};           // the enable drops now and then
            uio_in = i[7:0];                         // must not matter
            rst_n  = !((i == 600) || (i == 900));    // reset in the middle of a count, with the enable possibly high
            if (i == 900) ui_in[0] = 1'b1;           // reset wins over the enable
        end

        @(negedge clk);
        if (!wrapped) errors = errors + 1;           // the run must have crossed 255 -> 0

        if (errors == 0) $display("PASS");
        else             $display("FAIL");
        $finish;
    end
endmodule
