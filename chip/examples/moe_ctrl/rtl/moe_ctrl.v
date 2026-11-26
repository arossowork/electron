// moe_ctrl: the control die of the moe-tile demonstrator (docs/moe-tile.md section 4; ports: section 9).
//
// A fixed state machine, not a processor, plus one moe_unit (NV = 8) that does every vector operation. Per token
// (note 4.2): EMBED to tile 0, ROW back into x; per layer: DOT(x,x), normalization factor (iterative: shift the mean
// square right by 2 while it is 64 or more, one cycle per step, which gives the n, q and m6 of 4.2 step 2), RSQ through
// the unit's LUT, xn = SCALE(x, r, 3+q), router MATVEC from the 256-word router memory, top-2 scan with the tie rules,
// gate from the SIG table, ACT to the two owners (a first), PREFETCH of 4.4, collection of the two RES, the two gate
// SCALEs, o = VADD, x = VADD(x, o); after the last layer the 16 bytes of x leave on out_*.
//
// Vector registers of the unit: 0 x, 1 xn (the ACT payload), 2 router logits, 3 ya then ta then o, 4 yb then tb,
// 7 m6 and r (LUT scratch). Command to command takes one idle cycle; the unit is never busy while a link engine reads
// or writes a register (the sequencer starts a unit command only when no RES can be in flight).
//
// One link engine pair (moe_ctrl_tx, moe_ctrl_rx) per tile. The transmit engines read the ACT payload through the
// unit's read port and the receive engines write RES and ROW bytes through its write port; both ports are shared by a
// fixed-priority arbiter (the sequencer's own accesses win), a receive byte is taken only when its port is granted.
module moe_ctrl (
    input  wire        clk,
    input  wire        rst_n,                // synchronous, active low

    // router weight memory: 256 words of 8 bits, layer l uses words 128*l .. 128*l+127 (b = 8 layout, R = 8, G = 2)
    input  wire        cfg_we,
    input  wire [7:0]  cfg_addr,
    input  wire [7:0]  cfg_data,

    // host
    input  wire [1:0]  prec,                 // 0: 2 bits, 1: 4 bits, 2 (and 3): 8 bits; sampled with start
    input  wire        pf_en,                // 1: prefetch on; sampled with start
    input  wire        start,                // pulse, only in `idle`: CONFIG to the four tiles, then wait for four ACK
    input  wire        tok_valid,
    output wire        tok_ready,            // tok_valid and tok_ready at a clock edge take the token
    input  wire [3:0]  tok_id,
    output wire        out_valid,            // 16 bytes of x per token, always ready
    output wire [7:0]  out_data,
    output wire        out_last,
    output wire        idle,                 // waiting for start or for a token
    output wire        err,                  // sticky: a link protocol error (unknown, unmatched or wrong-length packet)

    // links, tile t on bits [8t+7:8t] of the byte buses and bit t of the others
    output wire [31:0] tx_d,                 // to the tiles
    output wire [3:0]  tx_v,
    output wire [3:0]  tx_l,
    input  wire [3:0]  tx_r,
    input  wire [31:0] rx_d,                 // from the tiles
    input  wire [3:0]  rx_v,
    input  wire [3:0]  rx_l,
    output wire [3:0]  rx_r
);
    // ------------------------------------------------------------------ states
    localparam [4:0] S_INIT = 5'd0,  S_CFG  = 5'd1,  S_ACK  = 5'd2,  S_TOK  = 5'd3,  S_EMB  = 5'd4,  S_ROW  = 5'd5,
                     S_DOT  = 5'd6,  S_DOTW = 5'd7,  S_NORM = 5'd8,  S_LUT  = 5'd9,  S_LUTW = 5'd10, S_SCL  = 5'd11,
                     S_SCLW = 5'd12, S_MV   = 5'd13, S_MVW  = 5'd14, S_TOP  = 5'd15, S_GATE = 5'd16, S_DA   = 5'd17,
                     S_DB   = 5'd18, S_PF1  = 5'd19, S_PF2  = 5'd20, S_COL  = 5'd21, S_SA   = 5'd22, S_SAW  = 5'd23,
                     S_SB   = 5'd24, S_SBW  = 5'd25, S_VO   = 5'd26, S_VOW  = 5'd27, S_VX   = 5'd28, S_VXW  = 5'd29,
                     S_OUT  = 5'd30;
    localparam [2:0] T_ACT = 3'd1, T_PF = 3'd2, T_CFG = 3'd3, T_EMB = 3'd5;
    localparam [2:0] OP_MATVEC = 3'd0, OP_DOT = 3'd1, OP_SCALE = 3'd2, OP_VADD = 3'd3, OP_LUT = 3'd4;

    reg [4:0]  st_q;
    reg        layer_q;
    reg [3:0]  tok_q;
    reg [1:0]  prec_q;
    reg        pf_q;
    reg [1:0]  lv_q;                         // last[l] holds a prediction
    reg [2:0]  la0_q, lb0_q, la1_q, lb1_q;   // last[l] = (a, bb)
    reg [1:0]  cfg_i_q;
    reg [3:0]  ack_q;
    reg        row_q, gota_q, gotb_q, pa_q, pb_q, err_q;
    reg [3:0]  seq_q;                        // tag of the next message
    reg [3:0]  tag_a_q, tag_b_q, tag_e_q;
    reg [2:0]  ea_q, eb_q;
    reg [14:0] m_q;                          // mean square, then m6
    reg [2:0]  q_q;
    reg [7:0]  r_q;
    reg [2:0]  ti_q;
    reg signed [8:0] best1_q, best2_q;
    reg [2:0]  a_q, bb_q;
    reg [3:0]  oi_q;
    reg [7:0]  od_q;
    reg        ov_q, ol_q;

    // ------------------------------------------------------------------ the unit and the router memory
    wire        busy;
    // verilator lint_off UNUSEDSIGNAL
    wire [23:0] acc;                         // only bits 18:4 are used (ss <= 2^18)
    wire [9:0]  wm_addr;                     // the router memory has 256 words
    // verilator lint_on UNUSEDSIGNAL
    wire [7:0]  vr_data;
    wire [7:0]  wm_data;

    reg         cmd_v, c_g, c_keep, fsm_vw, fsm_rd, iss_go;
    reg [2:0]   c_op, c_a, c_b, c_d, fsm_rd_reg, iss_type;
    reg [3:0]   c_n, fsm_rd_idx, iss_arg;
    reg [4:0]   c_sh;
    reg [9:0]   c_imm;
    reg [1:0]   c_prec, iss_tile;

    wire        vw_en;
    wire [2:0]  vw_reg;
    wire [3:0]  vw_idx;
    wire [7:0]  vw_data;
    wire [2:0]  vr_reg;
    wire [3:0]  vr_idx;

    moe_unit #(.NV(8)) u_unit (
        .clk(clk), .rst_n(rst_n),
        .cmd_valid(cmd_v), .cmd_op(c_op), .cmd_a(c_a), .cmd_b(c_b), .cmd_d(c_d), .cmd_n(c_n), .cmd_sh(c_sh),
        .cmd_imm(c_imm), .cmd_prec(c_prec), .cmd_g(c_g), .cmd_keep(c_keep), .busy(busy),
        .vw_en(vw_en), .vw_reg(vw_reg), .vw_idx(vw_idx), .vw_data(vw_data),
        .vr_reg(vr_reg), .vr_idx(vr_idx), .vr_data(vr_data),
        .acc(acc), .wm_addr(wm_addr), .wm_data(wm_data));

    // Router memory: 256 bytes of enable flip-flops without reset (the host writes it before `start`).
    wire [2047:0] rm;
    genvar k;
    generate
        for (k = 0; k < 256; k = k + 1) begin : g_rm
            localparam [7:0] KK = k;
            reg [7:0] q;
            always @(posedge clk) begin
                if (cfg_we && cfg_addr == KK) q <= cfg_data;
            end
            assign rm[8*k +: 8] = q;
        end
    endgenerate
    assign wm_data = rm[{wm_addr[7:0], 3'd0} +: 8];

    // ------------------------------------------------------------------ top-2, gate
    wire signed [8:0] v9    = {vr_data[7], vr_data};
    wire              gt1   = v9 > best1_q;
    wire              gt2   = v9 > best2_q;
    wire signed [9:0] dlt   = {best1_q[8], best1_q} - {best2_q[8], best2_q};   // 0..255 after the scan
    wire [4:0]        sidx  = (|dlt[9:5]) ? 5'd31 : dlt[4:0];
    wire [8:0]        ga;
    moe_rom_sig u_sig (.idx(sidx), .q(ga));

    // ------------------------------------------------------------------ link engines
    wire [3:0]  tx_ir;                       // descriptor slot free
    wire [3:0]  px_want, px_gnt;
    wire [15:0] px_idx;
    wire [3:0]  wr_want, wr_gnt;
    wire [11:0] wr_regs;
    wire [15:0] wr_idxs;
    wire [3:0]  ev_a, ev_b, ev_row, ev_ack, ev_err;

    genvar t;
    generate
        for (t = 0; t < 4; t = t + 1) begin : g_link
            moe_ctrl_tx u_tx (
                .clk(clk), .rst_n(rst_n),
                .i_valid(iss_go & (iss_tile == t)), .i_ready(tx_ir[t]), .i_type(iss_type), .i_tag(seq_q),
                .i_arg(iss_arg),
                .px_want(px_want[t]), .px_idx(px_idx[4*t +: 4]), .px_grant(px_gnt[t]), .px_data(vr_data),
                .d(tx_d[8*t +: 8]), .v(tx_v[t]), .l(tx_l[t]), .r(tx_r[t]));
            moe_ctrl_rx u_rx (
                .clk(clk), .rst_n(rst_n),
                .d(rx_d[8*t +: 8]), .v(rx_v[t]), .l(rx_l[t]), .r(rx_r[t]),
                .ma_valid(pa_q), .ma_tag(tag_a_q), .ma_layer(layer_q), .ma_exp(ea_q),
                .mb_valid(pb_q), .mb_tag(tag_b_q), .mb_layer(layer_q), .mb_exp(eb_q),
                .row_exp((t == 0) & (st_q == S_ROW)), .row_tag(tag_e_q), .row_id(tok_q),
                .wr_want(wr_want[t]), .wr_reg(wr_regs[3*t +: 3]), .wr_idx(wr_idxs[4*t +: 4]), .wr_grant(wr_gnt[t]),
                .ev_res_a(ev_a[t]), .ev_res_b(ev_b[t]), .ev_row(ev_row[t]), .ev_ack(ev_ack[t]), .ev_err(ev_err[t]));
        end
    endgenerate

    // Read port: the sequencer's reads win; otherwise the first transmit engine that wants a payload byte (register 1).
    assign px_gnt[0] = px_want[0] & ~fsm_rd & ~busy;
    assign px_gnt[1] = px_want[1] & ~fsm_rd & ~busy & ~px_want[0];
    assign px_gnt[2] = px_want[2] & ~fsm_rd & ~busy & ~(|px_want[1:0]);
    assign px_gnt[3] = px_want[3] & ~fsm_rd & ~busy & ~(|px_want[2:0]);
    wire [3:0] tx_idx = px_want[0] ? px_idx[3:0] : (px_want[1] ? px_idx[7:4] : (px_want[2] ? px_idx[11:8] : px_idx[15:12]));
    assign vr_reg = fsm_rd ? fsm_rd_reg : 3'd1;
    assign vr_idx = fsm_rd ? fsm_rd_idx : tx_idx;

    // Write port: the sequencer's write wins; otherwise the first receive engine that has a byte for a payload.
    wire [3:0] wreq = wr_want & rx_v;
    assign wr_gnt[0] = wreq[0] & ~fsm_vw & ~busy;
    assign wr_gnt[1] = wreq[1] & ~fsm_vw & ~busy & ~wreq[0];
    assign wr_gnt[2] = wreq[2] & ~fsm_vw & ~busy & ~(|wreq[1:0]);
    assign wr_gnt[3] = wreq[3] & ~fsm_vw & ~busy & ~(|wreq[2:0]);
    assign vw_en   = fsm_vw | (|wr_gnt);
    assign vw_reg  = fsm_vw ? 3'd7 : (wr_gnt[0] ? wr_regs[2:0] : (wr_gnt[1] ? wr_regs[5:3] : (wr_gnt[2] ? wr_regs[8:6] : wr_regs[11:9])));
    assign vw_idx  = fsm_vw ? 4'd0 : (wr_gnt[0] ? wr_idxs[3:0] : (wr_gnt[1] ? wr_idxs[7:4] : (wr_gnt[2] ? wr_idxs[11:8] : wr_idxs[15:12])));
    assign vw_data = fsm_vw ? {2'b00, m_q[5:0]} : (wr_gnt[0] ? rx_d[7:0] : (wr_gnt[1] ? rx_d[15:8] : (wr_gnt[2] ? rx_d[23:16] : rx_d[31:24])));

    // ------------------------------------------------------------------ sequencer outputs of the state
    wire [2:0] la_n = layer_q ? la0_q : la1_q;      // last[next layer], a
    wire [2:0] lb_n = layer_q ? lb0_q : lb1_q;
    wire       lv_n = layer_q ? lv_q[0] : lv_q[1];
    wire [1:0] pcode = (prec_q == 2'd0) ? 2'd0 : ((prec_q == 2'd1) ? 2'd1 : 2'd2);
    wire       start_ok = start & ((st_q == S_INIT) | (st_q == S_TOK));

    always @* begin
        cmd_v = 1'b0; c_op = 3'd0; c_a = 3'd0; c_b = 3'd0; c_d = 3'd0; c_n = 4'd15; c_sh = 5'd0; c_imm = 10'd0;
        c_prec = 2'd2; c_g = 1'b0; c_keep = 1'b0;
        fsm_vw = 1'b0; fsm_rd = 1'b0; fsm_rd_reg = 3'd0; fsm_rd_idx = 4'd0;
        iss_go = 1'b0; iss_tile = 2'd0; iss_type = 3'd0; iss_arg = 4'd0;
        case (st_q)
            S_CFG: begin iss_go = 1'b1; iss_tile = cfg_i_q; iss_type = T_CFG; iss_arg = {2'b00, pcode}; end
            S_EMB: begin iss_go = 1'b1; iss_tile = 2'd0; iss_type = T_EMB; iss_arg = tok_q; end
            S_DOT: begin cmd_v = 1'b1; c_op = OP_DOT; c_a = 3'd0; c_b = 3'd0; c_n = 4'd15; c_keep = 1'b0; end
            S_LUT: begin
                cmd_v = 1'b1; c_op = OP_LUT; c_a = 3'd7; c_d = 3'd7; c_n = 4'd0; c_imm = 10'd2;
                fsm_vw = 1'b1;                                  // m6 into register 7 element 0, the command sees it
            end
            S_LUTW: begin fsm_rd = 1'b1; fsm_rd_reg = 3'd7; fsm_rd_idx = 4'd0; end
            S_SCL: begin
                cmd_v = 1'b1; c_op = OP_SCALE; c_a = 3'd0; c_d = 3'd1; c_n = 4'd15;
                c_sh = 5'd3 + {2'b00, q_q}; c_imm = {2'b00, r_q};
            end
            S_MV: begin
                cmd_v = 1'b1; c_op = OP_MATVEC; c_a = 3'd1; c_d = 3'd2; c_n = 4'd7; c_sh = 5'd9;
                c_imm = layer_q ? 10'd128 : 10'd0; c_prec = 2'd2; c_g = 1'b1;
            end
            S_TOP: begin fsm_rd = 1'b1; fsm_rd_reg = 3'd2; fsm_rd_idx = {1'b0, ti_q}; end
            S_DA: begin iss_go = 1'b1; iss_tile = a_q[1:0]; iss_type = T_ACT; iss_arg = {layer_q, a_q}; end
            S_DB: begin iss_go = 1'b1; iss_tile = bb_q[1:0]; iss_type = T_ACT; iss_arg = {layer_q, bb_q}; end
            S_PF1: begin iss_go = 1'b1; iss_tile = la_n[1:0]; iss_type = T_PF; iss_arg = {~layer_q, la_n}; end
            S_PF2: begin iss_go = 1'b1; iss_tile = lb_n[1:0]; iss_type = T_PF; iss_arg = {~layer_q, lb_n}; end
            S_SA: begin
                cmd_v = 1'b1; c_op = OP_SCALE; c_a = 3'd3; c_d = 3'd3; c_n = 4'd15; c_sh = 5'd8; c_imm = {1'b0, ga};
            end
            S_SB: begin
                cmd_v = 1'b1; c_op = OP_SCALE; c_a = 3'd4; c_d = 3'd4; c_n = 4'd15; c_sh = 5'd8;
                c_imm = 10'd256 - {1'b0, ga};
            end
            S_VO: begin cmd_v = 1'b1; c_op = OP_VADD; c_a = 3'd3; c_b = 3'd4; c_d = 3'd3; c_n = 4'd15; end
            S_VX: begin cmd_v = 1'b1; c_op = OP_VADD; c_a = 3'd0; c_b = 3'd3; c_d = 3'd0; c_n = 4'd15; end
            S_OUT: begin fsm_rd = 1'b1; fsm_rd_reg = 3'd0; fsm_rd_idx = oi_q; end
            default: ;
        endcase
    end

    wire cmd_take = cmd_v & ~busy;
    wire iss_take = iss_go & tx_ir[iss_tile];

    always @(posedge clk) begin
        if (!rst_n) begin
            st_q    <= S_INIT;
            lv_q    <= 2'd0;
            ack_q   <= 4'd0;
            row_q   <= 1'b0;
            gota_q  <= 1'b0;
            gotb_q  <= 1'b0;
            pa_q    <= 1'b0;
            pb_q    <= 1'b0;
            err_q   <= 1'b0;
            seq_q   <= 4'd0;
            cfg_i_q <= 2'd0;
            ov_q    <= 1'b0;
            ol_q    <= 1'b0;
            // Everything below needs no reset for the function (it is written before it is read), but a register that
            // starts as X makes zero-delay gate-level simulation of the netlist X in places where the RTL is not
            // (logic that merges states), so the data registers of the sequencer are reset too.
            layer_q <= 1'b0; tok_q <= 4'd0; prec_q <= 2'd0; pf_q <= 1'b0;
            la0_q <= 3'd0; lb0_q <= 3'd0; la1_q <= 3'd0; lb1_q <= 3'd0;
            tag_a_q <= 4'd0; tag_b_q <= 4'd0; tag_e_q <= 4'd0; ea_q <= 3'd0; eb_q <= 3'd0;
            m_q <= 15'd0; q_q <= 3'd0; r_q <= 8'd0; ti_q <= 3'd0; best1_q <= 9'sd0; best2_q <= 9'sd0;
            a_q <= 3'd0; bb_q <= 3'd0; oi_q <= 4'd0;
        end else begin
            ov_q <= (st_q == S_OUT);
            ol_q <= (st_q == S_OUT) & (oi_q == 4'd15);
            if (iss_take) seq_q <= seq_q + 4'd1;
            case (st_q)
                S_INIT: if (start) begin
                    prec_q <= prec; pf_q <= pf_en; lv_q <= 2'd0; cfg_i_q <= 2'd0; st_q <= S_CFG;
                end
                S_CFG: if (iss_take) begin
                    cfg_i_q <= cfg_i_q + 2'd1;
                    if (cfg_i_q == 2'd3) st_q <= S_ACK;
                end
                S_ACK: if (&ack_q) st_q <= S_TOK;
                S_TOK: begin
                    if (start) begin
                        prec_q <= prec; pf_q <= pf_en; lv_q <= 2'd0; cfg_i_q <= 2'd0; st_q <= S_CFG;
                    end else if (tok_valid) begin
                        tok_q <= tok_id; row_q <= 1'b0; st_q <= S_EMB;
                    end
                end
                S_EMB: if (iss_take) begin tag_e_q <= seq_q; st_q <= S_ROW; end
                S_ROW: if (row_q) begin layer_q <= 1'b0; st_q <= S_DOT; end
                S_DOT: if (cmd_take) st_q <= S_DOTW;
                S_DOTW: if (!busy) begin
                    m_q  <= (acc[18:4] == 15'd0) ? 15'd1 : acc[18:4];     // ms = max(ss >> 4, 1)
                    q_q  <= 3'd0;
                    st_q <= S_NORM;
                end
                S_NORM: begin
                    if (|m_q[14:6]) begin                                  // m >= 64: n >= 7
                        m_q <= m_q >> 2;
                        q_q <= q_q + 3'd1;
                    end else begin
                        st_q <= S_LUT;
                    end
                end
                S_LUT: if (cmd_take) st_q <= S_LUTW;
                S_LUTW: if (!busy) begin r_q <= vr_data; st_q <= S_SCL; end
                S_SCL: if (cmd_take) st_q <= S_SCLW;
                S_SCLW: if (!busy) st_q <= S_MV;
                S_MV: if (cmd_take) st_q <= S_MVW;
                S_MVW: if (!busy) begin
                    best1_q <= -9'sd256; best2_q <= -9'sd256; a_q <= 3'd0; bb_q <= 3'd0; ti_q <= 3'd0; st_q <= S_TOP;
                end
                S_TOP: begin
                    if (gt1) begin
                        best2_q <= best1_q; bb_q <= a_q; best1_q <= v9; a_q <= ti_q;
                    end else if (gt2) begin
                        best2_q <= v9; bb_q <= ti_q;
                    end
                    ti_q <= ti_q + 3'd1;
                    if (ti_q == 3'd7) st_q <= S_GATE;
                end
                S_GATE: begin
                    if (layer_q) begin la1_q <= a_q; lb1_q <= bb_q; lv_q[1] <= 1'b1; end
                    else         begin la0_q <= a_q; lb0_q <= bb_q; lv_q[0] <= 1'b1; end
                    gota_q <= 1'b0; gotb_q <= 1'b0;
                    st_q <= S_DA;
                end
                S_DA: if (iss_take) begin tag_a_q <= seq_q; ea_q <= a_q; pa_q <= 1'b1; st_q <= S_DB; end
                S_DB: if (iss_take) begin
                    tag_b_q <= seq_q; eb_q <= bb_q; pb_q <= 1'b1;
                    st_q <= (pf_q & lv_n) ? S_PF1 : S_COL;
                end
                S_PF1: if (iss_take) st_q <= S_PF2;
                S_PF2: if (iss_take) st_q <= S_COL;
                S_COL: if (gota_q & gotb_q) st_q <= S_SA;
                S_SA: if (cmd_take) st_q <= S_SAW;
                S_SAW: if (!busy) st_q <= S_SB;
                S_SB: if (cmd_take) st_q <= S_SBW;
                S_SBW: if (!busy) st_q <= S_VO;
                S_VO: if (cmd_take) st_q <= S_VOW;
                S_VOW: if (!busy) st_q <= S_VX;
                S_VX: if (cmd_take) st_q <= S_VXW;
                S_VXW: if (!busy) begin
                    if (layer_q) begin oi_q <= 4'd0; st_q <= S_OUT; end
                    else begin layer_q <= 1'b1; st_q <= S_DOT; end
                end
                S_OUT: begin
                    oi_q <= oi_q + 4'd1;
                    if (oi_q == 4'd15) st_q <= S_TOK;
                end
                default: st_q <= S_INIT;
            endcase
            // events of the receive engines (they win over the clears above, which never coincide with them)
            if (|ev_a) begin gota_q <= 1'b1; pa_q <= 1'b0; end
            if (|ev_b) begin gotb_q <= 1'b1; pb_q <= 1'b0; end
            if (|ev_row) row_q <= 1'b1;
            ack_q <= (start_ok ? 4'd0 : ack_q) | ev_ack;
            if (|ev_err) err_q <= 1'b1;
        end
    end

    always @(posedge clk) od_q <= (st_q == S_OUT) ? vr_data : 8'd0;

    assign tok_ready = (st_q == S_TOK);
    assign idle      = (st_q == S_INIT) | (st_q == S_TOK);
    assign err       = err_q;
    assign out_valid = ov_q;
    assign out_data  = od_q;
    assign out_last  = ol_q;
endmodule
