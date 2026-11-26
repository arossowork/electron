// UART transmitter (8N1, least significant bit first) behind the Tiny Tapeout ports.
//   ui_in[7:0]  = the byte to send
//   uio_in[0]   = start: a one-cycle pulse while busy is low latches ui_in and sends one frame
//   uo_out[0]   = tx (idle high)
//   uo_out[1]   = busy (high from the start pulse until the stop bit ends)
//   rst_n       = synchronous reset, active low
// Each bit lasts CLKS_PER_BIT clock cycles: clock frequency divided by baud rate.
// The default is 50 MHz / 115200 baud = 434.
`default_nettype none

module tt_um_icflow_uart #(
    parameter CLKS_PER_BIT = 434
) (
    input  wire [7:0] ui_in,    // Dedicated inputs: the byte to send
    output wire [7:0] uo_out,   // Dedicated outputs: uo_out[0] = tx, uo_out[1] = busy
    input  wire [7:0] uio_in,   // IOs: input path, uio_in[0] = start
    output wire [7:0] uio_out,  // IOs: output path (unused)
    output wire [7:0] uio_oe,   // IOs: enable path (0 = input)
    input  wire       ena,      // always 1 when the design is powered
    input  wire       clk,      // clock
    input  wire       rst_n     // reset, active low
);
    localparam [1:0] IDLE  = 2'd0,
                     START = 2'd1,
                     DATA  = 2'd2,
                     STOP  = 2'd3;

    reg [1:0]  state;
    reg [15:0] cnt;       // cycles spent in the current bit
    reg [2:0]  bit_idx;
    reg [7:0]  shreg;
    reg        tx;

    wire start = uio_in[0];
    wire busy  = (state != IDLE);
    wire bit_done = (cnt == CLKS_PER_BIT - 1);

    always @(posedge clk) begin
        if (!rst_n) begin
            state   <= IDLE;
            tx      <= 1'b1;
            cnt     <= 16'd0;
            bit_idx <= 3'd0;
            shreg   <= 8'd0;
        end else begin
            case (state)
                IDLE: begin
                    tx <= 1'b1;
                    if (start) begin
                        shreg <= ui_in;
                        cnt   <= 16'd0;
                        tx    <= 1'b0;
                        state <= START;
                    end
                end
                START: begin
                    if (bit_done) begin
                        cnt     <= 16'd0;
                        bit_idx <= 3'd0;
                        tx      <= shreg[0];
                        state   <= DATA;
                    end else
                        cnt <= cnt + 16'd1;
                end
                DATA: begin
                    if (bit_done) begin
                        cnt <= 16'd0;
                        if (bit_idx == 3'd7) begin
                            tx    <= 1'b1;
                            state <= STOP;
                        end else begin
                            bit_idx <= bit_idx + 3'd1;
                            tx      <= shreg[1];
                            shreg   <= {1'b0, shreg[7:1]};
                        end
                    end else
                        cnt <= cnt + 16'd1;
                end
                STOP: begin
                    if (bit_done) begin
                        cnt   <= 16'd0;
                        state <= IDLE;
                    end else
                        cnt <= cnt + 16'd1;
                end
                default: state <= IDLE;
            endcase
        end
    end

    assign uo_out  = {6'd0, busy, tx};
    assign uio_out = 8'd0;
    assign uio_oe  = 8'd0;

    // List all unused inputs to prevent warnings
    wire _unused = &{ena, uio_in[7:1], 1'b0};
endmodule
