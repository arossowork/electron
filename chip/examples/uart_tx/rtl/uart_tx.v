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

`ifdef FORMAL
    // Formal properties (the `formal` stage defines FORMAL; synthesis and simulation never see this block).
    // The frame is specified by what the pins do, with a shadow model that counts cycles from the accepted start pulse:
    // `busy` is high for exactly 10 bit times, `tx` is 0 for the start bit, then the 8 data bits least significant bit first,
    // then 1 for the stop bit, and 1 when idle. A start pulse while busy is ignored. The state and counter relations
    // below are what makes the induction step go through.
    localparam F_FRAME = 10 * CLKS_PER_BIT;
    reg        f_past_valid = 1'b0;
    reg        f_active = 1'b0;           // a frame is on the wire
    reg [31:0] f_pos = 32'd0;             // cycles since the frame started
    reg [7:0]  f_data = 8'd0;             // the byte accepted with the start pulse
    wire [31:0] f_bit = f_pos / CLKS_PER_BIT;

    always @(posedge clk) begin
        f_past_valid <= 1'b1;
        if (rst) f_active <= 1'b0;
        else if (!f_active) begin
            if (start) begin f_active <= 1'b1; f_pos <= 32'd0; f_data <= data; end
        end else if (f_pos == F_FRAME - 1) f_active <= 1'b0;
        else f_pos <= f_pos + 32'd1;
    end

    always @(*) if (!f_past_valid) assume(rst);       // the first cycle is a reset
    always @(*) assume(CLKS_PER_BIT >= 2);

    always @(*) if (f_past_valid) begin
        // frame format and busy/ready
        assert(busy == f_active);
        if (!f_active) assert(tx == 1'b1);
        else if (f_bit == 0) assert(tx == 1'b0);
        else if (f_bit <= 8) assert(tx == f_data[f_bit - 1]);
        else assert(tx == 1'b1);
        // state relations (induction)
        assert(state == (!f_active ? IDLE : f_bit == 0 ? START : f_bit <= 8 ? DATA : STOP));
        if (f_active) begin
            assert(cnt == f_pos % CLKS_PER_BIT);
            assert(f_pos < F_FRAME);
            if (f_bit == 0) assert(shreg == f_data);
            if (f_bit >= 1 && f_bit <= 8) begin
                assert(bit_idx == f_bit - 1);
                assert(shreg == (f_data >> (f_bit - 1)));
            end
        end
    end
    // after a reset the transmitter is idle
    always @(posedge clk) if (f_past_valid && $past(rst)) assert(!busy && tx);
    // a frame can be sent (cover) and it ends
    always @(posedge clk) cover(f_past_valid && f_active && f_pos == F_FRAME - 1 && !rst);
`endif
endmodule
