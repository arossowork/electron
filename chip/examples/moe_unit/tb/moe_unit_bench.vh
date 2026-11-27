// Body of the moe_unit benches (included inside a module by tb_moe_unit.v and tb_moe_unit_nv8.v).
//
// The bench is a small interpreter of the tapes written by model/gen_vectors.py (format: see its docstring): weight
// memory loads, vector register loads and checks through the vector port, commands, and accumulator checks, all with
// the expected values of the golden operations. Besides the values it checks:
//   - the number of busy cycles of every command (the formulas of docs/moe-tile.md 3.6),
//   - a command is taken in the first cycle busy is low, also when the next command was presented long before (back
//     to back), and it is not taken while busy,
//   - while busy the bench drives random commands and vector writes (hostile entries): nothing may change,
//   - reserved op codes are not taken,
//   - a reset in the middle of an operation clears busy and ACC, and nothing is written afterwards.
// All inputs change at the falling clock edge and all outputs are sampled there (or a little later, for the
// combinational read port), so the same timing holds in zero-delay gate-level simulation.
// The including file may define: BENCH_NV8 (NV = 8), BENCH_P and BENCH_VL (lanes and vector length, default 8 and 16),
// BENCH_DUT (the module to instantiate, with its parameters, default `moe_unit`), BENCH_TAPE (a string: run only that
// tape, for the other widths).
`ifndef BENCH_P
`define BENCH_P 8
`endif
`ifndef BENCH_VL
`define BENCH_VL 16
`endif
`ifndef BENCH_DUT
`define BENCH_DUT moe_unit
`endif
`ifdef BENCH_NV8
    localparam NV = 8;
`else
    localparam NV = 4;
`endif
    localparam PP = `BENCH_P;
    localparam VLEN = `BENCH_VL;
    localparam MAXLINES = 8192;

    function integer clog2;
        input integer v;
        integer i;
        begin
            clog2 = 0;
            for (i = 1; i < v; i = i * 2) clog2 = clog2 + 1;
        end
    endfunction
    localparam EWB = clog2(VLEN);                                    // widths of the ports, as the unit derives them
    localparam GMB = (VLEN + PP - 1) / PP;
    localparam GWB = (GMB > 1) ? clog2(GMB) : 1;
    localparam ACCB = 15 + clog2(((2 * VLEN > 256) ? 2 * VLEN : 256) + 1);

    reg clk = 1'b0;
    always #5 clk = ~clk;
    reg rst_n = 1'b0;

    // inputs driven by the tape interpreter
    reg        i_valid = 1'b0;
    reg [2:0]  i_op = 0, i_a = 0, i_b = 0, i_d = 0;
    reg [EWB-1:0] i_n = 0;
    reg [4:0]  i_sh = 0;
    reg [9:0]  i_imm = 0;
    reg [1:0]  i_prec = 0;
    reg [GWB-1:0] i_g = 0;
    reg        i_keep = 0;
    reg        i_vw_en = 1'b0;
    reg [2:0]  i_vw_reg = 0;
    reg [EWB-1:0] i_vw_idx = 0;
    reg [7:0]  i_vw_data = 0;
    reg [2:0]  vr_reg = 0;
    reg [EWB-1:0] vr_idx = 0;
    // random commands and writes, put on the ports while the unit is busy in a hostile entry
    reg        h_enable = 1'b0, h_on = 1'b0;
    reg [2:0]  h_op = 0, h_a = 0, h_b = 0, h_d = 0;
    reg [EWB-1:0] h_n = 0, h_vidx = 0;
    reg [4:0]  h_sh = 0;
    reg [9:0]  h_imm = 0;
    reg [1:0]  h_prec = 0;
    reg [GWB-1:0] h_g = 0;
    reg        h_keep = 0;
    reg [2:0]  h_vreg = 0;
    reg [7:0]  h_vdata = 0;

    wire        cmd_valid = h_on ? 1'b1 : i_valid;
    wire [2:0]  cmd_op    = h_on ? h_op : i_op;
    wire [2:0]  cmd_a     = h_on ? h_a : i_a;
    wire [2:0]  cmd_b     = h_on ? h_b : i_b;
    wire [2:0]  cmd_d     = h_on ? h_d : i_d;
    wire [EWB-1:0] cmd_n  = h_on ? h_n : i_n;
    wire [4:0]  cmd_sh    = h_on ? h_sh : i_sh;
    wire [9:0]  cmd_imm   = h_on ? h_imm : i_imm;
    wire [1:0]  cmd_prec  = h_on ? h_prec : i_prec;
    wire [GWB-1:0] cmd_g  = h_on ? h_g : i_g;
    wire        cmd_keep  = h_on ? h_keep : i_keep;
    wire        vw_en     = h_on ? 1'b1 : i_vw_en;
    wire [2:0]  vw_reg    = h_on ? h_vreg : i_vw_reg;
    wire [EWB-1:0] vw_idx = h_on ? h_vidx : i_vw_idx;
    wire [7:0]  vw_data   = h_on ? h_vdata : i_vw_data;

    wire        busy;
    wire [7:0]  vr_data;
    wire signed [ACCB-1:0] acc;
    wire [9:0]  wm_addr;
    wire [PP-1:0] wm_data;

    `BENCH_DUT dut (
        .clk(clk), .rst_n(rst_n),
        .cmd_valid(cmd_valid), .cmd_op(cmd_op), .cmd_a(cmd_a), .cmd_b(cmd_b), .cmd_d(cmd_d), .cmd_n(cmd_n),
        .cmd_sh(cmd_sh), .cmd_imm(cmd_imm), .cmd_prec(cmd_prec), .cmd_g(cmd_g), .cmd_keep(cmd_keep), .busy(busy),
        .vw_en(vw_en), .vw_reg(vw_reg), .vw_idx(vw_idx), .vw_data(vw_data),
        .vr_reg(vr_reg), .vr_idx(vr_idx), .vr_data(vr_data),
        .acc(acc), .wm_addr(wm_addr), .wm_data(wm_data));

    // weight memory: combinational read
    reg [PP-1:0] wmem [0:1023];
    assign wm_data = wmem[wm_addr];

    // ------------------------------------------------------------------ bookkeeping
    integer errors = 0;
    integer entries = 0;
    reg     quick = 1'b0;
    reg [8*200-1:0] datadir;
    reg [8*260-1:0] path;
    reg [159:0] tape [0:MAXLINES-1];
    reg [127:0] hrng = 128'h1234_5678_9abc_def0_0fed_cba9_8765_4321;
    string          tname;
    integer         tpc;

    task fail(input [8*40-1:0] what, input integer a, input integer b);
        begin
            errors = errors + 1;
            if (errors <= 10) $display("FAIL %0s: tape %0s line %0d: got %0d expected %0d", what, tname, tpc, a, b);
            if (errors == 10) begin
                $display("FAIL too many errors");
                $finish;
            end
        end
    endtask

    task step;
        begin
            @(negedge clk);
        end
    endtask

    task wait_idle;
        integer k;
        begin
            k = 0;
            while (busy !== 1'b0) begin
                step;
                k = k + 1;
                if (k > 2000) begin
                    $display("FAIL busy stays high: tape %0s line %0d", tname, tpc);
                    $finish;
                end
            end
            h_enable = 1'b0;
        end
    endtask

    // ------------------------------------------------------------------ monitors (at the falling edge)
    integer mon_cnt = 0;
    reg     mon_prev = 1'b0;
    integer exp_cyc = 0;
    always @(negedge clk) begin
        if (busy === 1'b1) mon_cnt = mon_cnt + 1;
        else begin
            if (mon_prev && exp_cyc != 0 && mon_cnt != exp_cyc) fail("busy cycles", mon_cnt, exp_cyc);
            mon_cnt = 0;
        end
        mon_prev = (busy === 1'b1);
    end

    // hostile driver: random valid-looking commands and writes on every cycle in which the unit is busy
    always @(negedge clk) begin
        hrng = {hrng[126:0], hrng[127] ^ hrng[125] ^ hrng[100] ^ hrng[98]};
        h_on = h_enable && (busy === 1'b1);
        h_op = hrng[2:0] % 5;
        h_a = hrng[5:3] % NV; h_b = hrng[8:6] % NV; h_d = hrng[11:9] % NV;
        h_n = hrng[12 +: EWB]; h_sh = hrng[20:16]; h_imm = hrng[30:21]; h_prec = hrng[32:31];
        h_g = hrng[33 +: GWB]; h_keep = hrng[34];
        h_vreg = hrng[37:35] % NV; h_vidx = hrng[38 +: EWB]; h_vdata = hrng[49:42];
    end

    // ------------------------------------------------------------------ vector port helpers
    task vwrite(input [2:0] r, input [EWB-1:0] idx, input [7:0] v);
        begin
            i_vw_en = 1'b1; i_vw_reg = r; i_vw_idx = idx; i_vw_data = v;
            step;
            i_vw_en = 1'b0;
        end
    endtask

    reg [7:0] snap [0:8*VLEN-1];
    task read_all(input integer second);
        integer r, i;
        begin
            for (r = 0; r < NV; r = r + 1)
                for (i = 0; i < VLEN; i = i + 1) begin
                    vr_reg = r; vr_idx = i;
                    #0.1;
                    if (second == 0) snap[r * VLEN + i] = vr_data;
                    else if (vr_data !== snap[r * VLEN + i]) fail("register changed after reset", vr_data, snap[r * VLEN + i]);
                end
            step;
        end
    endtask

    // marker bytes in the registers outside [lo, lo + 3] (NV = 8 bench)
    function [7:0] marker(input integer r, input integer i);
        marker = (r * VLEN + i) * 37 + 11;
    endfunction
    task fill_others(input integer lo);
        integer r, i;
        begin
            for (r = 0; r < NV; r = r + 1)
                if (r < lo || r >= lo + 4)
                    for (i = 0; i < VLEN; i = i + 1) vwrite(r, i, marker(r, i));
        end
    endtask
    task check_others(input integer lo);
        integer r, i;
        begin
            wait_idle;
            for (r = 0; r < NV; r = r + 1)
                if (r < lo || r >= lo + 4)
                    for (i = 0; i < VLEN; i = i + 1) begin
                        vr_reg = r; vr_idx = i;
                        #0.1;
                        if (vr_data !== marker(r, i)) fail("register outside the test set changed", vr_data, marker(r, i));
                    end
            step;
        end
    endtask

    // ------------------------------------------------------------------ one command
    task do_cmd(input [127:0] d, input integer regoff);
        integer   rst_after, k;
        reg       taken;
        begin
            if (d[45]) wait_idle;
            i_valid = 1'b1;
            i_op = d[2:0];
            i_a = d[5:3] + regoff; i_b = d[8:6] + regoff; i_d = d[11:9] + regoff;
            i_n = {d[78:71], d[15:12]}; i_sh = d[20:16]; i_imm = d[30:21]; i_prec = d[32:31]; i_g = {d[80:79], d[33]};
            i_keep = d[34];
            if (d[46]) begin
                i_vw_en = 1'b1; i_vw_reg = d[49:47] + regoff; i_vw_idx = d[53:50]; i_vw_data = d[61:54];
            end
            rst_after = d[70:62];
            if (d[45]) begin
                // reserved op code: present for one cycle, busy must stay low
                step;
                i_valid = 1'b0;
                for (k = 0; k < 4; k = k + 1) begin
                    if (busy !== 1'b0) fail("reserved op taken", busy, 0);
                    step;
                end
            end else begin
                // taken at the first edge with busy low
                taken = 1'b0;
                k = 0;
                while (!taken) begin
                    if (busy === 1'b0) taken = 1'b1;
                    step;
                    k = k + 1;
                    if (k > 3000) begin
                        $display("FAIL command never completes: tape %0s line %0d", tname, tpc);
                        $finish;
                    end
                end
                i_vw_en = 1'b0;
                i_valid = 1'b0;
                if (busy !== 1'b1) fail("command not taken", busy, 1);
                exp_cyc = {d[86:81], d[43:35]};
                h_enable = d[44];
                if (rst_after != 0) begin
                    exp_cyc = 0;
                    for (k = 1; k < rst_after; k = k + 1) step;
                    rst_n = 1'b0;
                    step;
                    rst_n = 1'b1;
                    if (busy !== 1'b0) fail("busy after reset", busy, 0);
                    if (acc !== {ACCB{1'b0}}) fail("acc after reset", acc, 0);
                    if (wm_addr !== 10'd0) fail("wm_addr after reset", wm_addr, 0);
                    read_all(0);
                    for (k = 0; k < 300; k = k + 1) begin
                        step;
                        if (busy !== 1'b0) fail("busy without command", busy, 0);
                    end
                    read_all(1);
                end
            end
        end
    endtask

    // ------------------------------------------------------------------ one tape
    task run_tape(input string name, input integer regoff);
        reg [159:0] e;
        reg [7:0]   kind;
        reg [23:0]  hdr;
        reg [127:0] d;
        integer     i, n, fin;
        reg signed [ACCB-1:0] want;
        reg [7:0]   exp_byte;
        begin
            for (i = 0; i < MAXLINES; i = i + 1) tape[i] = 160'd0;
            $sformat(path, "%0s/tape_%0s.hex", datadir, name);
            $readmemh(path, tape);
            tname = name;
            tpc = 0;
            fin = 0;
            fill_others(regoff);
            while (!fin) begin
                e = tape[tpc];
                kind = e[159:152];
                hdr = e[151:128];
                d = e[127:0];
                entries = entries + 1;
                case (kind)
                    8'd0: fin = 1;
                    8'd1: begin                                  // WMEM
                        wait_idle;
                        for (i = 0; i <= hdr[13:10]; i = i + 1) wmem[(hdr[9:0] + i) % 1024] = d[PP * i +: PP];
                    end
                    8'd2: begin                                  // VWR
                        wait_idle;
                        for (i = 0; i < 16; i = i + 1) vwrite(hdr[2:0] + regoff, hdr[23:16] * 16 + i, d[8 * i +: 8]);
                    end
                    8'd3: do_cmd(d, regoff);
                    8'd4: begin                                  // CHKV
                        wait_idle;
                        for (i = 0; i <= hdr[7:4]; i = i + 1) begin
                            vr_reg = hdr[2:0] + regoff; vr_idx = hdr[23:16] * 16 + i;
                            #0.1;
                            exp_byte = d[8 * i +: 8];
                            if (vr_data !== exp_byte) fail("vector element", vr_data, exp_byte);
                        end
                        step;
                    end
                    8'd5: begin                                  // CHKACC
                        wait_idle;
                        want = d[ACCB-1:0];
                        if (acc !== want) fail("acc", acc, want);
                    end
                    8'd6: for (i = 0; i < hdr[15:0]; i = i + 1) step;
                    8'd7: if (quick) fin = 1;
                    default: begin
                        $display("FAIL unknown tape entry kind %0d: tape %0s line %0d", kind, tname, tpc);
                        $finish;
                    end
                endcase
                tpc = tpc + 1;
            end
            wait_idle;
            check_others(regoff);
        end
    endtask

    // ------------------------------------------------------------------ main
    integer r0, i0, pass;
    initial begin
        if (!$value$plusargs("datadir=%s", datadir)) datadir = "data";
        if ($value$plusargs("quick=%d", pass)) quick = (pass != 0);
        for (i0 = 0; i0 < 1024; i0 = i0 + 1) wmem[i0] = 8'd0;
        rst_n = 1'b0;
        repeat (3) @(negedge clk);
        rst_n = 1'b1;
        step;
        if (busy !== 1'b0) fail("busy after reset", busy, 0);
        if (acc !== {ACCB{1'b0}}) fail("acc after reset", acc, 0);
        if (wm_addr !== 10'd0) fail("wm_addr after reset", wm_addr, 0);
        // every register starts defined
        for (r0 = 0; r0 < NV; r0 = r0 + 1)
            for (i0 = 0; i0 < VLEN; i0 = i0 + 1) vwrite(r0, i0, 8'd0);
`ifdef BENCH_NV8
        for (pass = 0; pass < 2; pass = pass + 1) begin
            // pass 0: tapes on registers 4..7, markers in 0..3; pass 1: tapes on registers 0..3, markers in 4..7
`else
        for (pass = 0; pass < 1; pass = pass + 1) begin
`endif
`ifdef BENCH_NV8
            i0 = pass == 0 ? 4 : 0;
`else
            i0 = 0;
`endif
`ifdef BENCH_TAPE
            run_tape(`BENCH_TAPE, i0);
`else
            run_tape("matvec", i0);
            run_tape("dot", i0);
            run_tape("scale", i0);
            run_tape("vadd", i0);
            run_tape("lut", i0);
            run_tape("seq", i0);
`endif
        end
        if (errors == 0) $display("PASS");
        else $display("FAIL %0d errors", errors);
        $display("info: %0d tape entries, quick=%0d", entries, quick);
        $finish;
    end

    // watchdog
    initial begin
        #200_000_000;
        $display("FAIL watchdog");
        $finish;
    end
