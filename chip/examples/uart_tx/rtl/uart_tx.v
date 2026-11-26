// UART transmitter: 8 data bits, no parity, 1 stop bit (8N1), least significant bit first.
// A one-cycle pulse on `start` while `busy` is low latches `data` and sends one frame.
// Each bit lasts CLKS_PER_BIT clock cycles: clock frequency divided by baud rate.
// The default is 50 MHz / 115200 baud = 434.
module uart_tx #(
    parameter CLKS_PER_BIT = 434
) (
    input  wire       clk,
    input  wire       rst,     // synchronous, active high
    input  wire       start,
    input  wire [7:0] data,
    output reg        tx,
    output wire       busy
);
    localparam [1:0] IDLE  = 2'd0,
                     START = 2'd1,
                     DATA  = 2'd2,
                     STOP  = 2'd3;

    reg [1:0]  state;
    reg [15:0] cnt;       // cycles spent in the current bit
    reg [2:0]  bit_idx;
    reg [7:0]  shreg;

    assign busy = (state != IDLE);

    wire bit_done = (cnt == CLKS_PER_BIT - 1);

    always @(posedge clk) begin
        if (rst) begin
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
                        shreg <= data;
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
endmodule
