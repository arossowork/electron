// moe_unit: the compute unit of docs/moe-tile.md section 3 (port list, command encoding and cycle counts: 3.6).
//
// Operations: MATVEC (bit-serial, weights as bit-plane words from an external word-addressed memory with a
// combinational read), DOT (with keep), SCALE, VADD, LUT. One adder tree of P AND-gated lanes, one accumulator
// and one 8x10 signed multiplier (shared by DOT and SCALE); VADD, LUT, SCALE and DOT work one element per cycle.
// NV vector registers of VL x int8, kept in plain flip-flops without reset.
//
// Parameters (the defaults are the unit of the tile; widths of the ports and the formulas: docs/moe-tile.md 3.5, 3.6):
//   NV  vector registers, 1..8 (register index fields are 3 bits)
//   P   lanes = bits of a weight word, a power of 2, 2..; a MATVEC row of G groups takes G*b cycles, G = ceil(VL/P)
//   VL  elements per vector register, 2.. (not necessarily a power of 2); lanes past VL read 0 (P > VL: G = 1)
//   WA  bits of the weight-memory word address (R*G*b words of one MATVEC should fit: WA >= clog2(VL*G*8))
// The accumulator is ACC_W = 15 + clog2(max(2*VL, 256) + 1) bits (24 up to VL = 128).
//
// Protocol in short: a command is taken at the clock edge where cmd_valid is high and busy is low (an unknown op code
// is never taken); busy is high from the next cycle until the result is in the registers. The vector port (write
// and read) is for the outside while busy is low only: a write while busy is ignored and vr_data is not meaningful
// while busy is high (the read port is the internal operand-B read path). `acc` is a two's complement number
// (declared unsigned here: the netlist must not carry `signed`).
//
// Register sharing, all deliberate (area): ACC is the one accumulator of MATVEC, SCALE and DOT, so MATVEC and SCALE
// overwrite it (VADD and LUT do not); the address counter also holds `s` of SCALE and `sel` of LUT.
module moe_unit #(
    parameter NV = 4,
    parameter P  = 8,
    parameter VL = 16,
    parameter WA = 10
) (
    clk, rst_n,
    cmd_valid, cmd_op, cmd_a, cmd_b, cmd_d, cmd_n, cmd_sh, cmd_imm, cmd_prec, cmd_g, cmd_keep, busy,
    vw_en, vw_reg, vw_idx, vw_data, vr_reg, vr_idx, vr_data,
    acc, wm_addr, wm_data
);
    function integer clog2;
        input integer v;
        integer i;
        begin
            clog2 = 0;
            for (i = 1; i < v; i = i * 2) clog2 = clog2 + 1;
        end
    endfunction

    localparam EW    = clog2(VL);                      // bits of an element index
    localparam VLS   = 1 << EW;                        // bytes reserved per register
    localparam LW    = clog2(P);                       // bits of a lane index
    localparam GM    = (VL + P - 1) / P;               // groups of a full-length vector
    localparam GW    = (GM > 1) ? clog2(GM) : 1;       // bits of a group index (cmd_g is G - 1)
    localparam GMP   = 1 << GW;
    localparam IW    = (WA > 10) ? WA : 10;            // cmd_imm: base address (WA bits) or s (10 bits)
    localparam PE    = (P < VL) ? P : VL;              // lanes that can carry a nonzero activation
    localparam SW    = 8 + clog2(PE);                  // bits of the sum of the lanes
    localparam LSW   = SW + 7;                         // ... shifted left by up to 7 planes
    localparam ACC_W = 15 + clog2(((2 * VL > 256) ? 2 * VL : 256) + 1);

    input  clk;
    input  rst_n;                                      // synchronous, active low

    // command port
    input  cmd_valid;
    input  [2:0] cmd_op;                               // 0 MATVEC, 1 DOT, 2 SCALE, 3 VADD, 4 LUT; 5..7 are never taken
    input  [2:0] cmd_a;                                // source A (MATVEC: the activation vector)
    input  [2:0] cmd_b;                                // source B (DOT, VADD)
    input  [2:0] cmd_d;                                // destination (MATVEC, SCALE, VADD, LUT)
    input  [EW-1:0] cmd_n;                             // MATVEC: R - 1 rows; the others: len - 1 elements
    input  [4:0] cmd_sh;                               // MATVEC, SCALE: requantization shift 0..31 (ACC_W..31 give 0)
    input  [IW-1:0] cmd_imm;                           // MATVEC: base word address; SCALE: s (signed, 10 bits); LUT: sel (1:0)
    input  [1:0] cmd_prec;                             // MATVEC: weight bits, 0: 2, 1: 4, 2 and 3: 8
    input  [GW-1:0] cmd_g;                             // MATVEC: G - 1 groups of P lanes
    input  cmd_keep;                                   // DOT: add to the previous ACC
    output busy;

    // vector port (outside use only while busy is low)
    input  vw_en;
    input  [2:0] vw_reg;
    input  [EW-1:0] vw_idx;
    input  [7:0] vw_data;
    input  [2:0] vr_reg;
    input  [EW-1:0] vr_idx;
    output [7:0] vr_data;                              // combinational

    // scalar port: ACC, two's complement
    output [ACC_W-1:0] acc;

    // weight memory: wm_data is the word at wm_addr in the same cycle
    output [WA-1:0] wm_addr;
    input  [P-1:0] wm_data;

    localparam [2:0] OP_MATVEC = 3'd0, OP_DOT = 3'd1, OP_SCALE = 3'd2, OP_VADD = 3'd3, OP_LUT = 3'd4;

    // ------------------------------------------------------------------ command and sequencer state
    reg        busy_q, fin_q, pend_q;
    reg [2:0]  op_q, a_q, b_q, d_q;
    reg [EW-1:0] n_q, cnt_q;               // cnt: element (or row) index of the data cycle
    reg [4:0]  sh_q;
    reg [1:0]  prec_q;
    reg [GW-1:0] g_q;
    reg        keep_q;
    reg [2:0]  j_q;                        // MATVEC: weight bit plane
    reg [GW-1:0] gi_q;                     // MATVEC: group
    reg [IW-1:0] ws_q;                     // MATVEC: word address (low WA bits); SCALE: s; LUT: sel in bits 1:0
    reg signed [ACC_W-1:0] acc_q;

    assign busy    = busy_q;
    assign acc     = acc_q;
    assign wm_addr = ws_q[WA-1:0];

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
    // Register r, element e is byte (r*VLS + e) of vr; the bytes e >= VL are constant 0. Written byte by byte, no reset.
    wire [NV*VLS*8-1:0] vr;

    wire       iw_en;
    wire [EW-1:0] iw_idx;
    wire [7:0] iw_data;
    wire       w_en   = busy_q ? iw_en : vw_en;
    wire [2:0] w_reg  = busy_q ? d_q : vw_reg;
    wire [EW-1:0] w_idx  = busy_q ? iw_idx : vw_idx;
    wire [7:0] w_data = busy_q ? iw_data : vw_data;

    genvar k, gr, gg, gl;
    generate
        for (k = 0; k < NV * VLS; k = k + 1) begin : g_byte
            if ((k % VLS) < VL) begin : g_real
                reg [7:0] q;
                localparam [EW+2:0] KK = ((k / VLS) << EW) | (k % VLS);
                always @(posedge clk) begin
                    if (w_en && {w_reg, w_idx} == KK) q <= w_data;
                end
                assign vr[8*k +: 8] = q;
            end else begin : g_pad
                assign vr[8*k +: 8] = 8'd0;
            end
        end
    endgenerate

    // Operand B and the outside's read port share one byte read: while busy it is B[cnt]. All 8 register slots.
    wire [2:0]  rb_reg = busy_q ? b_q : vr_reg;
    wire [EW-1:0] rb_idx = busy_q ? cnt_q : vr_idx;
    wire [7:0]  rb;
    wire [8*VLS*8-1:0] vrb;
    generate
        if (NV >= 8) begin : g_full
            assign vrb = vr;
        end else begin : g_part
            assign vrb = {{((8 - NV) * VLS * 8){1'b0}}, vr};
        end
    endgenerate
    assign rb = vrb[{rb_reg, rb_idx, 3'd0} +: 8];
    assign vr_data = rb;

    // Operand A: the P-byte group (MATVEC: group gi, element ops: group cnt / P) of register a, then one byte of it.
    // vrg holds slot (register, group) of P bytes; a slot with a register >= NV, a group >= GM, or an element >= VL is 0.
    wire [8*8*GMP*P-1:0] vrg;
    generate
        for (gr = 0; gr < 8; gr = gr + 1) begin : g_r
            for (gg = 0; gg < GMP; gg = gg + 1) begin : g_g
                for (gl = 0; gl < P; gl = gl + 1) begin : g_l
                    if (gr < NV && gg < GM && gg * P + gl < VL) begin : g_real
                        assign vrg[8*((gr*GMP + gg)*P + gl) +: 8] = vr[8*(gr*VLS + gg*P + gl) +: 8];
                    end else begin : g_pad
                        assign vrg[8*((gr*GMP + gg)*P + gl) +: 8] = 8'd0;
                    end
                end
            end
        end
    endgenerate
    // verilator lint_off UNUSEDSIGNAL
    wire [31:0]    cnt32  = {{(32-EW){1'b0}}, cnt_q};
    // verilator lint_on UNUSEDSIGNAL
    wire [LW-1:0]  lane_e = cnt32[LW-1:0];
    wire [GW-1:0]  gsel_e = cnt32[LW+GW-1:LW];
    wire [GW-1:0]  gsel   = is_mv ? gi_q : gsel_e;
    wire [P*8-1:0] xg     = vrg[{a_q, gsel} * (P * 8) +: P * 8];
    wire [7:0]     ae     = xg[{lane_e, 3'd0} +: 8];

    // ------------------------------------------------------------------ MATVEC lanes: AND gates and adder tree of P
    reg signed [SW-1:0] lsum;
    reg signed [SW-1:0] term;
    integer li;
    always @* begin
        lsum = {SW{1'b0}};
        for (li = 0; li < P; li = li + 1) begin
            term = wm_data[li] ? {{(SW-8){xg[8*li+7]}}, xg[8*li +: 8]} : {SW{1'b0}};
            lsum = lsum + term;
        end
    end
    wire signed [LSW-1:0] lsx = {{7{lsum[SW-1]}}, lsum};
    wire signed [LSW-1:0] lsh = lsx << j_q;              // sum << plane

    wire [2:0] jlast      = prec_q[1] ? 3'd7 : (prec_q[0] ? 3'd3 : 3'd1);
    wire       last_plane = (j_q == jlast);
    wire       last_grp   = (gi_q == g_q);
    wire       row_end    = is_mv ? (last_plane & last_grp) : 1'b1;
    wire       last_data  = row_end & (cnt_q == n_q);

    // ------------------------------------------------------------------ DOT and SCALE multiplier: 8 x 10 signed
    wire signed [7:0]  mul_a = ae;
    wire signed [9:0]  mul_b = is_scale ? ws_q[9:0] : {{2{rb[7]}}, rb};
    wire signed [17:0] prod  = mul_a * mul_b;

    // ------------------------------------------------------------------ the accumulator
    // Row start of MATVEC (plane 0 of group 0) and every SCALE element load the rounding constant 2^(sh-1) instead
    // of adding to the old value; the first DOT element without keep loads 0.
    wire [ACC_W-2:0] rnd = (sh_q == 5'd0 || {27'd0, sh_q} >= ACC_W) ? {(ACC_W-1){1'b0}}
                                                             : ({{(ACC_W-2){1'b0}}, 1'b1} << (sh_q - 5'd1));
    wire        start = is_mv ? (gi_q == {GW{1'b0}} && j_q == 3'd0) : (is_scale ? 1'b1 : (cnt_q == {EW{1'b0}} && !keep_q));
    wire signed [ACC_W-1:0] init   = is_dot ? {ACC_W{1'b0}} : {1'b0, rnd};
    wire signed [ACC_W-1:0] basev  = start ? init : acc_q;
    wire signed [ACC_W-1:0] addend = is_mv ? {{(ACC_W-LSW){lsh[LSW-1]}}, lsh} : {{(ACC_W-18){prod[17]}}, prod};
    wire        neg   = is_mv & last_plane;              // the sign plane is subtracted
    // verilator lint_off UNUSEDSIGNAL
    wire [ACC_W:0] sum25 = {basev, 1'b1} + {addend ^ {ACC_W{neg}}, neg};
    // verilator lint_on UNUSEDSIGNAL
    wire signed [ACC_W-1:0] sumv = sum25[ACC_W:1];

    // ------------------------------------------------------------------ requantization: SAT8(acc >> sh), acc holds the rounding constant
    wire signed [ACC_W-1:0] shv  = acc_q >>> sh_q;
    wire        ovf   = ~((&shv[ACC_W-1:7]) | ~(|shv[ACC_W-1:7]));
    wire        shbig = ({27'd0, sh_q} >= ACC_W);                 // sh >= ACC_W: the result is 0
    wire [7:0]  req   = shbig ? 8'd0 : (ovf ? (shv[ACC_W-1] ? 8'h80 : 8'h7f) : shv[7:0]);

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

    localparam [IW-1:0] WAMASK = (1 << WA) - 1;       // the address counter wraps at WA bits

    // ------------------------------------------------------------------ internal write
    assign iw_en   = busy_q & (elem_op | pend_q);
    assign iw_idx  = elem_op ? cnt_q : cnt_q - {{(EW-1){1'b0}}, 1'b1};
    assign iw_data = is_vadd ? vsat : (is_lut ? lq : req);

    // ------------------------------------------------------------------ sequencing
    always @(posedge clk) begin
        if (!rst_n) begin
            busy_q <= 1'b0;
            fin_q  <= 1'b0;
            pend_q <= 1'b0;
            acc_q  <= {ACC_W{1'b0}};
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

    // Command latches and counters. The control and address state (op, element counter, plane, group, weight address)
    // is reset: an X in it can reach `wm_addr` and, through the carry of the counters and the decode of `op`, any state
    // register in a mapped netlist (README, "Reset and unknowns"). The command fields are loaded at the taking edge,
    // are used only while busy and are not reset.
    always @(posedge clk) begin
        if (!rst_n) begin
            op_q   <= 3'd0;
            cnt_q  <= {EW{1'b0}};
            j_q    <= 3'd0;
            gi_q   <= {GW{1'b0}};
            ws_q   <= {IW{1'b0}};
        end else if (accept) begin
            op_q   <= cmd_op;
            a_q    <= cmd_a;
            b_q    <= cmd_b;
            d_q    <= cmd_d;
            n_q    <= cmd_n;
            sh_q   <= cmd_sh;
            prec_q <= cmd_prec;
            g_q    <= cmd_g;
            keep_q <= cmd_keep;
            cnt_q  <= {EW{1'b0}};
            j_q    <= 3'd0;
            gi_q   <= {GW{1'b0}};
            ws_q   <= cmd_imm;
        end else if (data_cyc) begin
            if (row_end) cnt_q <= cnt_q + {{(EW-1){1'b0}}, 1'b1};
            if (is_mv) begin
                ws_q <= (ws_q & ~WAMASK) | ((ws_q + {{(IW-1){1'b0}}, 1'b1}) & WAMASK);
                j_q  <= last_plane ? 3'd0 : j_q + 3'd1;
                if (last_plane) gi_q <= last_grp ? {GW{1'b0}} : gi_q + {{(GW-1){1'b0}}, 1'b1};
            end
        end
    end
endmodule
