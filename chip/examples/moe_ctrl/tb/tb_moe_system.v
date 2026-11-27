// System bench of the moe-tile demonstrator (docs/moe-tile.md): the control die `moe_ctrl` and FOUR REAL `moe_tile`
// instances, joined by the byte-wise valid/ready links of note 8.1, RTL only. Prints exactly one PASS line at the end, or
// a line that starts with FAIL (the first one wins).
//
// What it plays and checks:
//   - host: loads the router memory through cfg_*, pulses `start`, presents the tokens of the golden token list as the die
//     takes them, compares every output byte (and out_last) with the golden final x (expect_<alloc>_<pattern>.hex);
//   - slow memory: one model per tile (module moe_sys_sm, note 7) that serves the golden image slow_<alloc>_t<t>.hex
//     (the few lines of the serial model are COPIED from chip/examples/moe_tile/tb/tb_moe_tile.v: that file is one bench,
//     not a separable model); it checks the length of every transaction and counts transactions, words and cs-low cycles;
//   - links: a module moe_sys_link on each of the 8 links (die to tile t, tile t to die): optional random gaps (a byte
//     is offered late; backpressure comes by itself: a tile that loads a record from its slow memory does not take a byte
//     for thousands of cycles), and a framing monitor: header {0, type, tag} with a type
//     that may travel in that direction, length of the packet from its type, `l` on the last byte and only there, a byte
//     that was offered is held unchanged until it moved; it counts bytes and packets by type;
//   - the three event pulses of every tile are counted (act_hit, act_miss, pf_load) and compared at the end with the
//     golden cache counters of the run (sys_<...>.hex, written by gen_ctrl_vectors.py from the golden
//     cache_<alloc>_<pattern>_pf<pf>.json): per tile the events, the words read from the slow memory, the number of
//     transactions, the packets by type and the bytes in both directions;
//   - the die ends idle with err low, and nothing else moves after the last token (quiet for 600 cycles).
//
// Plusargs: +gdir=<folder of the golden data (moe_tile/data)> +datadir=<folder of the sys_*.hex files, default data>
//   +alloc=b2|b4|b8|mixed +pattern=uniform|skewed +pf=0|1 (pf_en)
//   +tokens=<file> +expect=<file> +counters=<file> (override the names derived from alloc, pattern and pf: the long run)
//   +gap=<0..15> +seed=<n> (a byte is offered late in gap of 16 cycles, on every link; fixed seeds)
//   +stats=1 (print the STAT lines of the measurement, see measure_system.py) +maxcyc=<n> (watchdog, default 3000000)
`timescale 1ns/1ps

// ---------------------------------------------------------------------------------------------------------- one link
// DIR 0: die to tile (types 1 ACT, 2 PREFETCH, 3 CONFIG, 5 EMBED); DIR 1: tile to die (4 RES, 6 ROW, 7 ACK).
module moe_sys_link #(parameter DIR = 0, parameter ID = 0) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire [3:0]  gap,                   // a byte is offered late in gap of 16 cycles
    input  wire [31:0] seed,
    input  wire [31:0] cyc,
    input  wire [7:0]  s_d,                   // producer side
    input  wire        s_v,
    input  wire        s_l,
    output wire        s_r,
    output wire [7:0]  d_d,                   // sink side
    output wire        d_v,
    output wire        d_l,
    input  wire        d_r,
    output reg  [31:0] bytes,
    output reg  [31:0] pk1, pk2, pk3, pk4, pk5, pk6, pk7,     // packets by type
    output reg  [31:0] last_pk_cyc,           // cycle of the last byte of the last packet
    output reg         moved_now,             // a byte moved at the last edge
    output reg         bad
);
    function [31:0] xorshift;
        input [31:0] x;
        reg [31:0] y;
        begin
            y = x ^ (x << 13);
            y = y ^ (y >> 17);
            y = y ^ (y << 5);
            xorshift = y;
        end
    endfunction

    function integer len_of;
        input [2:0] ty;
        begin
            case (ty)
                3'd1: len_of = 19;
                3'd2: len_of = 3;
                3'd3: len_of = 2;
                3'd4: len_of = 19;
                3'd5: len_of = 2;
                3'd6: len_of = 18;
                3'd7: len_of = 1;
                default: len_of = 0;
            endcase
        end
    endfunction

    reg        dbglink;
    initial dbglink = $test$plusargs("dbglink");
    reg [31:0] rs;
    reg        hold_q;
    reg [7:0]  p_d;
    reg        p_l;
    integer    idx, len;
    reg [2:0]  ty;
    wire       allow_v = (rs[3:0] >= gap);
    wire       eff_r   = d_r;                // the sink's own ready: a sink may take a byte whenever v is 1 and its r is 1, so
                                             // the bench never masks a ready (it would make producer and sink disagree on a move)
    assign d_v = s_v & (allow_v | hold_q);
    assign d_d = s_d;
    assign d_l = s_l;
    assign s_r = eff_r & d_v;
    wire       move = d_v & eff_r;

    task flag;
        input [8*60-1:0] what;
        begin
            if (!bad) $display("FAIL link %0s %0d: %0s (cycle %0d)", DIR ? "tile to die, tile" : "die to tile, tile", ID, what, cyc);
            bad <= 1'b1;
        end
    endtask

    always @(posedge clk) begin
        if (!rst_n) begin
            rs <= seed | 32'd1;
            hold_q <= 1'b0;
            idx = 0; len = 0; ty = 3'd0;
            bytes <= 0; pk1 <= 0; pk2 <= 0; pk3 <= 0; pk4 <= 0; pk5 <= 0; pk6 <= 0; pk7 <= 0;
            last_pk_cyc <= 0; moved_now <= 1'b0; bad <= 1'b0;
            p_d <= 8'd0; p_l <= 1'b0;
        end else begin
            rs <= xorshift(rs);
            hold_q <= d_v & ~eff_r;
            moved_now <= move;
            p_d <= d_d; p_l <= d_l;
            if (^{d_v, d_l} === 1'bx) flag("valid or l is X");
            if (hold_q && (d_v !== 1'b1 || d_d !== p_d || d_l !== p_l)) flag("a byte that was offered changed before it moved");
            if (move) begin
                if (dbglink) $display("DBG %0d link %0d dir %0d byte %h l=%b", cyc, ID, DIR, d_d, d_l);
                bytes <= bytes + 1;
                if (^d_d === 1'bx) flag("data is X");
                if (idx == 0) begin
                    if (d_d[7] !== 1'b0) flag("header bit 7 is not 0");
                    if (DIR == 0 && !(d_d[6:4] == 3'd1 || d_d[6:4] == 3'd2 || d_d[6:4] == 3'd3 || d_d[6:4] == 3'd5)) flag("type may not travel to a tile");
                    if (DIR == 1 && !(d_d[6:4] == 3'd4 || d_d[6:4] == 3'd6 || d_d[6:4] == 3'd7)) flag("type may not travel to the die");
                    ty = d_d[6:4];
                    len = len_of(d_d[6:4]);
                end
                if (len == 0) flag("no packet length");
                if (d_l !== (idx == len - 1)) flag("l is not on the last byte only");
                if (d_l === 1'b1 || idx == len - 1) begin
                    case (ty)
                        3'd1: pk1 <= pk1 + 1;
                        3'd2: pk2 <= pk2 + 1;
                        3'd3: pk3 <= pk3 + 1;
                        3'd4: pk4 <= pk4 + 1;
                        3'd5: pk5 <= pk5 + 1;
                        3'd6: pk6 <= pk6 + 1;
                        3'd7: pk7 <= pk7 + 1;
                        default: ;
                    endcase
                    idx = 0;
                    last_pk_cyc <= cyc;
                end else begin
                    idx = idx + 1;
                end
            end
        end
    end
endmodule

// ---------------------------------------------------------------------------------------- slow-memory model (note 7)
// The serial model of tb_moe_tile.v (24 address bits on mosi, the data from the cycle after the last address bit, bit 7
// of each word first, cs_n low for exactly 24 + 8 n cycles), with the image of tile TILE loaded from the golden folder.
module moe_sys_sm #(parameter TILE = 0) (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        cs_n,
    input  wire        mosi,
    output reg         miso,
    output reg  [31:0] trans,                 // transactions
    output reg  [31:0] words,                 // words read
    output reg  [31:0] low_cycles,            // cycles with cs_n low
    output reg         bad
);
    localparam SIZE = (TILE == 0) ? 4352 : 4096;
    reg [7:0] mem [0:SIZE-1];
    reg [8*200-1:0] gdir, alloc, path;
    integer smc;
    reg [23:0] a;
    integer dc, da, n;
    initial begin
        if (!$value$plusargs("gdir=%s", gdir)) gdir = "../moe_tile/data";
        if (!$value$plusargs("alloc=%s", alloc)) alloc = "b8";
        $sformat(path, "%0s/slow_%0s_t%0d.hex", gdir, alloc, TILE);
        $readmemh(path, mem);
        miso = 1'b0; smc = 0; a = 24'd0; trans = 0; words = 0; low_cycles = 0; bad = 1'b0;
    end
    always @(negedge clk) begin
        if (rst_n) begin
            if (cs_n === 1'b0) begin
                low_cycles = low_cycles + 1;
                if (smc < 24) begin
                    a = {a[22:0], mosi};
                    miso = 1'b0;
                end else begin
                    dc = smc - 24;
                    da = a + (dc / 8);
                    miso = (da < SIZE) ? mem[da][7 - (dc % 8)] : 1'b0;
                end
                smc = smc + 1;
            end else begin
                miso = 1'b0;
                if (cs_n !== 1'b1 && !bad) begin
                    $display("FAIL slow memory of tile %0d: cs_n is X", TILE);
                    bad = 1'b1;
                end
                if (smc != 0) begin
                    if (smc < 24 || ((smc - 24) % 8) != 0) begin
                        if (!bad) $display("FAIL slow memory of tile %0d: transaction of %0d cycles is not 24 + 8 n", TILE, smc);
                        bad = 1'b1;
                    end
                    n = (smc - 24) / 8;
                    trans = trans + 1;
                    words = words + n;
                    smc = 0;
                end
            end
        end
    end
endmodule

// ----------------------------------------------------------------------------------------------------------- the bench
module tb_moe_system;
    localparam NT = 4;
    localparam MAXTOK = 64;
    // control-die states (rtl/moe_ctrl.v), for the measurement only
    localparam [4:0] S_INIT = 0, S_CFG = 1, S_ACK = 2, S_TOK = 3, S_EMB = 4, S_ROW = 5, S_DA = 17, S_DB = 18, S_PF1 = 19,
                     S_PF2 = 20, S_COL = 21;

    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst_n = 1'b0;

    // host side of the die
    reg        cfg_we = 1'b0;
    reg  [7:0] cfg_addr = 8'd0, cfg_data = 8'd0;
    reg        pf_en = 1'b1;
    reg        start = 1'b0;
    reg        tok_valid = 1'b0;
    reg  [3:0] tok_id = 4'd0;
    wire       tok_ready, out_valid, out_last, idle, err;
    wire [7:0] out_data;

    // the links
    wire [31:0] c_tx_d;                     // die to the tiles
    wire [3:0]  c_tx_v, c_tx_l, c_tx_r;
    wire [31:0] c_rx_d;                     // tiles to the die
    wire [3:0]  c_rx_v, c_rx_l, c_rx_r;

    moe_ctrl dut (
        .clk(clk), .rst_n(rst_n),
        .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_data(cfg_data),
        .pf_en(pf_en), .start(start),
        .tok_valid(tok_valid), .tok_ready(tok_ready), .tok_id(tok_id),
        .out_valid(out_valid), .out_data(out_data), .out_last(out_last),
        .idle(idle), .err(err),
        .tx_d(c_tx_d), .tx_v(c_tx_v), .tx_l(c_tx_l), .tx_r(c_tx_r),
        .rx_d(c_rx_d), .rx_v(c_rx_v), .rx_l(c_rx_l), .rx_r(c_rx_r));

    // options
    reg [3:0]  gap_i = 4'd0;
    reg [31:0] seed_i = 32'd1;
    integer    cyc = 0;
    wire [31:0] cyc_w = cyc;

    // per-tile and per-link wires, collected into vectors
    wire [NT-1:0] t_hit, t_miss, t_pf, t_ub, t_smcs, t_rxp, t_txb, t_smb, lbad_a, lbad_b, smbad, mv_a, mv_b;
    wire [31:0] sm_trans [0:NT-1];
    wire [31:0] sm_words [0:NT-1];
    wire [31:0] sm_low [0:NT-1];
    wire [31:0] a_bytes [0:NT-1];
    wire [31:0] b_bytes [0:NT-1];
    wire [31:0] a_pk [0:NT*8-1];            // die to tile t, packets of type k
    wire [31:0] b_pk [0:NT*8-1];            // tile t to die
    wire [31:0] b_last [0:NT-1];            // cycle of the last tile-to-die packet

    genvar t;
    generate
        for (t = 0; t < NT; t = t + 1) begin : g
            wire [7:0] ta_d, tb_d;
            wire       ta_v, ta_l, ta_r, tb_v, tb_l, tb_r;
            wire       sm_cs_n, sm_mosi, sm_miso;
            wire       evh, evm, evp;
            wire [31:0] ap1, ap2, ap3, ap4, ap5, ap6, ap7, bp1, bp2, bp3, bp4, bp5, bp6, bp7;
            wire [31:0] a_last;
            localparam [31:0] SA = 101 * t + 1;
            localparam [31:0] SB = 101 * t + 51;

            moe_sys_link #(.DIR(0), .ID(t)) lnk_a (
                .clk(clk), .rst_n(rst_n), .gap(gap_i), .seed(seed_i + SA), .cyc(cyc_w),
                .s_d(c_tx_d[8*t+:8]), .s_v(c_tx_v[t]), .s_l(c_tx_l[t]), .s_r(c_tx_r[t]),
                .d_d(ta_d), .d_v(ta_v), .d_l(ta_l), .d_r(ta_r),
                .bytes(a_bytes[t]), .pk1(ap1), .pk2(ap2), .pk3(ap3), .pk4(ap4), .pk5(ap5), .pk6(ap6), .pk7(ap7),
                .last_pk_cyc(a_last), .moved_now(mv_a[t]), .bad(lbad_a[t]));

            moe_sys_link #(.DIR(1), .ID(t)) lnk_b (
                .clk(clk), .rst_n(rst_n), .gap(gap_i), .seed(seed_i + SB), .cyc(cyc_w),
                .s_d(tb_d), .s_v(tb_v), .s_l(tb_l), .s_r(tb_r),
                .d_d(c_rx_d[8*t+:8]), .d_v(c_rx_v[t]), .d_l(c_rx_l[t]), .d_r(c_rx_r[t]),
                .bytes(b_bytes[t]), .pk1(bp1), .pk2(bp2), .pk3(bp3), .pk4(bp4), .pk5(bp5), .pk6(bp6), .pk7(bp7),
                .last_pk_cyc(b_last[t]), .moved_now(mv_b[t]), .bad(lbad_b[t]));

            moe_tile u_tile (
                .clk(clk), .rst_n(rst_n),
                .rx_d(ta_d), .rx_v(ta_v), .rx_l(ta_l), .rx_r(ta_r),
                .tx_d(tb_d), .tx_v(tb_v), .tx_l(tb_l), .tx_r(tb_r),
                .sm_cs_n(sm_cs_n), .sm_mosi(sm_mosi), .sm_miso(sm_miso),
                .evt_act_hit(evh), .evt_act_miss(evm), .evt_pf_load(evp));

            moe_sys_sm #(.TILE(t)) u_sm (
                .clk(clk), .rst_n(rst_n), .cs_n(sm_cs_n), .mosi(sm_mosi), .miso(sm_miso),
                .trans(sm_trans[t]), .words(sm_words[t]), .low_cycles(sm_low[t]), .bad(smbad[t]));

            assign t_hit[t] = evh;
            assign t_miss[t] = evm;
            assign t_pf[t] = evp;
            assign t_ub[t] = u_tile.unit_busy;
            assign t_smcs[t] = ~sm_cs_n;
            assign t_rxp[t] = u_tile.rx_pending;
            assign t_txb[t] = u_tile.tx_busy;
            assign t_smb[t] = u_tile.sm_busy;
            assign a_pk[8*t+1] = ap1; assign a_pk[8*t+2] = ap2; assign a_pk[8*t+3] = ap3; assign a_pk[8*t+4] = ap4;
            assign a_pk[8*t+5] = ap5; assign a_pk[8*t+6] = ap6; assign a_pk[8*t+7] = ap7; assign a_pk[8*t] = 32'd0;
            assign b_pk[8*t+1] = bp1; assign b_pk[8*t+2] = bp2; assign b_pk[8*t+3] = bp3; assign b_pk[8*t+4] = bp4;
            assign b_pk[8*t+5] = bp5; assign b_pk[8*t+6] = bp6; assign b_pk[8*t+7] = bp7; assign b_pk[8*t] = 32'd0;
        end
    endgenerate

    // ------------------------------------------------------------------ files
    reg [8*200-1:0] gdir, datadir, alloc, pattern, path, f_tok, f_exp, f_cnt;
    integer pf = 1, stats = 0, maxcyc = 3000000, tmp, dbg = 0;
    reg [7:0]  rmem [0:255];
    reg [7:0]  tokl [0:MAXTOK-1];
    reg [7:0]  expb [0:16*MAXTOK-1];
    reg [31:0] gold [0:16*NT-1];             // per tile 16 words, see gen_ctrl_vectors.py (sys_*.hex)
    integer ntok, ki, kj, errors = 0;

    task fail;
        input [8*70-1:0] what;
        input integer a;
        input integer b;
        begin
            errors = errors + 1;
            if (errors == 1) $display("FAIL %0s: %0d, expected %0d (cycle %0d)", what, a, b, cyc);
        end
    endtask

    task fail_t;
        input [8*60-1:0] what;
        input integer tile;
        input integer a;
        input integer b;
        begin
            errors = errors + 1;
            if (errors == 1) $display("FAIL tile %0d, %0s: %0d, expected %0d (cycle %0d)", tile, what, a, b, cyc);
        end
    endtask

    // ------------------------------------------------------------------ cycle counter, events, outputs
    integer ev_hit [0:NT-1];
    integer ev_miss [0:NT-1];
    integer ev_pf [0:NT-1];
    integer out_n = 0, tok_taken = 0, tok_done = 0;
    integer first_tok_cyc = -1, last_out_cyc = 0, start_cyc = 0, quiet_n = 0;
    integer tok_c0 [0:MAXTOK-1];
    integer tok_c1 [0:MAXTOK-1];
    integer run_on = 0;                      // measurement window open (from the accept of token `warm` to the last output byte)
    integer warm = 0, win_c0 = 0, win_c1 = 0;
    integer s_hit [0:NT-1];                  // snapshots at the start and end of the window
    integer s_miss [0:NT-1];
    integer s_pf [0:NT-1];
    integer s_words [0:NT-1];
    integer s_trans [0:NT-1];
    integer s_ab [0:NT-1];
    integer s_bb [0:NT-1];
    integer e_hit [0:NT-1];
    integer e_miss [0:NT-1];
    integer e_pf [0:NT-1];
    integer e_words [0:NT-1];
    integer e_trans [0:NT-1];
    integer e_ab [0:NT-1];
    integer e_bb [0:NT-1];
    integer s_pk [0:NT*16-1];                // a_pk then b_pk, 8 per tile
    integer e_pk [0:NT*16-1];
    integer sk;

    // measurement accumulators (statistics only)
    integer b_embed = 0, b_die = 0, b_disp = 0, b_idle = 0, b_col = 0, b_col_sm = 0, b_col_cmp = 0, b_col_oth = 0;
    integer w_cls [0:NT*3-1];                // collect window, per tile and class (0 slow memory, 1 unit, 2 other)
    integer c_sm_t [0:NT-1];                 // per tile over the run: cycles with cs_n low, unit busy
    integer c_ub_t [0:NT-1];
    integer layers_n = 0, last_res_tile = 0, last_res_cyc = 0;
    integer lw_len = 0;                      // length of the current collect window
    integer layer_col [0:2*MAXTOK-1];        // collect window per layer
    integer layer_tile [0:2*MAXTOK-1];
    integer layer_cls [0:2*MAXTOK*3-1];
    reg [4:0] st_prev = 5'd0;
    integer cl, bt;
    integer prev_res [0:NT-1];
    reg       had_pf_prev = 1'b0;

    initial begin
        for (ki = 0; ki < NT; ki = ki + 1) begin
            prev_res[ki] = 0; ev_hit[ki] = 0; ev_miss[ki] = 0; ev_pf[ki] = 0; c_sm_t[ki] = 0; c_ub_t[ki] = 0;
        end
        for (ki = 0; ki < NT * 3; ki = ki + 1) w_cls[ki] = 0;
    end

    integer exp_i = 0;
    always @(posedge clk) begin
        if (rst_n) begin
            cyc <= cyc + 1;
            for (ki = 0; ki < NT; ki = ki + 1) begin
                if (t_hit[ki] === 1'b1) ev_hit[ki] = ev_hit[ki] + 1;
                if (t_miss[ki] === 1'b1) ev_miss[ki] = ev_miss[ki] + 1;
                if (t_pf[ki] === 1'b1) ev_pf[ki] = ev_pf[ki] + 1;
                if (^{t_hit[ki], t_miss[ki], t_pf[ki]} === 1'bx) fail_t("an event output is X", ki, 0, 0);
            end
            if (cyc > maxcyc) begin
                $display("FAIL watchdog: more than %0d cycles (%0d of %0d tokens done)", maxcyc, tok_done, ntok);
                $finish;
            end
            // output bytes
            if (out_valid === 1'b1) begin
                if (out_n >= 16 * ntok) fail("more output bytes than expected", out_n, 16 * ntok);
                else begin
                    if (out_data !== expb[out_n]) fail("output byte", out_data, expb[out_n]);
                    if (out_last !== (out_n % 16 == 15)) fail("out_last", out_last, (out_n % 16 == 15));
                end
                out_n = out_n + 1;
                if (out_last === 1'b1) begin
                    tok_done = tok_done + 1;
                    tok_c1[tok_done - 1] = cyc;
                    last_out_cyc = cyc;
                    if (tok_done == ntok) begin
                        win_c1 = cyc; run_on = 0;
                        for (sk = 0; sk < NT; sk = sk + 1) begin
                            e_hit[sk] = ev_hit[sk]; e_miss[sk] = ev_miss[sk]; e_pf[sk] = ev_pf[sk]; e_words[sk] = sm_words[sk];
                            e_trans[sk] = sm_trans[sk]; e_ab[sk] = a_bytes[sk]; e_bb[sk] = b_bytes[sk];
                        end
                        for (sk = 0; sk < NT * 8; sk = sk + 1) begin e_pk[sk] = a_pk[sk]; e_pk[NT*8+sk] = b_pk[sk]; end
                    end
                end
            end
            // token taken
            if (tok_valid && tok_ready === 1'b1) begin
                tok_c0[tok_taken] = cyc;
                if (tok_taken == 0) first_tok_cyc = cyc;
                if (tok_taken == warm) begin
                    win_c0 = cyc; run_on = 1;
                    for (sk = 0; sk < NT; sk = sk + 1) begin
                        s_hit[sk] = ev_hit[sk]; s_miss[sk] = ev_miss[sk]; s_pf[sk] = ev_pf[sk]; s_words[sk] = sm_words[sk];
                        s_trans[sk] = sm_trans[sk]; s_ab[sk] = a_bytes[sk]; s_bb[sk] = b_bytes[sk];
                    end
                    for (sk = 0; sk < NT * 8; sk = sk + 1) begin s_pk[sk] = a_pk[sk]; s_pk[NT*8+sk] = b_pk[sk]; end
                end
                tok_taken = tok_taken + 1;
            end
            if (run_on && tok_done < ntok) begin
                // the cycle of the last RES (the critical tile of a collect window)
                for (ki = 0; ki < NT; ki = ki + 1)
                    if (b_pk[8*ki+4] != prev_res[ki]) begin last_res_tile = ki; last_res_cyc = cyc; prev_res[ki] = b_pk[8*ki+4]; end
                case (dut.st_q)
                    S_EMB, S_ROW: b_embed = b_embed + 1;
                    S_DA, S_DB: b_disp = b_disp + 1;
                    S_TOK, S_ACK, S_INIT, S_CFG: b_idle = b_idle + 1;
                    S_PF1, S_PF2, S_COL: begin
                        b_col = b_col + 1;
                        lw_len = lw_len + 1;
                        for (ki = 0; ki < NT; ki = ki + 1) begin
                            cl = t_smcs[ki] ? 0 : (t_ub[ki] ? 1 : 2);
                            w_cls[3*ki+cl] = w_cls[3*ki+cl] + 1;
                        end
                    end
                    default: b_die = b_die + 1;
                endcase
                if ((st_prev == S_COL) && dut.st_q != S_COL) begin
                    // end of a collect window: the tile whose RES came last decides the split
                    bt = last_res_tile;
                    b_col_sm = b_col_sm + w_cls[3*bt];
                    b_col_cmp = b_col_cmp + w_cls[3*bt+1];
                    b_col_oth = b_col_oth + w_cls[3*bt+2];
                    layer_col[layers_n] = lw_len; layer_tile[layers_n] = bt;
                    layer_cls[3*layers_n] = w_cls[3*bt]; layer_cls[3*layers_n+1] = w_cls[3*bt+1]; layer_cls[3*layers_n+2] = w_cls[3*bt+2];
                    layers_n = layers_n + 1;
                    for (ki = 0; ki < NT * 3; ki = ki + 1) w_cls[ki] = 0;
                    lw_len = 0;
                end
                for (ki = 0; ki < NT; ki = ki + 1) begin
                    if (t_smcs[ki]) c_sm_t[ki] = c_sm_t[ki] + 1;
                    if (t_ub[ki]) c_ub_t[ki] = c_ub_t[ki] + 1;
                end
            end
            if (dbg != 0 && st_prev != dut.st_q) $display("DBG %0d die state %0d", cyc, dut.st_q);
            if (dbg != 0) for (ki = 0; ki < NT; ki = ki + 1) begin
                if (t_hit[ki] || t_miss[ki] || t_pf[ki]) $display("DBG %0d tile %0d event hit=%b miss=%b pf=%b", cyc, ki, t_hit[ki], t_miss[ki], t_pf[ki]);
                if (mv_a[ki]) $display("DBG %0d moved to tile %0d", cyc, ki);
                if (mv_b[ki]) $display("DBG %0d moved from tile %0d", cyc, ki);
            end
            st_prev = dut.st_q;
            if (|{lbad_a, lbad_b, smbad}) begin
                $display("FAIL link or slow-memory monitor (see above)");
                $finish;
            end
            if (err === 1'b1 && errors == 0) fail("err raised by the die", 1, 0);
            if (errors != 0) begin
                $finish;
            end
        end
    end

    // ------------------------------------------------------------------ the host
    task step;
        begin
            @(negedge clk);
        end
    endtask

    function [31:0] xorshift;
        input [31:0] x;
        reg [31:0] y;
        begin
            y = x ^ (x << 13);
            y = y ^ (y >> 17);
            y = y ^ (y << 5);
            xorshift = y;
        end
    endfunction

    integer wait_n, base, hk;
    reg busy_any;
    integer w;
    initial begin
        if (!$value$plusargs("gdir=%s", gdir)) gdir = "../moe_tile/data";
        if (!$value$plusargs("datadir=%s", datadir)) datadir = "data";
        if (!$value$plusargs("alloc=%s", alloc)) alloc = "b8";
        if (!$value$plusargs("pattern=%s", pattern)) pattern = "uniform";
        if ($value$plusargs("pf=%d", tmp)) pf = tmp;
        if ($value$plusargs("gap=%d", tmp)) gap_i = tmp;
        if ($value$plusargs("seed=%d", tmp)) seed_i = tmp;
        if ($value$plusargs("stats=%d", tmp)) stats = tmp;
        if ($value$plusargs("dbg=%d", tmp)) dbg = tmp;
        if ($value$plusargs("warm=%d", tmp)) warm = tmp;
        if ($value$plusargs("maxcyc=%d", tmp)) maxcyc = tmp;
        if (!$value$plusargs("tokens=%s", f_tok)) $sformat(f_tok, "%0s/tokens.hex", gdir);
        if (!$value$plusargs("expect=%s", f_exp)) $sformat(f_exp, "%0s/expect_%0s_%0s.hex", gdir, alloc, pattern);
        if (!$value$plusargs("counters=%s", f_cnt)) $sformat(f_cnt, "%0s/sys_%0s_%0s_pf%0d.hex", datadir, alloc, pattern, pf);
        $sformat(path, "%0s/router_%0s.hex", gdir, pattern);
        $readmemh(path, rmem);
        $readmemh(f_tok, tokl);
        $readmemh(f_exp, expb);
        $readmemh(f_cnt, gold);
        ntok = 0;
        while (ntok < MAXTOK && ^tokl[ntok] !== 1'bx) ntok = ntok + 1;
        if (ntok == 0 || ^expb[16 * ntok - 1] === 1'bx || ^gold[16 * NT - 1] === 1'bx) begin
            $display("FAIL files: %0d tokens, expected bytes or counters missing (%0s, %0s, %0s)", ntok, f_tok, f_exp, f_cnt);
            $finish;
        end
        pf_en = (pf != 0);

        step; step; step; step;
        rst_n = 1'b1;
        step; step;
        for (hk = 0; hk < 256; hk = hk + 1) begin
            cfg_we = 1'b1; cfg_addr = hk; cfg_data = rmem[hk];
            step;
        end
        cfg_we = 1'b0;
        step;
        if (idle !== 1'b1) fail("idle after reset", idle, 1);
        start = 1'b1;
        start_cyc = cyc;
        step;
        start = 1'b0;
        for (hk = 0; hk < ntok; hk = hk + 1) begin
            wait_n = 0;
            while (tok_ready !== 1'b1 && wait_n < 400000) begin step; wait_n = wait_n + 1; end
            if (tok_ready !== 1'b1) begin
                $display("FAIL the die does not take token %0d after %0d cycles", hk, wait_n);
                $finish;
            end
            tok_valid = 1'b1;
            tok_id = tokl[hk];
            step;
            tok_valid = 1'b0;
        end
        wait_n = 0;
        while (tok_done < ntok && wait_n < 2000000) begin step; wait_n = wait_n + 1; end
        if (tok_done < ntok) begin
            $display("FAIL only %0d of %0d tokens came out", tok_done, ntok);
            $finish;
        end
        // everything the last tokens caused (PREFETCH of the next token's layer) must finish and stay quiet
        quiet_n = 0;
        wait_n = 0;
        while (quiet_n < 600 && wait_n < 400000) begin
            busy_any = (|t_ub) | (|t_smcs) | (|t_rxp) | (|t_txb) | (|t_smb) | (|mv_a) | (|mv_b) | ~idle;
            quiet_n = busy_any ? 0 : quiet_n + 1;
            step;
            wait_n = wait_n + 1;
        end
        if (quiet_n < 600) $display("FAIL the system does not become quiet after the last token");
        else begin
            if (out_n != 16 * ntok) fail("output bytes", out_n, 16 * ntok);
            if (idle !== 1'b1) fail("idle at the end", idle, 1);
            if (err !== 1'b0) fail("err", err, 0);
            for (hk = 0; hk < NT; hk = hk + 1) begin
                base = 16 * hk;
                if (ev_hit[hk] != gold[base + 0]) fail_t("act_hit events", hk, ev_hit[hk], gold[base + 0]);
                if (ev_miss[hk] != gold[base + 1]) fail_t("act_miss events", hk, ev_miss[hk], gold[base + 1]);
                if (ev_pf[hk] != gold[base + 2]) fail_t("pf_load events", hk, ev_pf[hk], gold[base + 2]);
                if (sm_words[hk] != gold[base + 3]) fail_t("slow-memory words read", hk, sm_words[hk], gold[base + 3]);
                if (sm_trans[hk] != gold[base + 4]) fail_t("slow-memory transactions", hk, sm_trans[hk], gold[base + 4]);
                if (a_pk[8*hk+3] != gold[base + 5]) fail_t("CONFIG packets sent", hk, a_pk[8*hk+3], gold[base + 5]);
                if (a_pk[8*hk+5] != gold[base + 6]) fail_t("EMBED packets sent", hk, a_pk[8*hk+5], gold[base + 6]);
                if (a_pk[8*hk+1] != gold[base + 7]) fail_t("ACT packets sent", hk, a_pk[8*hk+1], gold[base + 7]);
                if (a_pk[8*hk+2] != gold[base + 8]) fail_t("PREFETCH packets sent", hk, a_pk[8*hk+2], gold[base + 8]);
                if (b_pk[8*hk+7] != gold[base + 9]) fail_t("ACK packets", hk, b_pk[8*hk+7], gold[base + 9]);
                if (b_pk[8*hk+6] != gold[base + 10]) fail_t("ROW packets", hk, b_pk[8*hk+6], gold[base + 10]);
                if (b_pk[8*hk+4] != gold[base + 11]) fail_t("RES packets", hk, b_pk[8*hk+4], gold[base + 11]);
                if (a_bytes[hk] != gold[base + 12]) fail_t("bytes to the tile", hk, a_bytes[hk], gold[base + 12]);
                if (b_bytes[hk] != gold[base + 13]) fail_t("bytes from the tile", hk, b_bytes[hk], gold[base + 13]);
            end
            if (errors == 0) $display("PASS");
            $display("info: %0d cycles, %0d tokens, %0s %0s pf=%0d gap=%0d", cyc, ntok, alloc, pattern, pf, gap_i);
            if (stats != 0) report;
        end
        $finish;
    end

    // ------------------------------------------------------------------ statistics (+stats=1)
    // Everything between the accept of token `warm` and the last output byte (the window); the golden comparison above is
    // over the whole run. Per tile: events, words, transactions, bytes and packets inside the window, and the cycles with
    // cs_n low and with the unit busy.
    integer tk, rk, ty_i;
    integer d_sum_hit, d_sum_miss, d_sum_pf, d_sum_words, d_sum_ab, d_sum_bb;
    task report;
        begin
            $display("STAT run alloc=%0s pattern=%0s pf=%0d tokens=%0d warm=%0d gap=%0d", alloc, pattern, pf, ntok, warm, gap_i);
            $display("STAT cycles total=%0d config=%0d window=%0d window_tokens=%0d", cyc, first_tok_cyc - start_cyc, win_c1 - win_c0 + 1, ntok - warm);
            for (tk = 0; tk < ntok; tk = tk + 1)
                $display("STAT token %0d start=%0d end=%0d cycles=%0d", tk, tok_c0[tk], tok_c1[tk], tok_c1[tk] - tok_c0[tk] + 1);
            $display("STAT buckets embed=%0d die=%0d dispatch=%0d collect=%0d collect_sm=%0d collect_compute=%0d collect_other=%0d idle=%0d layers=%0d",
                     b_embed, b_die, b_disp, b_col, b_col_sm, b_col_cmp, b_col_oth, b_idle, layers_n);
            for (tk = 0; tk < layers_n; tk = tk + 1)
                $display("STAT layer %0d collect=%0d tile=%0d sm=%0d compute=%0d other=%0d", tk, layer_col[tk], layer_tile[tk],
                         layer_cls[3*tk], layer_cls[3*tk+1], layer_cls[3*tk+2]);
            for (rk = 0; rk < NT; rk = rk + 1) begin
                $display("STAT tile %0d act_hit=%0d act_miss=%0d pf_load=%0d words=%0d transactions=%0d sm_cycles=%0d unit_busy_cycles=%0d to_tile_bytes=%0d from_tile_bytes=%0d",
                         rk, e_hit[rk] - s_hit[rk], e_miss[rk] - s_miss[rk], e_pf[rk] - s_pf[rk], e_words[rk] - s_words[rk],
                         e_trans[rk] - s_trans[rk], c_sm_t[rk], c_ub_t[rk], e_ab[rk] - s_ab[rk], e_bb[rk] - s_bb[rk]);
                $display("STAT packets %0d to_tile ACT=%0d PREFETCH=%0d CONFIG=%0d EMBED=%0d from_tile RES=%0d ROW=%0d ACK=%0d", rk,
                         e_pk[8*rk+1] - s_pk[8*rk+1], e_pk[8*rk+2] - s_pk[8*rk+2], e_pk[8*rk+3] - s_pk[8*rk+3], e_pk[8*rk+5] - s_pk[8*rk+5],
                         e_pk[NT*8+8*rk+4] - s_pk[NT*8+8*rk+4], e_pk[NT*8+8*rk+6] - s_pk[NT*8+8*rk+6], e_pk[NT*8+8*rk+7] - s_pk[NT*8+8*rk+7]);
            end
        end
    endtask
endmodule
