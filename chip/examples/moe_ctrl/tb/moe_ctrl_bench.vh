// Body of the moe_ctrl benches (included inside a module by tb_moe_ctrl.v and tb_moe_ctrl_cycles.v).
//
// The control die moe_ctrl is the device under test; the four tiles are BEHAVIORAL models in this file, driven by the
// tape of data/ (written by gen_ctrl_vectors.py from the golden model): per tile the model checks every byte the die
// sends against the expected sequence (type, payload, length and `l` of every packet, the bytes held while the tile is
// not ready), and answers from the tape: ACK for CONFIG, ROW for EMBED, RES for ACT, with the tag of the message in the
// header, after a delay. The host side loads the router memory, pulses `start`, presents the tokens, and compares the
// 16 output bytes of every token with the golden x. Only ports of moe_ctrl are used, so the same file runs on the
// routed gate-level netlist.
//
// Timing: every input changes at the falling clock edge; the models decide at the falling edge, then look at the ports
// 4 ns later (1 ns before the rising edge, when everything has settled, also in zero-delay gate-level simulation) to
// see which bytes move at the rising edge. The ready of the die's receive engines may depend combinationally on the
// tile's valid, so a model never makes its valid depend on a ready.
//
// Plusargs (all optional except where noted): +datadir=<folder of the tapes> (default data), +tape=<name> (default
// b8_uniform, file tape_<name>.hex), +router=<pattern> (file router_<pattern>.hex, default uniform), +bits=2|4|8
// (the `prec` input, default 8; it must be the b of the tape), +pf=0|1 (pf_en and whether PREFETCH is expected; default 1),
// +runs=1|2 (the whole run twice: start, tokens, start, tokens: `start` must forget the predictions; default 1),
// +dly=<cycles> +dlyt=<cycles> +dlyr=<cycles> (a tile answers dly + t*dlyt + random(0..dlyr) cycles after it got the
// message; default 0), +gap=<0..15> (a tile's valid is held back in gap of 16 cycles, per byte), +bp=<0..15> (a tile's
// ready is low in bp of 16 cycles), +serial=1 (a tile takes no new message while an answer is due or being sent, like
// the real tile that handles one message at a time), +tokgap=<0..15> (random pause of 0..tokgap cycles before a token),
// +tokens=<k> (only the first k tokens of the tape, with everything the die sends for them; the gate-level entries),
// +seed=<n>, +badtag=<k> (the k-th RES comes back with a wrong tag: the die must raise `err`; the run ends there).
    localparam EM = 4096;                     // bytes per tile of the expected and the reply streams
    localparam QD = 8;                        // answers waiting per tile
    localparam TAPEMAX = 8192;
    localparam MAXTOK = 64;

    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst_n = 1'b0;

    // ports of the die
    reg        cfg_we = 1'b0;
    reg [7:0]  cfg_addr = 8'd0, cfg_data = 8'd0;
    reg [1:0]  prec = 2'd2;
    reg        pf_en = 1'b1;
    reg        start = 1'b0;
    reg        tok_valid = 1'b0;
    reg [3:0]  tok_id = 4'd0;
    wire       tok_ready, out_valid, out_last, idle, err;
    wire [7:0] out_data;
    wire [31:0] tx_d;
    wire [3:0]  tx_v, tx_l, rx_r;
    reg  [3:0]  tx_r = 4'd0;
    reg  [31:0] rx_d = 32'd0;
    reg  [3:0]  rx_v = 4'd0, rx_l = 4'd0;

    moe_ctrl dut (
        .clk(clk), .rst_n(rst_n),
        .cfg_we(cfg_we), .cfg_addr(cfg_addr), .cfg_data(cfg_data),
        .prec(prec), .pf_en(pf_en), .start(start),
        .tok_valid(tok_valid), .tok_ready(tok_ready), .tok_id(tok_id),
        .out_valid(out_valid), .out_data(out_data), .out_last(out_last),
        .idle(idle), .err(err),
        .tx_d(tx_d), .tx_v(tx_v), .tx_l(tx_l), .tx_r(tx_r),
        .rx_d(rx_d), .rx_v(rx_v), .rx_l(rx_l), .rx_r(rx_r));

    // ------------------------------------------------------------------ options and tape
    reg [8*200-1:0] datadir;
    reg [8*100-1:0] tapename, routername;
    reg [8*300-1:0] path;
    integer ntok_lim = 0, bits = 8, pf = 1, runs = 1, dly = 0, dlyt = 0, dlyr = 0, gap = 0, bp = 0, serial = 0, tokgap = 0;
    integer rseed = 32'h5eed0001, badtag = 0, tmp;
    reg [15:0] tapem [0:TAPEMAX-1];
    reg [7:0]  rmem [0:255];
    reg [7:0]  expb [0:4*EM-1];
    reg [7:0]  repb [0:4*EM-1];
    reg [7:0]  tokl [0:255];
    reg [7:0]  xo   [0:4095];
    integer    exp_n [0:3];
    integer    cut_e [0:4*MAXTOK-1];           // expected bytes after CONFIG and after k tokens (tape MARK lines)
    integer    cut_r [0:4*MAXTOK-1];
    integer    rep_n [0:3];
    integer    ntok = 0, nx = 0;

    // ------------------------------------------------------------------ bookkeeping
    integer errors = 0;
    integer cyc = 0;
    integer ti, ki, hi;
    reg     models_on = 1'b0;

    task fail(input [8*48-1:0] what, input integer a, input integer b);
        begin
            errors = errors + 1;
            if (errors <= 10) $display("FAIL %0s: cycle %0d: got %0d expected %0d", what, cyc, a, b);
            if (errors == 10) begin
                $display("FAIL too many errors");
                $finish;
            end
        end
    endtask

    function [3:0] rnd4;
        input dummy;
        begin
            rnd4 = $random(rseed);
        end
    endfunction

    function integer len_of;                  // packets the die sends: ACT 19, PREFETCH 3, CONFIG 2, EMBED 2
        input [3:0] ty;
        begin
            case (ty)
                4'd1:    len_of = 19;
                4'd2:    len_of = 3;
                4'd3:    len_of = 2;
                4'd5:    len_of = 2;
                default: len_of = 0;
            endcase
        end
    endfunction

    function integer replen_of;               // packets the tile sends: RES 19, ROW 18, ACK 1
        input [3:0] ty;
        begin
            case (ty)
                4'd4:    replen_of = 19;
                4'd6:    replen_of = 18;
                4'd7:    replen_of = 1;
                default: replen_of = 0;
            endcase
        end
    endfunction

    // ------------------------------------------------------------------ the four behavioral tiles
    integer    exp_ptr [0:3];
    integer    rep_ptr [0:3];                 // answer bytes sent
    integer    rep_alloc [0:3];               // answer bytes promised (queued)
    integer    q_off [0:4*QD-1];
    integer    rcv_idx [0:3];
    integer    rcv_len [0:3];
    reg [3:0]  rcv_typ [0:3];
    reg [3:0]  rcv_tag [0:3];
    reg [3:0]  q_tag [0:4*QD-1];
    integer    q_due [0:4*QD-1];
    integer    q_n [0:3];
    integer    q_head [0:3];
    reg        tx_act [0:3];
    reg        rx_clear [0:3];
    integer    tx_idx [0:3];
    integer    tx_len [0:3];
    integer    tx_off [0:3];
    reg [3:0]  tx_tag [0:3];
    reg        hold_v [0:3];
    reg [7:0]  hold_d [0:3];
    reg        hold_l [0:3];
    integer    res_count = 0;
    integer    cfg_pend = 0;                 // CONFIG received whose ACK has not been sent yet
    reg        badtag_seen = 1'b0;
    integer    msgs_in [0:3];
    reg        busy_t, vv, ll;
    reg [7:0]  dd, expd, rb;
    integer    slot, tt, ix;

    task tile_drive;                          // at the falling edge
        input integer t;
        begin
            if (rx_clear[t]) begin
                rx_v[t] = 1'b0;
                rx_l[t] = 1'b0;
                rx_clear[t] = 1'b0;
            end
            busy_t = (serial != 0) && (q_n[t] != 0 || tx_act[t]);
            tx_r[t] = !busy_t && (rnd4(0) >= bp);
            if (!tx_act[t] && q_n[t] != 0) begin
                slot = t * QD + q_head[t];
                if (cyc >= q_due[slot]) begin
                    tx_act[t] = 1'b1;
                    tx_idx[t] = 0;
                    tx_tag[t] = q_tag[slot];
                    tx_off[t] = q_off[slot];
                    tx_len[t] = replen_of(repb[t*EM + tx_off[t]][7:4]);
                    if (repb[t*EM + tx_off[t]][7:4] == 4'd4) begin
                        res_count = res_count + 1;
                        if (res_count == badtag) begin
                            tx_tag[t] = tx_tag[t] ^ 4'd1;
                            badtag_seen = 1'b1;
                        end
                    end
                end
            end
            if (tx_act[t] && !rx_v[t] && (rnd4(0) >= gap)) begin
                rb = repb[t*EM + tx_off[t] + tx_idx[t]];
                rx_d[8*t +: 8] = (tx_idx[t] == 0) ? {rb[7:4], tx_tag[t]} : rb;
                rx_l[t] = (tx_idx[t] == tx_len[t] - 1);
                rx_v[t] = 1'b1;
            end
        end
    endtask

    task tile_sample;                         // 1 ns before the rising edge
        input integer t;
        begin
            // die to tile
            vv = tx_v[t];
            dd = tx_d[8*t +: 8];
            ll = tx_l[t];
            if (hold_v[t] && !(vv === 1'b1 && dd === hold_d[t] && ll === hold_l[t]))
                fail("link byte changed before it moved", t, 0);
            hold_v[t] = (vv === 1'b1) && !tx_r[t];
            hold_d[t] = dd;
            hold_l[t] = ll;
            if (vv === 1'b1 && tx_r[t]) begin
                ix = rcv_idx[t];
                if (ix == 0) begin
                    rcv_typ[t] = dd[7:4];
                    rcv_tag[t] = dd[3:0];
                    rcv_len[t] = len_of(dd[7:4]);
                    if (dd[7:4] != 4'd3 && cfg_pend != 0) fail("message before all ACK of the CONFIG", t, cfg_pend);
                    if (rcv_len[t] == 0) begin
                        fail("unknown packet type", t, dd);
                        rcv_len[t] = 1;
                    end
                end
                if (exp_ptr[t] >= exp_n[t]) begin
                    fail("more bytes than expected", t, exp_ptr[t]);
                end else begin
                    expd = expb[t*EM + exp_ptr[t]];
                    if (ix == 0 ? ((dd & 8'hF0) !== (expd & 8'hF0)) : (dd !== expd))
                        fail("byte to tile", t * 1000 + ix, dd * 1000 + expd);
                    exp_ptr[t] = exp_ptr[t] + 1;
                end
                if (ll !== (ix == rcv_len[t] - 1)) fail("l on the wrong byte", t * 100 + ix, ll);
                if (ix == rcv_len[t] - 1 || ll === 1'b1) begin
                    rcv_idx[t] = 0;
                    msgs_in[t] = msgs_in[t] + 1;
                    if (rcv_typ[t] == 4'd3) cfg_pend = cfg_pend + 1;
                    if (rcv_typ[t] != 4'd2) begin                                   // not PREFETCH: an answer is due
                        if (rep_alloc[t] >= rep_n[t]) begin
                            fail("answer missing in the tape", t, rep_alloc[t]);
                        end else if (repb[t*EM + rep_alloc[t]][7:4] != ((rcv_typ[t] == 4'd1) ? 4'd4 : ((rcv_typ[t] == 4'd5) ? 4'd6 : 4'd7))) begin
                            fail("answer of the tape has the wrong type", t, repb[t*EM + rep_alloc[t]]);
                        end else if (q_n[t] == QD) begin
                            fail("too many answers waiting", t, 0);
                        end else begin
                            slot = t * QD + ((q_head[t] + q_n[t]) % QD);
                            q_tag[slot] = rcv_tag[t];
                            q_off[slot] = rep_alloc[t];
                            rep_alloc[t] = rep_alloc[t] + replen_of(repb[t*EM + rep_alloc[t]][7:4]);
                            q_due[slot] = cyc + dly + t * dlyt + ((dlyr > 0) ? ({$random(rseed)} % (dlyr + 1)) : 0);
                            q_n[t] = q_n[t] + 1;
                        end
                    end
                end else begin
                    rcv_idx[t] = ix + 1;
                end
            end
            // tile to die
            if (rx_v[t] && rx_r[t] === 1'b1) begin
                rx_clear[t] = 1'b1;                                         // the byte moves at the coming edge
                tx_idx[t] = tx_idx[t] + 1;
                if (tx_idx[t] == tx_len[t]) begin
                    if (repb[t*EM + tx_off[t]][7:4] == 4'd7) cfg_pend = cfg_pend - 1;
                    tx_act[t] = 1'b0;
                    rep_ptr[t] = rep_ptr[t] + tx_len[t];
                    q_head[t] = (q_head[t] + 1) % QD;
                    q_n[t] = q_n[t] - 1;
                end
            end else if (rx_v[t] && rx_r[t] !== 1'b0) begin
                fail("rx_r is unknown", t, 0);
            end
        end
    endtask

    // ------------------------------------------------------------------ output bytes
    integer out_n = 0, tok_done = 0;
    always @(negedge clk) begin
        if (models_on) begin
            cyc = cyc + 1;
            for (ti = 0; ti < 4; ti = ti + 1) tile_drive(ti);
            #4;
            for (ti = 0; ti < 4; ti = ti + 1) tile_sample(ti);
            if (out_valid === 1'b1) begin
                if (out_n >= nx) begin
                    fail("more output bytes than expected", out_n, nx);
                end else begin
                    if (out_data !== xo[out_n]) fail("output byte", out_n * 1000 + out_data, xo[out_n]);
                    if (out_last !== ((out_n % 16) == 15)) fail("out_last", out_n, out_last);
                    out_n = out_n + 1;
                    if (out_last === 1'b1) tok_done = tok_done + 1;
                end
            end else if (out_valid !== 1'b0) begin
                fail("out_valid is unknown", 0, 0);
            end
        end
    end

    // ------------------------------------------------------------------ main
    task step;
        begin
            @(negedge clk);
        end
    endtask

    task wait_cycles(input integer n);
        integer i;
        begin
            for (i = 0; i < n; i = i + 1) step;
        end
    endtask

    task split_tape;
        integer i, k, t, p;
        reg [7:0] kind;
        begin
            for (t = 0; t < 4; t = t + 1) begin
                exp_n[t] = 0;
                rep_n[t] = 0;
            end
            ntok = 0;
            nx = 0;
            k = 1;
            for (i = 0; i < TAPEMAX && k; i = i + 1) begin
                kind = tapem[i][15:8];
                if (tapem[i] === 16'hxxxx) begin
                    $display("FAIL tape has no END line");
                    $finish;
                end
                if (kind == 8'h00) k = 0;
                else if (kind == 8'h01) begin tokl[ntok] = tapem[i][7:0]; ntok = ntok + 1; end
                else if (kind == 8'h02) begin xo[nx] = tapem[i][7:0]; nx = nx + 1; end
                else if (kind >= 8'h10 && kind <= 8'h13 || (kind >= 8'h14 && kind <= 8'h17 && pf != 0)) begin
                    t = kind[1:0];
                    expb[t*EM + exp_n[t]] = tapem[i][7:0];
                    exp_n[t] = exp_n[t] + 1;
                end
                else if (kind >= 8'h14 && kind <= 8'h17) begin end
                else if (kind >= 8'h40 && kind <= 8'h43) cut_e[kind[1:0]*MAXTOK + tapem[i][7:0]] = exp_n[kind[1:0]];
                else if (kind >= 8'h48 && kind <= 8'h4b) cut_r[kind[1:0]*MAXTOK + tapem[i][7:0]] = rep_n[kind[1:0]];
                else if (kind >= 8'h20 && kind <= 8'h23) begin
                    t = kind[1:0];
                    repb[t*EM + rep_n[t]] = tapem[i][7:0];
                    rep_n[t] = rep_n[t] + 1;
                end
                else begin
                    $display("FAIL unknown tape kind %0h", kind);
                    $finish;
                end
            end
            if (ntok_lim > 0 && ntok_lim < ntok && runs == 1) begin      // only the first tokens
                for (t = 0; t < 4; t = t + 1) begin
                    exp_n[t] = cut_e[t*MAXTOK + ntok_lim];
                    rep_n[t] = cut_r[t*MAXTOK + ntok_lim];
                end
                ntok = ntok_lim;
                nx = 16 * ntok;
            end
            if (runs == 2) begin                       // the same run once more, right behind the first
                for (t = 0; t < 4; t = t + 1) begin
                    for (p = 0; p < exp_n[t]; p = p + 1) expb[t*EM + exp_n[t] + p] = expb[t*EM + p];
                    for (p = 0; p < rep_n[t]; p = p + 1) repb[t*EM + rep_n[t] + p] = repb[t*EM + p];
                    exp_n[t] = 2 * exp_n[t];
                    rep_n[t] = 2 * rep_n[t];
                end
                for (p = 0; p < ntok; p = p + 1) tokl[ntok + p] = tokl[p];
                for (p = 0; p < nx; p = p + 1) xo[nx + p] = xo[p];
                ntok = 2 * ntok;
                nx = 2 * nx;
            end
        end
    endtask

    task wait_drained;                            // every expected byte arrived and every answer was sent
        integer n, t, ok;
        begin
            ok = 0;
            for (n = 0; n < 200000 && !ok; n = n + 1) begin
                ok = 1;
                for (t = 0; t < 4; t = t + 1)
                    if (exp_ptr[t] != exp_n[t] || rep_ptr[t] != rep_n[t] || q_n[t] != 0 || tx_act[t]) ok = 0;
                if (!ok) step;
            end
            if (!ok) begin
                for (t = 0; t < 4; t = t + 1)
                    $display("info: tile %0d: %0d of %0d bytes in, %0d of %0d answer bytes out", t, exp_ptr[t], exp_n[t], rep_ptr[t], rep_n[t]);
                $display("FAIL the die did not finish the run");
                $finish;
            end
        end
    endtask

    integer run_i, tok_i, wait_n;
    initial begin
        if (!$value$plusargs("datadir=%s", datadir)) datadir = "data";
        if (!$value$plusargs("tape=%s", tapename)) tapename = "b8_uniform";
        for (ki = 0; ki < 4; ki = ki + 1) begin
            exp_ptr[ki] = 0; rep_ptr[ki] = 0; rep_alloc[ki] = 0; rcv_idx[ki] = 0; q_n[ki] = 0; q_head[ki] = 0;
            tx_act[ki] = 1'b0; rx_clear[ki] = 1'b0; hold_v[ki] = 1'b0; msgs_in[ki] = 0; tx_idx[ki] = 0; tx_len[ki] = 0;
        end
        if ($value$plusargs("bits=%d", tmp)) bits = tmp;
        if (!$value$plusargs("router=%s", routername)) routername = "uniform";
        if ($value$plusargs("pf=%d", tmp)) pf = tmp;
        if ($value$plusargs("runs=%d", tmp)) runs = tmp;
        if ($value$plusargs("tokens=%d", tmp)) ntok_lim = tmp;
        if ($value$plusargs("dly=%d", tmp)) dly = tmp;
        if ($value$plusargs("dlyt=%d", tmp)) dlyt = tmp;
        if ($value$plusargs("dlyr=%d", tmp)) dlyr = tmp;
        if ($value$plusargs("gap=%d", tmp)) gap = tmp;
        if ($value$plusargs("bp=%d", tmp)) bp = tmp;
        if ($value$plusargs("serial=%d", tmp)) serial = tmp;
        if ($value$plusargs("tokgap=%d", tmp)) tokgap = tmp;
        if ($value$plusargs("seed=%d", tmp)) rseed = tmp;
        if ($value$plusargs("badtag=%d", tmp)) badtag = tmp;
        $sformat(path, "%0s/tape_%0s.hex", datadir, tapename);
        $readmemh(path, tapem);
        $sformat(path, "%0s/router_%0s.hex", datadir, routername);
        $readmemh(path, rmem);
        split_tape;
        if (ntok == 0 || nx != 16 * ntok) begin
            $display("FAIL tape: %0d tokens, %0d output bytes", ntok, nx);
            $finish;
        end
        prec = (bits == 2) ? 2'd0 : ((bits == 4) ? 2'd1 : 2'd2);
        pf_en = (pf != 0);

        // reset, router memory
        step; step; step; step;
        rst_n = 1'b1;
        step; step;
        models_on = 1'b1;
        for (ki = 0; ki < 256; ki = ki + 1) begin
            cfg_we = 1'b1; cfg_addr = ki; cfg_data = rmem[ki];
            step;
        end
        cfg_we = 1'b0;
        step;
        if (idle !== 1'b1 || tok_ready !== 1'b0) fail("idle after reset", idle, 1);

        for (run_i = 0; run_i < runs; run_i = run_i + 1) begin
            wait_n = 0;
            while (idle !== 1'b1 && wait_n < 100000) begin step; wait_n = wait_n + 1; end
            start = 1'b1;
            step;
            start = 1'b0;
            for (tok_i = 0; tok_i < ntok / runs; tok_i = tok_i + 1) begin
                wait_n = 0;
                while (tok_ready !== 1'b1 && wait_n < 100000 && !(badtag != 0 && err === 1'b1)) begin
                    step; wait_n = wait_n + 1;
                end
                if (badtag != 0 && err === 1'b1) begin
                    tok_i = ntok;
                end else begin
                    if (tok_ready !== 1'b1) begin
                        $display("FAIL the die does not take the token %0d (run %0d)", tok_i, run_i);
                        $finish;
                    end
                    if (tokgap != 0) begin
                        wait_cycles({$random(rseed)} % (tokgap + 1));
                        if (tok_ready !== 1'b1) fail("tok_ready dropped while waiting", 0, 1);
                    end
                    tok_valid = 1'b1;
                    tok_id = tokl[run_i * (ntok / runs) + tok_i];
                    step;
                    tok_valid = 1'b0;
                    wait_n = 0;
                    while (tok_done < run_i * (ntok / runs) + tok_i + 1 && wait_n < 400000 && !(badtag != 0 && err === 1'b1)) begin
                        step; wait_n = wait_n + 1;
                    end
                    if (badtag != 0 && err === 1'b1) tok_i = ntok;
                    else if (tok_done < run_i * (ntok / runs) + tok_i + 1) begin
                        $display("FAIL no output for token %0d (run %0d) after %0d cycles", tok_i, run_i, wait_n);
                        $finish;
                    end
                end
            end
            if (badtag != 0) run_i = runs;
        end
        if (badtag != 0) begin
            wait_n = 0;
            while (err !== 1'b1 && wait_n < 2000) begin step; wait_n = wait_n + 1; end
            if (!badtag_seen) $display("FAIL the tag of RES %0d was never corrupted", badtag);
            else if (err !== 1'b1) $display("FAIL err stays low after a RES with a wrong tag");
            else if (errors == 0) begin
                $display("PASS");
                $display("info: err raised %0d cycles after the bad answer", wait_n);
            end
            $finish;
        end
        wait_drained;
        wait_cycles(300);
        for (ki = 0; ki < 4; ki = ki + 1)
            if (exp_ptr[ki] != exp_n[ki] || rep_ptr[ki] != rep_n[ki]) fail("tile traffic after the run", ki, 0);
        if (out_n != nx) fail("output bytes", out_n, nx);
        if (err !== 1'b0) fail("err", err, 0);
        if (idle !== 1'b1) fail("idle at the end", idle, 1);
`ifdef BENCH_CYCLES
        report_cycles;
`endif
        if (errors == 0) $display("PASS");
        else $display("FAIL %0d errors", errors);
        $display("info: %0d cycles, %0d tokens, %0d output bytes, tape %0s, pf=%0d, runs=%0d", cyc, ntok, out_n, tapename, pf, runs);
        $finish;
    end

    // watchdog
    initial begin
        #600_000_000;
        $display("FAIL watchdog");
        $finish;
    end
