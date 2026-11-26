// 8-bit up counter with count enable, behind the Tiny Tapeout ports.
// ui_in[0] is the count enable, rst_n (active low) clears the counter, uo_out shows the count.
`default_nettype none

module tt_um_icflow_counter (
    input  wire [7:0] ui_in,    // Dedicated inputs: ui_in[0] = count enable
    output wire [7:0] uo_out,   // Dedicated outputs: the count
    input  wire [7:0] uio_in,   // IOs: input path (unused)
    output wire [7:0] uio_out,  // IOs: output path (unused)
    output wire [7:0] uio_oe,   // IOs: enable path (0 = input)
    input  wire       ena,      // always 1 when the design is powered
    input  wire       clk,      // clock
    input  wire       rst_n     // reset, active low
);
    reg [7:0] count;

    always @(posedge clk) begin
        if (!rst_n)
            count <= 8'd0;
        else if (ui_in[0])
            count <= count + 8'd1;
    end

    assign uo_out  = count;
    assign uio_out = 8'd0;
    assign uio_oe  = 8'd0;

    // List all unused inputs to prevent warnings
    wire _unused = &{ena, ui_in[7:1], uio_in, 1'b0};
endmodule
