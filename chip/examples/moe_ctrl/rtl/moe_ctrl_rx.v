// moe_ctrl_rx: receive engine of one link of the control die (docs/moe-tile.md 8; port list: section 9).
//
// Parses the packets a tile sends: RES (type 4: layer, expert, 16 bytes), ROW (type 6: token id, 16 bytes) and ACK
// (type 7, header only). The header bytes are always taken (r = 1). A RES is matched against the two ACTs the sequencer
// has outstanding (tag, layer and expert all equal); a ROW against the EMBED it sent (tag and token id). The 16 payload
// bytes of a matching packet go to a vector register of the unit through the shared write port: a byte is taken only in
// the cycle the sequencer grants the port (r = wr_grant), otherwise the tile keeps it (v, d, l unchanged). Anything
// that does not match, has an unknown type or a wrong length is an error (`ev_err`, one cycle) and is thrown away up to
// its last byte; the engine never stops taking bytes of such a packet, so a bad packet cannot block the link.
//
// Events are one-cycle pulses in the cycle the last byte of a good packet moves.
module moe_ctrl_rx (
    input  wire       clk,
    input  wire       rst_n,
    // link
    input  wire [7:0] d,
    input  wire       v,
    input  wire       l,
    output wire       r,
    // what the sequencer waits for
    input  wire       ma_valid,        // RES for ya expected
    input  wire [3:0] ma_tag,
    input  wire       ma_layer,
    input  wire [2:0] ma_exp,
    input  wire       mb_valid,        // RES for yb expected
    input  wire [3:0] mb_tag,
    input  wire       mb_layer,
    input  wire [2:0] mb_exp,
    input  wire       row_exp,         // ROW expected
    input  wire [3:0] row_tag,
    input  wire [3:0] row_id,
    // payload write request (the byte is `d`)
    output wire       wr_want,
    output wire [2:0] wr_reg,
    output wire [3:0] wr_idx,
    input  wire       wr_grant,
    // events
    output wire       ev_res_a,
    output wire       ev_res_b,
    output wire       ev_row,
    output wire       ev_ack,
    output wire       ev_err
);
    localparam [2:0] T_RES = 3'd4, T_ROW = 3'd6, T_ACK = 3'd7;

    reg [1:0] cnt_q;                   // header byte index 0..2
    reg [2:0] typ_q;
    reg [3:0] tag_q;
    reg [7:0] b1_q;
    reg       pay_q;                   // the 16 payload bytes are being stored
    reg       disc_q;                  // throw bytes away up to the one with l
    reg [3:0] pidx_q;
    reg       dstb_q;                  // RES: the payload is yb

    assign r       = pay_q ? wr_grant : 1'b1;
    assign wr_want = pay_q;
    assign wr_reg  = (typ_q == T_ROW) ? 3'd0 : (dstb_q ? 3'd4 : 3'd3);
    assign wr_idx  = pidx_q;

    wire take    = v & r;
    wire hdr     = ~pay_q & ~disc_q;
    wire at0     = hdr & (cnt_q == 2'd0);
    wire at1     = hdr & (cnt_q == 2'd1);
    wire at2     = hdr & (cnt_q == 2'd2);
    wire typ_ok  = ~d[7] & ((d[6:4] == T_RES) | (d[6:4] == T_ROW) | (d[6:4] == T_ACK));
    wire is_ack0 = at0 & typ_ok & (d[6:4] == T_ACK);

    wire row_match = row_exp & (tag_q == row_tag) & (d == {4'd0, row_id});
    wire a_match   = ma_valid & (tag_q == ma_tag) & (b1_q == {7'd0, ma_layer}) & (d == {5'd0, ma_exp});
    wire b_match   = mb_valid & (tag_q == mb_tag) & (b1_q == {7'd0, mb_layer}) & (d == {5'd0, mb_exp});

    wire pay_last = pay_q & (pidx_q == 4'd15);

    assign ev_ack   = take & is_ack0 & l;
    assign ev_res_a = take & pay_last & l & (typ_q == T_RES) & ~dstb_q;
    assign ev_res_b = take & pay_last & l & (typ_q == T_RES) & dstb_q;
    assign ev_row   = take & pay_last & l & (typ_q == T_ROW);
    assign ev_err   = take & (
        (at0 & ~typ_ok) |                                  // unknown type
        (at0 & typ_ok & (l != (d[6:4] == T_ACK))) |        // l missing or early on the header
        (at1 & l) | (at2 & l) |                            // early l
        (at1 & (typ_q == T_ROW) & ~row_match) |            // ROW that is not expected
        (at2 & ~a_match & ~b_match) |                      // RES that matches no ACT
        (pay_q & (l != (pidx_q == 4'd15))));               // wrong length

    always @(posedge clk) begin
        if (!rst_n) begin
            cnt_q  <= 2'd0;
            pay_q  <= 1'b0;
            disc_q <= 1'b0;
            typ_q  <= 3'd0; tag_q <= 4'd0; b1_q <= 8'd0; pidx_q <= 4'd0; dstb_q <= 1'b0;   // only so that the netlist has no X
        end else if (take) begin
            if (pay_q) begin
                pidx_q <= pidx_q + 4'd1;
                if (pidx_q == 4'd15 || l) begin
                    pay_q  <= 1'b0;
                    cnt_q  <= 2'd0;
                    disc_q <= ~l;                           // too long: discard up to l
                end
            end else if (disc_q) begin
                if (l) begin
                    disc_q <= 1'b0;
                    cnt_q  <= 2'd0;
                end
            end else if (at0) begin
                typ_q <= d[6:4];
                tag_q <= d[3:0];
                if (~typ_ok | l | (d[6:4] == T_ACK)) begin
                    cnt_q  <= 2'd0;
                    disc_q <= ~l & (~typ_ok | (d[6:4] == T_ACK));
                end else begin
                    cnt_q <= 2'd1;
                end
            end else if (at1) begin
                b1_q <= d;
                if (l) begin
                    cnt_q <= 2'd0;
                end else if (typ_q == T_ROW) begin
                    cnt_q  <= 2'd0;
                    pay_q  <= row_match;
                    disc_q <= ~row_match;
                    pidx_q <= 4'd0;
                end else begin
                    cnt_q <= 2'd2;
                end
            end else begin                                  // at2: the expert byte of a RES
                cnt_q <= 2'd0;
                if (~l) begin
                    pay_q  <= a_match | b_match;
                    disc_q <= ~(a_match | b_match);
                    dstb_q <= ~a_match;
                    pidx_q <= 4'd0;
                end
            end
        end
    end
endmodule
