// Self-checking bench of one moe_tile. Ports only (no RTL parameter of the tile is used), so the same file runs on the
// RTL and on the routed gate-level netlist. Prints exactly one PASS line at the end, or a line that starts with FAIL.
//
// It plays the control die, the slow memory and the observer of ONE tile:
//   - a link driver sends the messages of a tape (tiledata/tape_*.hex, written by gen_tile_vectors.py from the golden
//     model; format in its docstring) byte by byte, `l` on the last byte, and holds d, v and l until the byte moved;
//   - a slow-memory model (note 7): 24 address bits on sm_mosi, the data from the cycle after the last address bit, bit 7
//     of each word first, `cs_n` low for exactly 24 + 8n cycles; it checks the address and the length of every
//     transaction against the tape (a miss loads a record, a PREFETCH that loads too, an EMBED reads one row);
//   - a link monitor: every reply (RES for an ACT, ROW for an EMBED, ACK for a CONFIG, nothing for a PREFETCH) must
//     come in order, with the header type, the echoed tag, the right byte count (`l` on the last byte only), the echoed
//     layer and expert (or token) and the payload of the tape; d, v and l must not change until the byte moved;
//   - event counters (evt_act_hit, evt_act_miss, evt_pf_load) compared with the tape at every reply and at the end;
//   - the words read from the slow memory, counted on the wires (index table of CONFIG, records of ACT and PREFETCH, rows
//     of EMBED, and the number of transactions), compared at the end with the totals line of the tape, which the
//     generator takes from the golden cache simulator (`words_read` of the golden model, docs/moe-tile.md 4.3);
//   - a watchdog: no progress for 20000 cycles, or more than 3 million cycles.
// The slow-memory image is one of four banks (b2, b4, b8, mixed: the allocation of the records, note 4.3 decision A). A
// CONFIG line of the tape names the bank served from that CONFIG on (byte 3, not sent: the CONFIG payload is reserved 0);
// the switch happens after the tile has finished everything before it. Images: +slow_b2=, +slow_b4=, +slow_b8=,
// +slow_mixed=, and +slow= for every bank that is not given.
// All inputs change at the falling clock edge and all outputs are sampled there, so the same timing holds in zero-delay
// gate-level simulation.
//
// Plusargs: +tape=<file>  +tapedir=<folder, default tiledata>   the message tape
//           +slow=<file> +slow_b2=.. +slow_b4=.. +slow_b8=.. +slow_mixed=.. +imgdir=<folder, default +datadir=, default data>
//                     slow-memory images of the tile
//           +gaps=1   random idle cycles in v (between bytes and between messages)
//           +bp=1     random backpressure on tx_r
//           +seed=<n> seed of the random streams (default 1)
//           +stat=1   print a STAT line per message (cycle counts, see docs/moe-tile.md section 6)
//           +trace=1  print every byte, event and slow-memory transaction (debugging)
`timescale 1ns/1ps
`define CYC ($time / 10)                           // number of falling edges so far: the cycle count
module tb_moe_tile;
    localparam MAXREC  = 256;
    localparam NBANK   = 4;
    localparam IMG     = 4608;                  // words per slow-memory image (the largest is 0x1100)
    localparam STALL_LIMIT = 20000;
    localparam CYC_LIMIT   = 3000000;

    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst_n = 1'b0;

    reg  [7:0] rx_d = 8'd0;
    reg        rx_v = 1'b0, rx_l = 1'b0;
    wire       rx_r;
    wire [7:0] tx_d;
    wire       tx_v, tx_l;
    reg        tx_r = 1'b0;
    wire       sm_cs_n, sm_mosi;
    reg        sm_miso = 1'b0;
    wire       evt_hit, evt_miss, evt_pf;

    moe_tile dut (
        .clk(clk), .rst_n(rst_n),
        .rx_d(rx_d), .rx_v(rx_v), .rx_l(rx_l), .rx_r(rx_r),
        .tx_d(tx_d), .tx_v(tx_v), .tx_l(tx_l), .tx_r(tx_r),
        .sm_cs_n(sm_cs_n), .sm_mosi(sm_mosi), .sm_miso(sm_miso),
        .evt_act_hit(evt_hit), .evt_act_miss(evt_miss), .evt_pf_load(evt_pf)
    );

    // ------------------------------------------------------------------ files and options
    reg [351:0] tape [0:MAXREC-1];
    reg [7:0]   img  [0:NBANK*IMG-1];
    reg [8*200-1:0] tapedir, tapefile, datadir, imgdir, f_slow, f_slowb2, f_slowb4, f_slowb8, f_slowmx, path;
    integer nrec, gaps, bp, stat, seed, trace;
    reg     have_slow, haveb2, haveb4, haveb8, havemx;
    integer i, k;

    function [7:0] tb;                               // byte k of tape record i
        input integer ri;
        input integer ki;
        begin
            tb = tape[ri][351 - 8 * ki -: 8];
        end
    endfunction

    // ------------------------------------------------------------------ bookkeeping
    integer last_prog;
    integer errors;
    reg [31:0] rnd_gap, rnd_bp;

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

    task fail;
        input [8*80-1:0] what;
        begin
            $display("FAIL %0s (cycle %0d)", what, `CYC);
            $finish;
        end
    endtask

    task fail_i;
        input [8*60-1:0] what;
        input integer a;
        input integer b;
        begin
            $display("FAIL %0s: %0d, expected %0d (cycle %0d)", what, a, b, `CYC);
            $finish;
        end
    endtask

    // queues of what the tile must do for the messages already sent
    integer rq [0:MAXREC-1];                         // tape index of every reply to come
    integer rq_h, rq_t;
    integer sq_addr [0:MAXREC-1];
    integer sq_words [0:MAXREC-1];
    integer sq_cls [0:MAXREC-1];                     // 0 index table (CONFIG), 1 record (ACT, PREFETCH), 2 embedding row (EMBED)
    integer w_cls [0:2];                             // words read per class, counted on the wires
    integer w_tx;                                    // transactions seen
    integer sq_h, sq_t;
    integer k_first [0:MAXREC-1];                    // cycle in which the first byte of message i moved
    integer k_reply [0:MAXREC-1];                    // cycle in which the last byte of its reply moved (-1: none)
    integer sm_words_seen [0:MAXREC-1];
    integer n_hit, n_miss, n_pf;
    integer cur_bank;

    // ------------------------------------------------------------------ cycle counter, events, watchdog
    always @(negedge clk) begin
        if (rst_n) begin
            if (trace && (evt_hit === 1'b1 || evt_miss === 1'b1 || evt_pf === 1'b1)) $display("TRACE %0d event hit %b miss %b pf %b", `CYC, evt_hit, evt_miss, evt_pf);
            if (evt_hit === 1'b1) n_hit = n_hit + 1;
            if (evt_miss === 1'b1) n_miss = n_miss + 1;
            if (evt_pf === 1'b1) n_pf = n_pf + 1;
            if (^{evt_hit, evt_miss, evt_pf} === 1'bx) fail("an event output is X");
            if (`CYC - last_prog > STALL_LIMIT) fail("watchdog: no progress for 20000 cycles");
            if (`CYC > CYC_LIMIT) fail("watchdog: more than 3000000 cycles");
        end
    end

    // ------------------------------------------------------------------ slow-memory model (note 7)
    integer smc;                                     // cycles with cs_n low so far in this transaction
    reg [23:0] sm_a;
    integer sm_base, sm_n;
    integer d_cyc, d_addr;
    always @(negedge clk) begin
        if (rst_n) begin
            if (sm_cs_n === 1'b0) begin
                if (smc == 0) sm_base = cur_bank * IMG;
                last_prog = `CYC;
                if (smc < 24) begin
                    sm_a = {sm_a[22:0], sm_mosi};
                    sm_miso = 1'b0;
                end else begin
                    d_cyc  = smc - 24;
                    d_addr = sm_a + (d_cyc / 8);
                    sm_miso = (d_addr < IMG) ? img[sm_base + d_addr][7 - (d_cyc % 8)] : 1'b0;
                end
                smc = smc + 1;
            end else begin
                sm_miso = 1'b0;
                if (sm_cs_n !== 1'b1) fail("sm_cs_n is X");
                if (smc != 0) begin                  // end of a transaction
                    if (smc < 24 || ((smc - 24) % 8) != 0) fail_i("slow-memory transaction length in cycles", smc, 24);
                    sm_n = (smc - 24) / 8;
                    if (trace) $display("TRACE %0d sm transaction addr %0d words %0d", `CYC, sm_a, sm_n);
                    if (sq_h == sq_t) fail("a slow-memory transaction the tape does not expect");
                    if (sm_a != sq_addr[sq_h]) fail_i("slow-memory address", sm_a, sq_addr[sq_h]);
                    if (sm_n != sq_words[sq_h]) fail_i("slow-memory words", sm_n, sq_words[sq_h]);
                    w_cls[sq_cls[sq_h]] = w_cls[sq_cls[sq_h]] + sm_n;
                    w_tx = w_tx + 1;
                    sq_h = sq_h + 1;
                    smc = 0;
                end
            end
        end
    end

    // ------------------------------------------------------------------ link monitor and backpressure
    integer m_idx, m_cur, m_len, m_row;
    reg     p_v, p_moved, p_l;
    reg [7:0] p_d;
    reg     moved, exp_l;
    reg [7:0] exp_b;
    reg [3:0] exp_type;
    always @(negedge clk) begin
        if (rst_n) begin
            rnd_bp = xorshift(rnd_bp);
            tx_r = bp ? rnd_bp[9] : 1'b1;
            if (tx_v !== 1'b0 && tx_v !== 1'b1) fail("tx_v is X");
            moved = (tx_v === 1'b1) && tx_r;
            if (p_v && !p_moved) begin               // the sender holds d, v and l until the byte moves
                if (tx_v !== 1'b1 || tx_d !== p_d || tx_l !== p_l) fail("tx d, v or l changed before the byte moved");
            end
            if (moved) begin
                last_prog = `CYC;
                if (trace) $display("TRACE %0d tx byte %0d = %0d l=%b", `CYC, m_idx, tx_d, tx_l);
                if (m_idx == 0) begin
                    if (rq_h == rq_t) fail("a reply the tape does not expect");
                    m_cur  = rq[rq_h];
                    m_len  = (tb(m_cur, 0) == 8'd1) ? 19 : (tb(m_cur, 0) == 8'd5) ? 18 : 1;
                    exp_type = (tb(m_cur, 0) == 8'd1) ? 4'd4 : (tb(m_cur, 0) == 8'd5) ? 4'd6 : 4'd7;
                end
                if (m_idx == 0) begin
                    if (tx_d[7:4] !== exp_type) fail_i("reply type", tx_d[7:4], exp_type);
                    if (tx_d[3:0] !== tb(m_cur, 1)) fail_i("reply tag", tx_d[3:0], tb(m_cur, 1));
                end else if (m_idx == 1) begin
                    if (tx_d !== tb(m_cur, 2)) fail_i("reply byte 1 (layer or token)", tx_d, tb(m_cur, 2));
                end else if (m_idx == 2 && tb(m_cur, 0) == 8'd1) begin
                    if (tx_d !== tb(m_cur, 3)) fail_i("reply byte 2 (expert)", tx_d, tb(m_cur, 3));
                end else begin
                    m_row = m_idx - ((tb(m_cur, 0) == 8'd1) ? 3 : 2);
                    if (tx_d !== tb(m_cur, 20 + m_row)) begin
                        $display("FAIL reply payload byte %0d of message %0d: %0d, expected %0d (cycle %0d)", m_row, m_cur,
                                 $signed(tx_d), $signed(tb(m_cur, 20 + m_row)), `CYC);
                        $finish;
                    end
                end
                exp_l = (m_idx == m_len - 1);
                if (tx_l !== exp_l) begin
                    $display("FAIL tx_l is %b at reply byte %0d of %0d (cycle %0d)", tx_l, m_idx, m_len, `CYC);
                    $finish;
                end
                if (exp_l) begin                     // end of the reply: counters must be what the tape says
                    k_reply[m_cur] = `CYC;
                    if (n_hit != tb(m_cur, 36)) fail_i("evt_act_hit count at a reply", n_hit, tb(m_cur, 36));
                    if (n_miss != tb(m_cur, 37)) fail_i("evt_act_miss count at a reply", n_miss, tb(m_cur, 37));
                    if (n_pf != tb(m_cur, 38)) fail_i("evt_pf_load count at a reply", n_pf, tb(m_cur, 38));
                    rq_h = rq_h + 1;
                    m_idx = 0;
                end else begin
                    m_idx = m_idx + 1;
                end
            end
            p_v = (tx_v === 1'b1); p_moved = moved; p_d = tx_d; p_l = tx_l;
        end
    end

    // ------------------------------------------------------------------ link driver
    task idle_cycles;                                // v low for n cycles
        input integer n;
        integer j;
        begin
            rx_v = 1'b0;
            for (j = 0; j < n; j = j + 1) @(negedge clk);
        end
    endtask

    task send_byte;                                  // call at a falling edge; returns at the falling edge after the byte moved
        input [7:0] d;
        input       last;
        input integer first_of;                      // message index if this is the first byte, else -1
        begin
            if (gaps) begin
                rnd_gap = xorshift(rnd_gap);
                if (rnd_gap[2:0] > 3'd4) idle_cycles(rnd_gap[4:3]);
            end
            rx_d = d; rx_l = last; rx_v = 1'b1;
            while (rx_r !== 1'b1) begin
                if (rx_r === 1'bx) fail("rx_r is X");
                @(negedge clk);
            end
            last_prog = `CYC;                         // the byte moves at the next rising edge
            if (trace) $display("TRACE %0d rx byte %0d l=%b", `CYC, d, last);
            if (first_of >= 0) k_first[first_of] = `CYC;
            @(negedge clk);
            rx_v = 1'b0;
        end
    endtask

    task wait_idle;                                  // the tile has consumed every message and everything it caused is done
        begin
            while (!(rq_h == rq_t && sq_h == sq_t && rx_r === 1'b1)) @(negedge clk);
            repeat (30) @(negedge clk);
        end
    endtask

    integer typ, nb, bk;
    reg [7:0] hdr_b;
    task send_message;
        input integer ri;
        begin
            typ = tb(ri, 0);
            if (typ == 3) begin                      // CONFIG: the slow-memory image named by the tape from now on
                bk = tb(ri, 3);
                if (bk != cur_bank) begin
                    wait_idle;
                    cur_bank = bk;
                end
            end
            if (typ == 1 || typ == 5 || typ == 3) begin
                rq[rq_t] = ri; rq_t = rq_t + 1;
            end
            if (tb(ri, 39) != 0) begin
                sq_addr[sq_t] = {tb(ri, 40), tb(ri, 41)};
                sq_words[sq_t] = {tb(ri, 42), tb(ri, 43)};
                sq_cls[sq_t] = (typ == 3) ? 0 : (typ == 5) ? 2 : 1;
                sq_t = sq_t + 1;
            end
            nb = (typ == 1) ? 19 : (typ == 2) ? 3 : 2;
            k_reply[ri] = -1;
            for (k = 0; k < nb; k = k + 1) begin
                case (k)
                    0:       begin hdr_b = tb(ri, 1); hdr_b = {typ[3:0], hdr_b[3:0]}; send_byte(hdr_b, 1'b0, ri); end
                    1:       send_byte(tb(ri, 2), k == nb - 1, -1);
                    2:       send_byte(tb(ri, 3), k == nb - 1, -1);
                    default: send_byte(tb(ri, 4 + k - 3), k == nb - 1, -1);
                endcase
            end
        end
    endtask

    // ------------------------------------------------------------------ main
    integer last_msg_done;
    initial begin
        last_prog = 0; errors = 0; rq_h = 0; rq_t = 0; sq_h = 0; sq_t = 0;
        w_cls[0] = 0; w_cls[1] = 0; w_cls[2] = 0; w_tx = 0;
        n_hit = 0; n_miss = 0; n_pf = 0; smc = 0; m_idx = 0; p_v = 0; p_moved = 0; p_d = 0; p_l = 0; cur_bank = 0;
        sm_a = 0; sm_base = 0;
        for (i = 0; i < MAXREC; i = i + 1) tape[i] = 352'd0;
        for (i = 0; i < NBANK * IMG; i = i + 1) img[i] = 8'd0;
        if (!$value$plusargs("tapedir=%s", tapedir)) tapedir = "tiledata";
        if (!$value$plusargs("datadir=%s", datadir)) datadir = "data";
        if (!$value$plusargs("imgdir=%s", imgdir)) imgdir = datadir;
        if (!$value$plusargs("tape=%s", tapefile)) begin $display("FAIL no +tape=<file>"); $finish; end
        if (!$value$plusargs("gaps=%d", gaps)) gaps = 0;
        if (!$value$plusargs("bp=%d", bp)) bp = 0;
        if (!$value$plusargs("stat=%d", stat)) stat = 0;
        if (!$value$plusargs("seed=%d", seed)) seed = 1;
        if (!$value$plusargs("trace=%d", trace)) trace = 0;
        rnd_gap = 32'h1badc0de ^ seed;
        rnd_bp  = 32'h2545f491 ^ (seed * 7);
        have_slow = $value$plusargs("slow=%s", f_slow);
        haveb2 = $value$plusargs("slow_b2=%s", f_slowb2);
        haveb4 = $value$plusargs("slow_b4=%s", f_slowb4);
        haveb8 = $value$plusargs("slow_b8=%s", f_slowb8);
        havemx = $value$plusargs("slow_mixed=%s", f_slowmx);
        if (!have_slow && !(haveb2 && haveb4 && haveb8 && havemx)) begin $display("FAIL no +slow=<file>"); $finish; end
        if (haveb2 || have_slow) begin $sformat(path, "%0s/%0s", imgdir, haveb2 ? f_slowb2 : f_slow); $readmemh(path, img, 0 * IMG, 1 * IMG - 1); end
        if (haveb4 || have_slow) begin $sformat(path, "%0s/%0s", imgdir, haveb4 ? f_slowb4 : f_slow); $readmemh(path, img, 1 * IMG, 2 * IMG - 1); end
        if (haveb8 || have_slow) begin $sformat(path, "%0s/%0s", imgdir, haveb8 ? f_slowb8 : f_slow); $readmemh(path, img, 2 * IMG, 3 * IMG - 1); end
        if (havemx || have_slow) begin $sformat(path, "%0s/%0s", imgdir, havemx ? f_slowmx : f_slow); $readmemh(path, img, 3 * IMG, 4 * IMG - 1); end
        $sformat(path, "%0s/%0s", tapedir, tapefile);
        $readmemh(path, tape);
        nrec = 0;
        while (nrec < MAXREC && tb(nrec, 0) != 8'd0) nrec = nrec + 1;
        if (nrec == 0) begin $display("FAIL empty tape"); $finish; end
        if (nrec == MAXREC) begin $display("FAIL tape without the totals line (type 0) or longer than %0d lines", MAXREC - 1); $finish; end
        if (tb(0, 0) == 8'd3) cur_bank = tb(0, 3);

        rst_n = 1'b0;
        repeat (6) @(negedge clk);
        rst_n = 1'b1;
        @(negedge clk);
        last_prog = `CYC;
        for (i = 0; i < nrec; i = i + 1) begin
            send_message(i);
            if (gaps) begin
                rnd_gap = xorshift(rnd_gap);
                if (rnd_gap[1:0] == 2'd0) idle_cycles(rnd_gap[7:4]);
            end
        end
        rx_v = 1'b0;
        wait_idle;
        repeat (300) @(negedge clk);                 // nothing else may happen
        if (rx_r !== 1'b1) fail("the tile does not accept messages after the tape");
        if (rq_h != rq_t) fail_i("replies missing at the end", rq_t - rq_h, 0);
        if (sq_h != sq_t) fail_i("slow-memory transactions missing at the end", sq_t - sq_h, 0);
        if (n_hit != tb(nrec - 1, 36)) fail_i("evt_act_hit total", n_hit, tb(nrec - 1, 36));
        if (n_miss != tb(nrec - 1, 37)) fail_i("evt_act_miss total", n_miss, tb(nrec - 1, 37));
        if (n_pf != tb(nrec - 1, 38)) fail_i("evt_pf_load total", n_pf, tb(nrec - 1, 38));
        // the totals line (type 0) after the last message: words read from the slow memory, per class, golden
        if (w_cls[0] != {tb(nrec, 4), tb(nrec, 5)}) fail_i("words of the index table read", w_cls[0], {tb(nrec, 4), tb(nrec, 5)});
        if (w_cls[1] != {tb(nrec, 6), tb(nrec, 7)}) fail_i("words of records read", w_cls[1], {tb(nrec, 6), tb(nrec, 7)});
        if (w_cls[2] != {tb(nrec, 8), tb(nrec, 9)}) fail_i("words of embedding rows read", w_cls[2], {tb(nrec, 8), tb(nrec, 9)});
        if (w_tx != {tb(nrec, 10), tb(nrec, 11)}) fail_i("slow-memory transactions", w_tx, {tb(nrec, 10), tb(nrec, 11)});
        if (stat) begin
            for (i = 0; i < nrec; i = i + 1)
                $display("STAT %0d type %0d hit %0d miss %0d pf %0d words %0d reply_cycles %0d occupancy %0d", i, tb(i, 0),
                         tb(i, 36) - (i ? tb(i - 1, 36) : 0), tb(i, 37) - (i ? tb(i - 1, 37) : 0),
                         tb(i, 38) - (i ? tb(i - 1, 38) : 0), {tb(i, 42), tb(i, 43)} * tb(i, 39),
                         (k_reply[i] >= 0) ? k_reply[i] - k_first[i] + 1 : -1,
                         (i + 1 < nrec) ? k_first[i + 1] - k_first[i] : -1);
            $display("STAT words_read %0d index %0d records %0d embed %0d transactions %0d", w_cls[0] + w_cls[1] + w_cls[2], w_cls[0],
                     w_cls[1], w_cls[2], w_tx);
            $display("STAT cycles %0d", `CYC);
        end
        $display("PASS");
        $finish;
    end
endmodule
