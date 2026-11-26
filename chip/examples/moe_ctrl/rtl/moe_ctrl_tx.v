// moe_ctrl_tx: transmit engine of one link of the control die (docs/moe-tile.md 8; port list: section 9).
//
// Takes one message descriptor at a time from the sequencer (type, tag, 4 bits of argument), builds the packet byte by
// byte and drives one byte per cycle on the link (d, v, l; the tile's ready r). A byte moves at the edge where v and r
// are both 1; d, v and l stay unchanged until it moves. The output register is reloaded in the cycle its byte moves, so
// a packet takes one cycle per byte when the tile is ready. A second descriptor can wait in a pending slot while the
// first one is still being sent (messages to one tile keep their order).
//
// Packets (note 8.2): header {1'b0, type, tag}; ACT and PREFETCH: layer, expert (arg[3] = layer, arg[2:0] = expert);
// ACT then 16 payload bytes, which the sequencer reads from the vector register of xn: the engine asks for byte i with
// `px_want`/`px_idx` and gets it in the same cycle it is granted (`px_grant`, `px_data`); CONFIG: the precision value
// (arg[1:0]: 0 -> 2, 1 -> 4, otherwise 8); EMBED: the token id (arg).
module moe_ctrl_tx (
    input  wire       clk,
    input  wire       rst_n,
    // descriptor from the sequencer
    input  wire       i_valid,
    output wire       i_ready,         // the descriptor is taken at the edge where i_valid and i_ready are 1
    input  wire [2:0] i_type,          // 1 ACT, 2 PREFETCH, 3 CONFIG, 5 EMBED
    input  wire [3:0] i_tag,
    input  wire [3:0] i_arg,
    // payload byte of an ACT
    output wire       px_want,
    output wire [3:0] px_idx,
    input  wire       px_grant,
    input  wire [7:0] px_data,
    // link
    output wire [7:0] d,
    output wire       v,
    output wire       l,
    input  wire       r
);
    localparam [2:0] T_ACT = 3'd1, T_PF = 3'd2, T_CFG = 3'd3;

    reg       wb_q;                    // a packet is being built
    reg [2:0] wt_q;
    reg [3:0] wtag_q, warg_q;
    reg [4:0] cnt_q;                   // index of the next byte to load
    reg       pv_q;                    // a descriptor waits
    reg [2:0] pt_q;
    reg [3:0] ptag_q, parg_q;
    reg [7:0] d_q;
    reg       v_q, l_q;

    assign d = d_q;
    assign v = v_q;
    assign l = l_q;

    wire       can_out = ~v_q | r;     // the output register is free or its byte moves at this edge
    wire       act     = (wt_q == T_ACT);
    wire [4:0] len_m1  = act ? 5'd18 : ((wt_q == T_PF) ? 5'd2 : 5'd1);
    wire       is_pay  = (cnt_q >= 5'd3);
    wire       last    = (cnt_q == len_m1);

    assign px_want = wb_q & can_out & is_pay;
    assign px_idx  = cnt_q[3:0] - 4'd3;
    wire   load    = wb_q & can_out & (~is_pay | px_grant);

    reg [7:0] byte_n;
    always @* begin
        case (cnt_q)
            5'd0: byte_n = {1'b0, wt_q, wtag_q};
            5'd1: begin
                if (wt_q == T_CFG)      byte_n = (warg_q[1:0] == 2'd0) ? 8'd2 : ((warg_q[1:0] == 2'd1) ? 8'd4 : 8'd8);
                else if (wt_q == T_PF || act) byte_n = {7'd0, warg_q[3]};
                else                    byte_n = {4'd0, warg_q};
            end
            5'd2:    byte_n = {5'd0, warg_q[2:0]};
            default: byte_n = px_data;
        endcase
    end

    wire w_free = ~wb_q | (load & last);        // the working slot is free after this edge
    assign i_ready = ~pv_q;

    always @(posedge clk) begin
        if (!rst_n) begin
            wb_q <= 1'b0;
            pv_q <= 1'b0;
            v_q  <= 1'b0;
            wt_q <= 3'd0; wtag_q <= 4'd0; warg_q <= 4'd0; cnt_q <= 5'd0;       // reset only so that the netlist has no X
            pt_q <= 3'd0; ptag_q <= 4'd0; parg_q <= 4'd0; d_q <= 8'd0; l_q <= 1'b0;
        end else begin
            if (load) begin
                d_q   <= byte_n;
                v_q   <= 1'b1;
                l_q   <= last;
                cnt_q <= cnt_q + 5'd1;
                if (last) wb_q <= 1'b0;
            end else if (v_q & r) begin
                v_q <= 1'b0;
            end
            if (pv_q & w_free) begin                 // the waiting descriptor becomes the working one
                wb_q   <= 1'b1;
                wt_q   <= pt_q;
                wtag_q <= ptag_q;
                warg_q <= parg_q;
                cnt_q  <= 5'd0;
                pv_q   <= 1'b0;
            end else if (~pv_q & i_valid) begin
                if (w_free) begin
                    wb_q   <= 1'b1;
                    wt_q   <= i_type;
                    wtag_q <= i_tag;
                    warg_q <= i_arg;
                    cnt_q  <= 5'd0;
                end else begin
                    pv_q   <= 1'b1;
                    pt_q   <= i_type;
                    ptag_q <= i_tag;
                    parg_q <= i_arg;
                end
            end
        end
    end
endmodule
