// Self-checking testbench for tt_um_icflow_uart. Prints one line, PASS or FAIL, and finishes.
// CPB must equal the default CLKS_PER_BIT of tt_um_icflow_uart (the gate-level netlist has no parameter to override).
`timescale 1ns/1ps
`include "icflow_check.vh"
// The clock period comes from chip.yaml (icflow passes ICFLOW_CLOCK_PERIOD_NS); 20 ns when run by hand.
`ifndef ICFLOW_CLOCK_PERIOD_NS
`define ICFLOW_CLOCK_PERIOD_NS 20.0
`endif
module tb_tt_uart;
    localparam CPB = 434;

    reg       clk;
    reg       rst_n;
    reg       start;
    reg [7:0] data;
    wire [7:0] uo_out;
    wire [7:0] uio_out;
    wire [7:0] uio_oe;
    wire      tx   = uo_out[0];
    wire      busy = uo_out[1];

    tt_um_icflow_uart dut (.ui_in(data), .uo_out(uo_out), .uio_in({7'd0, start}), .uio_out(uio_out),
                           .uio_oe(uio_oe), .ena(1'b1), .clk(clk), .rst_n(rst_n));

    // the clock period of chip.yaml
    initial clk = 1'b0;
    always #(`ICFLOW_CLOCK_PERIOD_NS / 2.0) clk = ~clk;

    reg armed = 1'b0;                              // set when reset is released: outputs must be known from then on
    `ICFLOW_NO_X({tx, busy}, armed)

    integer errors;
    integer k;
    reg [7:0] got;

    // Exact timing (R2, R3): sampled on every falling clock edge. Any change of tx inside a frame must come a whole
    // number of bit periods after the previous change, and busy must stay high for exactly 10 bit periods.
    integer run_len;
    integer busy_len;
    reg     prev_tx;
    reg     prev_busy;
    initial begin
        run_len   = 0;
        busy_len  = 0;
        prev_tx   = 1'b1;
        prev_busy = 1'b0;
    end
    always @(negedge clk) begin
        if (rst_n) begin
            if (tx !== prev_tx) begin
                if (prev_busy && (run_len % CPB) != 0) errors = errors + 1;
                run_len = 1;
            end else
                run_len = run_len + 1;
            if (busy === 1'b1)
                busy_len = busy_len + 1;
            else if (prev_busy) begin
                if (busy_len != 10 * CPB) errors = errors + 1;
                busy_len = 0;
            end
        end
        prev_tx   = tx;
        prev_busy = busy;
    end

    // Pulse start for one clock cycle (inputs change on the falling edge).
    task send;
        input [7:0] b;
        begin
            @(negedge clk);
            data  = b;
            start = 1'b1;
            @(negedge clk);
            start = 1'b0;
        end
    endtask

    // Wait for the start bit, then sample each bit in the middle of its period. Counting rising edges from the
    // falling edge of tx: the start bit is centred CPB/2 edges later, every next bit CPB edges after that.
    task receive;
        output [7:0] b;
        integer j;
        begin
            b = 8'd0;
            @(negedge tx);
            repeat (CPB / 2) @(posedge clk);
            if (tx !== 1'b0) errors = errors + 1;       // start bit low
            if (busy !== 1'b1) errors = errors + 1;     // busy during the frame
            for (j = 0; j < 8; j = j + 1) begin
                repeat (CPB) @(posedge clk);
                b[j] = tx;
            end
            repeat (CPB) @(posedge clk);
            if (tx !== 1'b1) errors = errors + 1;       // stop bit high
            if (busy !== 1'b1) errors = errors + 1;     // still busy during the stop bit
        end
    endtask

    task roundtrip;
        input [7:0] b;
        begin
            fork
                send(b);
                receive(got);
            join
            if (got !== b) errors = errors + 1;
            repeat (CPB) @(posedge clk);                // the stop bit ends, then the line idles
            if (busy !== 1'b0) errors = errors + 1;
            if (tx !== 1'b1) errors = errors + 1;
        end
    endtask

    // Watchdog: two frames take about 0.2 ms; anything slower is a hang.
    initial begin
        #(40000 * `ICFLOW_CLOCK_PERIOD_NS);
        $display("FAIL");
        $finish;
    end

    initial begin
        errors = 0;
        rst_n  = 1'b0;
        start  = 1'b0;
        data   = 8'd0;
        repeat (4) @(posedge clk);
        @(negedge clk);
        rst_n = 1'b1;
        armed = 1'b1;
        @(negedge clk);
        if (tx !== 1'b1) errors = errors + 1;           // idle high
        if (busy !== 1'b0) errors = errors + 1;
        if (uo_out[7:2] !== 6'd0 || uio_out !== 8'd0 || uio_oe !== 8'd0) errors = errors + 1;   // unused pins stay quiet

        roundtrip(8'h55);
        roundtrip(8'hA3);
        roundtrip(8'h00);
        roundtrip(8'hFF);

        if (errors == 0) $display("PASS");
        else             $display("FAIL");
        $finish;
    end
endmodule
