// Link receive engine of the tile (docs/moe-tile.md section 8 and 6).
//
// A byte moves at the clock edge where v and r are both 1. Byte 0 of a packet is the header (type, tag), byte 1 and 2
// are kept for the firmware (layer and expert, precision, or token id), bytes 3..18 of an ACT go to vector register 0 of
// the compute unit, one per byte, through the unit's vector port. `l` marks the last byte: it sets `pending`, and
// while `pending` is 1 the engine deasserts r (the backpressure): the next packet is not accepted until the firmware
// writes POP. The length of a packet is not checked here (the sender is trusted; `l` ends the packet).
module moe_tile_rx (
    input  wire       clk,
    input  wire       rst_n,
    input  wire [7:0] d,
    input  wire       v,
    input  wire       l,
    output wire       r,
    output wire       pending,
    output wire [7:0] hdr,
    output wire [7:0] b1,
    output wire [7:0] b2,
    input  wire       pop,
    // vector port of the unit (register 0)
    output wire       vw_en,
    output wire [3:0] vw_idx,
    output wire [7:0] vw_data
);
    reg        pend_q;
    reg [4:0]  cnt_q;
    reg [7:0]  hdr_q, b1_q, b2_q;                 // no reset: the firmware reads them only while `pending`

    assign r       = ~pend_q;
    assign pending = pend_q;
    assign hdr     = hdr_q;
    assign b1      = b1_q;
    assign b2      = b2_q;

    wire take = v & ~pend_q;                      // a byte moves at this edge

    always @(posedge clk) begin
        if (!rst_n) begin
            pend_q <= 1'b0;
            cnt_q  <= 5'd0;
        end else begin
            if (pop) pend_q <= 1'b0;
            if (take) begin
                if (l) begin
                    pend_q <= 1'b1;
                    cnt_q  <= 5'd0;
                end else if (cnt_q != 5'd31) begin
                    cnt_q  <= cnt_q + 5'd1;
                end
            end
        end
    end

    always @(posedge clk) begin
        if (take) begin
            if (cnt_q == 5'd0) hdr_q <= d;
            if (cnt_q == 5'd1) b1_q  <= d;
            if (cnt_q == 5'd2) b2_q  <= d;
        end
    end

    wire [4:0] pidx = cnt_q - 5'd3;
    assign vw_en   = take & (cnt_q >= 5'd3) & (cnt_q <= 5'd18);
    assign vw_idx  = pidx[3:0];
    assign vw_data = d;
endmodule
