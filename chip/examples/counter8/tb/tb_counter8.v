// Self-checking testbench for counter8. Prints one line, PASS or FAIL, and finishes.
`timescale 1ns/1ps
module tb_counter8;
    reg        clk;
    reg        rst;
    reg        en;
    wire [7:0] count;

    counter8 dut (.clk(clk), .rst(rst), .en(en), .count(count));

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
        if (rst)
            expected <= 8'd0;
        else if (en) begin
            if (expected == 8'd255) wrapped <= 1'b1;
            expected <= expected + 8'd1;
        end
    end

    // Compare on every falling edge, once the first reset has defined both sides.
    always @(negedge clk) begin
        if (checking && (count !== expected))
            errors = errors + 1;
    end

    initial begin
        errors   = 0;
        checking = 1'b0;
        wrapped  = 1'b0;
        rst      = 1'b1;
        en       = 1'b0;
        repeat (3) @(negedge clk);
        checking = 1'b1;             // two reset edges have passed: count and expected are both 0

        rst = 1'b0;
        for (i = 0; i < 1400; i = i + 1) begin
            @(negedge clk);
            en = ((i % 7) != 3);                 // holds now and then
            rst = (i == 600) || (i == 900);      // reset in the middle of a count, with en possibly high
            if (i == 900) en = 1'b1;             // reset wins over enable
        end

        @(negedge clk);
        if (!wrapped) errors = errors + 1;       // the run must have crossed 255 -> 0

        if (errors == 0) $display("PASS");
        else             $display("FAIL");
        $finish;
    end
endmodule
