// Link transmit engine of the tile (docs/moe-tile.md section 8 and 6).
//
// `go` starts a packet of type `typ` (4 RES, 6 ROW, 7 ACK). Byte 0 is {type, tag} with the tag of the received message,
// byte 1 and 2 are the received bytes b1 and b2 (RES: layer and expert; ROW: the token id), then 16 bytes of vector
// register 2 (RES) or 3 (ROW), read through the unit's vector read port (the unit must be idle for the whole packet:
// the MMIO block does not let the firmware start a command before POP, and POP waits for `busy`). An ACK is the header
// byte alone. `l` marks the last byte. d, v and l do not change until the byte moves (a byte moves at the clock edge
// where v and r are both 1).
module moe_tile_tx (
    input  wire       clk,
    input  wire       rst_n,
    output wire [7:0] d,
    output wire       v,
    output wire       l,
    input  wire       r,
    input  wire       go,
    input  wire [2:0] typ,
    input  wire [3:0] tag,
    input  wire [7:0] b1,
    input  wire [7:0] b2,
    output wire [2:0] vr_reg,
    output wire [3:0] vr_idx,
    input  wire [7:0] vr_data,
    output wire       busy
);
    localparam [2:0] T_RES = 3'd4, T_ROW = 3'd6;

    reg        act_q;
    reg [2:0]  typ_q;
    reg [4:0]  cnt_q;

    wire is_res = (typ_q == T_RES);
    wire is_row = (typ_q == T_ROW);
    wire [4:0] first_vec = is_res ? 5'd3 : 5'd2;
    wire [4:0] last_cnt  = is_res ? 5'd18 : (is_row ? 5'd17 : 5'd0);
    wire [4:0] vi        = cnt_q - first_vec;

    assign busy   = act_q;
    assign v      = act_q;
    wire lastb = act_q & (cnt_q == last_cnt);     // the byte in this cycle is the last of the packet
    assign l      = lastb;
    assign vr_reg = is_res ? 3'd2 : 3'd3;
    assign vr_idx = vi[3:0];
    assign d      = (cnt_q == 5'd0) ? {1'b0, typ_q, tag} :
                    (cnt_q == 5'd1) ? b1 :
                    (cnt_q == 5'd2 && is_res) ? b2 : vr_data;

    always @(posedge clk) begin
        if (!rst_n) begin
            act_q <= 1'b0;
            cnt_q <= 5'd0;
            typ_q <= 3'd0;
        end else if (go) begin
            act_q <= 1'b1;
            cnt_q <= 5'd0;
            typ_q <= typ;
        end else if (act_q && r) begin
            if (lastb) act_q <= 1'b0;
            else   cnt_q <= cnt_q + 5'd1;
        end
    end
endmodule
