// moe_unit: the compute unit of docs/moe-tile.md section 3 (port list, command encoding and cycle counts: 3.6).
//
// Operations: MATVEC (bit-serial, weights as bit-plane words from an external word-addressed memory with a
// combinational read), DOT (with keep), SCALE, VADD, LUT. One adder tree of 8 AND-gated lanes, one 24-bit
// accumulator and one 8x10 signed multiplier (shared by DOT and SCALE); VADD, LUT, SCALE and DOT work one element
// per cycle. NV vector registers of 16 x int8, kept in plain flip-flops without reset.
//
// Protocol in short: a command is taken at the clock edge where cmd_valid is high and busy is low (an unknown op code
// is never taken); busy is high from the next cycle until the result is in the registers. The vector port (write
// and read) is for the outside while busy is low only: a write while busy is ignored and vr_data is not meaningful
// while busy is high (the read port is the internal operand-B read path).
//
// Register sharing, all deliberate (area): ACC is the one accumulator of MATVEC, SCALE and DOT, so MATVEC and SCALE
// overwrite it (VADD and LUT do not); the 10-bit weight-address counter also holds `s` of SCALE and `sel` of LUT.
module moe_unit #(
    parameter NV = 4                       // vector registers, 1..8 (register index fields are 3 bits)
) (
    input  wire        clk,
    input  wire        rst_n,              // synchronous, active low

    // command port
    input  wire        cmd_valid,
    input  wire [2:0]  cmd_op,             // 0 MATVEC, 1 DOT, 2 SCALE, 3 VADD, 4 LUT; 5..7 are never taken
    input  wire [2:0]  cmd_a,              // source A (MATVEC: the activation vector)
    input  wire [2:0]  cmd_b,              // source B (DOT, VADD)
    input  wire [2:0]  cmd_d,              // destination (MATVEC, SCALE, VADD, LUT)
    input  wire [3:0]  cmd_n,              // MATVEC: R - 1 rows; the others: len - 1 elements
    input  wire [4:0]  cmd_sh,             // MATVEC, SCALE: requantization shift 0..31 (24..31 give 0)
    input  wire [9:0]  cmd_imm,            // MATVEC: base word address; SCALE: s (signed 10 bits); LUT: sel (bits 1:0)
    input  wire [1:0]  cmd_prec,           // MATVEC: weight bits, 0: 2, 1: 4, 2 and 3: 8
    input  wire        cmd_g,              // MATVEC: 0: G = 1 group of 8 lanes, 1: G = 2
    input  wire        cmd_keep,           // DOT: add to the previous ACC
    output wire        busy,

    // vector port (outside use only while busy is low)
    input  wire        vw_en,
    input  wire [2:0]  vw_reg,
    input  wire [3:0]  vw_idx,
    input  wire [7:0]  vw_data,
    input  wire [2:0]  vr_reg,
    input  wire [3:0]  vr_idx,
    output wire [7:0]  vr_data,            // combinational

    // scalar port
    output wire signed [23:0] acc,

    // weight memory: wm_data is the word at wm_addr in the same cycle
    output wire [9:0]  wm_addr,
    input  wire [7:0]  wm_data
);
    localparam [2:0] OP_MATVEC = 3'd0, OP_DOT = 3'd1, OP_SCALE = 3'd2, OP_VADD = 3'd3, OP_LUT = 3'd4;

    // ------------------------------------------------------------------ command and sequencer state
    reg        busy_q, fin_q, pend_q;
    reg [2:0]  op_q, a_q, b_q, d_q;
    reg [3:0]  n_q, cnt_q;                 // cnt: element (or row) index of the data cycle
    reg [4:0]  sh_q;
    reg [1:0]  prec_q;
    reg        g_q, keep_q;
    reg [2:0]  j_q;                        // MATVEC: weight bit plane
    reg        gi_q;                       // MATVEC: group
    reg [9:0]  ws_q;                       // MATVEC: word address; SCALE: s; LUT: sel in bits 1:0
    reg signed [23:0] acc_q;

    assign busy    = busy_q;
    assign acc     = acc_q;
    assign wm_addr = ws_q;

    wire is_mv    = (op_q == OP_MATVEC);
    wire is_dot   = (op_q == OP_DOT);
    wire is_scale = (op_q == OP_SCALE);
    wire is_vadd  = (op_q == OP_VADD);
    wire is_lut   = (op_q == OP_LUT);
    wire elem_op  = is_vadd | is_lut;      // writes in the cycle it reads
    wire acc_op   = is_mv | is_scale;      // result goes through ACC and is written one cycle later

    wire op_ok    = ~cmd_op[2] | ~(cmd_op[1] | cmd_op[0]);
    wire accept   = cmd_valid & ~busy_q & op_ok;
    wire data_cyc = busy_q & ~fin_q;

    // ------------------------------------------------------------------ vector registers
    // Register r, element e is byte (r*16 + e) of vr. Written byte by byte, no reset.
    wire [NV*128-1:0] vr;

    wire       iw_en;
    wire [3:0] iw_idx;
    wire [7:0] iw_data;
    wire       w_en   = busy_q ? iw_en : vw_en;
    wire [2:0] w_reg  = busy_q ? d_q : vw_reg;
    wire [3:0] w_idx  = busy_q ? iw_idx : vw_idx;
    wire [7:0] w_data = busy_q ? iw_data : vw_data;

    genvar k;
    generate
        for (k = 0; k < NV * 16; k = k + 1) begin : g_byte
            localparam [6:0] KK = k;
            reg [7:0] q;
            always @(posedge clk) begin
                if (w_en && {w_reg, w_idx} == KK) q <= w_data;
            end
            assign vr[8*k +: 8] = q;
        end
    endgenerate

    // Operand A: the 8-byte group (MATVEC: group gi, element ops: group cnt[3]) of register a, then one byte of it.
    wire        gsel = is_mv ? gi_q : cnt_q[3];
    wire [63:0] xg;
    // Operand B and the outside's read port share one byte read: while busy it is B[cnt].
    wire [2:0]  rb_reg = busy_q ? b_q : vr_reg;
    wire [3:0]  rb_idx = busy_q ? cnt_q : vr_idx;
    wire [7:0]  rb;
    // All 8 register slots, the ones above NV read as 0.
    wire [1023:0] vrf;
    generate
        if (NV >= 8) begin : g_full
            assign vrf = vr;
        end else begin : g_part
            assign vrf = {{(1024 - NV * 128){1'b0}}, vr};
        end
    endgenerate
    assign xg = vrf[{a_q, gsel, 6'd0} +: 64];
    assign rb = vrf[{rb_reg, rb_idx, 3'd0} +: 8];
    assign vr_data = rb;
    wire [7:0] ae = xg[{cnt_q[2:0], 3'd0} +: 8];

    // ------------------------------------------------------------------ MATVEC lanes: AND gates and adder tree of 8
    reg signed [10:0] lsum;
    reg signed [10:0] term;
    integer li;
    always @* begin
        lsum = 11'sd0;
        for (li = 0; li < 8; li = li + 1) begin
            term = wm_data[li] ? {{3{xg[8*li+7]}}, xg[8*li +: 8]} : 11'sd0;
            lsum = lsum + term;
        end
    end
    wire signed [17:0] lsx = {{7{lsum[10]}}, lsum};
    wire signed [17:0] lsh = lsx << j_q;                 // sum << plane

    wire [2:0] jlast      = prec_q[1] ? 3'd7 : (prec_q[0] ? 3'd3 : 3'd1);
    wire       last_plane = (j_q == jlast);
    wire       last_grp   = (gi_q == g_q);
    wire       row_end    = is_mv ? (last_plane & last_grp) : 1'b1;
    wire       last_data  = row_end & (cnt_q == n_q);

    // ------------------------------------------------------------------ DOT and SCALE multiplier: 8 x 10 signed
    wire signed [7:0]  mul_a = ae;
    wire signed [9:0]  mul_b = is_scale ? ws_q : {{2{rb[7]}}, rb};
    wire signed [17:0] prod  = mul_a * mul_b;

    // ------------------------------------------------------------------ the accumulator
    // Row start of MATVEC (plane 0 of group 0) and every SCALE element load the rounding constant 2^(sh-1) instead
    // of adding to the old value; the first DOT element without keep loads 0.
    wire [22:0] rnd   = (sh_q == 5'd0 || sh_q > 5'd23) ? 23'd0 : (23'd1 << (sh_q - 5'd1));
    wire        start = is_mv ? (gi_q == 1'b0 && j_q == 3'd0) : (is_scale ? 1'b1 : (cnt_q == 4'd0 && !keep_q));
    wire signed [23:0] init   = is_dot ? 24'sd0 : {1'b0, rnd};
    wire signed [23:0] basev  = start ? init : acc_q;
    wire signed [23:0] addend = is_mv ? {{6{lsh[17]}}, lsh} : {{6{prod[17]}}, prod};
    wire        neg   = is_mv & last_plane;              // the sign plane is subtracted
    // verilator lint_off UNUSEDSIGNAL
    wire [24:0] sum25 = {basev, 1'b1} + {addend ^ {24{neg}}, neg};
    // verilator lint_on UNUSEDSIGNAL
    wire signed [23:0] sumv = sum25[24:1];

    // ------------------------------------------------------------------ requantization: SAT8(acc >> sh), acc holds the rounding constant
    wire signed [23:0] shv  = acc_q >>> sh_q;
    wire        ovf   = ~((&shv[23:7]) | ~(|shv[23:7]));
    wire        shbig = sh_q[4] & sh_q[3];               // sh >= 24: the result is 0
    wire [7:0]  req   = shbig ? 8'd0 : (ovf ? (shv[23] ? 8'h80 : 8'h7f) : shv[7:0]);

    // ------------------------------------------------------------------ VADD and LUT
    wire signed [8:0] vs   = {ae[7], ae} + {rb[7], rb};
    wire [7:0]  vsat  = (vs[8] != vs[7]) ? (vs[8] ? 8'h80 : 8'h7f) : vs[7:0];

    wire [5:0]  idx_se = {~ae[7], ae[6:2]};              // (a >> 2) + 32
    wire [5:0]  idx_rs = ae[5:0];
    wire [7:0]  q_silu, q_exp, q_rsq;
    moe_rom_silu u_silu (.idx(idx_se), .q(q_silu));
    moe_rom_exp  u_exp  (.idx(idx_se), .q(q_exp));
    moe_rom_rsq  u_rsq  (.idx(idx_rs), .q(q_rsq));
    wire [7:0]  lq    = ws_q[1] ? q_rsq : (ws_q[0] ? q_exp : q_silu);

    // ------------------------------------------------------------------ internal write
    assign iw_en   = busy_q & (elem_op | pend_q);
    assign iw_idx  = elem_op ? cnt_q : cnt_q - 4'd1;
    assign iw_data = is_vadd ? vsat : (is_lut ? lq : req);

    // ------------------------------------------------------------------ sequencing
    always @(posedge clk) begin
        if (!rst_n) begin
            busy_q <= 1'b0;
            fin_q  <= 1'b0;
            pend_q <= 1'b0;
            acc_q  <= 24'sd0;
        end else if (accept) begin
            busy_q <= 1'b1;
            fin_q  <= 1'b0;
            pend_q <= 1'b0;
        end else if (busy_q) begin
            if (fin_q) begin
                busy_q <= 1'b0;
                fin_q  <= 1'b0;
                pend_q <= 1'b0;
            end else begin
                if (is_mv | is_dot | is_scale) acc_q <= sumv;
                pend_q <= acc_op & row_end;
                if (last_data) begin
                    if (acc_op) fin_q <= 1'b1;
                    else        busy_q <= 1'b0;
                end
            end
        end
    end

    always @(posedge clk) begin
        if (accept) begin
            op_q   <= cmd_op;
            a_q    <= cmd_a;
            b_q    <= cmd_b;
            d_q    <= cmd_d;
            n_q    <= cmd_n;
            sh_q   <= cmd_sh;
            prec_q <= cmd_prec;
            g_q    <= cmd_g;
            keep_q <= cmd_keep;
            cnt_q  <= 4'd0;
            j_q    <= 3'd0;
            gi_q   <= 1'b0;
            ws_q   <= cmd_imm;
        end else if (data_cyc) begin
            if (row_end) cnt_q <= cnt_q + 4'd1;
            if (is_mv) begin
                ws_q <= ws_q + 10'd1;
                j_q  <= last_plane ? 3'd0 : j_q + 3'd1;
                if (last_plane) gi_q <= ~last_grp;
            end
        end
    end
endmodule
