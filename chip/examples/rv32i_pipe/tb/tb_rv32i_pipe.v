// Self-checking testbench for rv32i_pipe. Prints exactly one PASS line at the end, or lines starting with FAIL.
// Do not compile this file directly: tb_rtl.v (RTL, with the RVFI checker) and tb_gate.v (netlist, no RVFI) include it.
//
// What it does
//  * One 64 KiB memory behind two bus agents (instruction side, data side), both synchronous: a request accepted at a
//    clock edge is answered with the data in the next cycle; in the other cycles the data bus carries junk. Each side has
//    its own wait-state generator: always ready, random ready, random 0..7 cycle latency, sparse ready, or periodic
//    ready (period 2..4, any phase). Fixed seeds.
//  * A behavioural RV32I reference model (written here from the ISA text) runs every program to its end first, which
//    gives the expected final memory and the expected verdict (end by the store to TOHOST, or trap).
//  * With RISCV_FORMAL (RTL), every instruction the core retires over the RVFI port is compared with the model step
//    by step: pc, instruction word, register numbers and values, register result, memory address, byte masks and
//    data, next pc, and the trap flag. Without it (gate level), the final memory, the trap flag and the TOHOST
//    value are compared.
//  * A protocol check on both buses on every cycle.
//  * Test sets: the rv32ui programs (fw/hex/tests.txt), generated directed and random programs (fw/hex/tests_pipe.txt,
//    from fw/gen/gen_pipe_tests.py), directed programs built here (traps, x0, reset behaviour).
//
// Plusargs: +hexdir=<dir>; +cfgs=<mask> (bit i runs bus configuration i, default 63); +sets=<mask> (1 ISA, 2 generated
// directed, 4 random, 8 built-in directed, 16 reset tests, default 31); +nrand=<n> (random programs to run, default all);
// +nseeds=<n> (repeat the random-wait configurations with n seeds, default 1); +sweep=<0|1> (periodic ready sweep on
// the programs marked as sweep, default 1); +failfast (stop at the first error); +seed=<n>; +only=<program name> (run one program); +trace (print every retirement).
`timescale 1ns/1ps
module tb_rv32i_pipe;
    localparam [31:0] TOHOST     = 32'h1000_0000;
    localparam integer MEM_WORDS = 16384;
    localparam integer LIMIT     = 600000;      // cycles per program

    reg         clk = 1'b0;
    reg         rst_n = 1'b0;
    wire        imem_valid, dmem_valid, trap;
    reg         imem_ready = 1'b0, dmem_ready = 1'b0;
    wire [31:0] imem_addr, dmem_addr, dmem_wdata;
    reg  [31:0] imem_rdata = 32'h0, dmem_rdata = 32'h0;
    wire [3:0]  dmem_wstrb;

`ifdef RISCV_FORMAL
    wire        rvfi_valid, rvfi_trap, rvfi_halt, rvfi_intr;
    wire [63:0] rvfi_order;
    wire [31:0] rvfi_insn, rvfi_rs1_rdata, rvfi_rs2_rdata, rvfi_rd_wdata, rvfi_pc_rdata, rvfi_pc_wdata;
    wire [31:0] rvfi_mem_addr, rvfi_mem_rdata, rvfi_mem_wdata;
    wire [1:0]  rvfi_mode, rvfi_ixl;
    wire [4:0]  rvfi_rs1_addr, rvfi_rs2_addr, rvfi_rd_addr;
    wire [3:0]  rvfi_mem_rmask, rvfi_mem_wmask;
`endif

    rv32i_pipe dut (
        .clk(clk), .rst_n(rst_n),
        .imem_valid(imem_valid), .imem_ready(imem_ready), .imem_addr(imem_addr), .imem_rdata(imem_rdata),
        .dmem_valid(dmem_valid), .dmem_ready(dmem_ready), .dmem_addr(dmem_addr), .dmem_wdata(dmem_wdata),
        .dmem_wstrb(dmem_wstrb), .dmem_rdata(dmem_rdata),
        .trap(trap)
`ifdef RISCV_FORMAL
        , .rvfi_valid(rvfi_valid), .rvfi_order(rvfi_order), .rvfi_insn(rvfi_insn), .rvfi_trap(rvfi_trap),
        .rvfi_halt(rvfi_halt), .rvfi_intr(rvfi_intr), .rvfi_mode(rvfi_mode), .rvfi_ixl(rvfi_ixl),
        .rvfi_rs1_addr(rvfi_rs1_addr), .rvfi_rs2_addr(rvfi_rs2_addr), .rvfi_rs1_rdata(rvfi_rs1_rdata),
        .rvfi_rs2_rdata(rvfi_rs2_rdata), .rvfi_rd_addr(rvfi_rd_addr), .rvfi_rd_wdata(rvfi_rd_wdata),
        .rvfi_pc_rdata(rvfi_pc_rdata), .rvfi_pc_wdata(rvfi_pc_wdata), .rvfi_mem_addr(rvfi_mem_addr),
        .rvfi_mem_rmask(rvfi_mem_rmask), .rvfi_mem_wmask(rvfi_mem_wmask), .rvfi_mem_rdata(rvfi_mem_rdata),
        .rvfi_mem_wdata(rvfi_mem_wdata)
`endif
    );

    always #5 clk = ~clk;

    // ------------------------------------------------------------------ memory
    reg [31:0] mem  [0:MEM_WORDS-1];       // what the core sees
    reg [31:0] img  [0:MEM_WORDS-1];       // the program as loaded
    reg [31:0] mm   [0:MEM_WORDS-1];       // the reference model's memory
    reg [31:0] gold [0:MEM_WORDS-1];       // the model's memory at the end of its run

    function [31:0] rd_mem(input [31:0] a);
        begin rd_mem = (a < MEM_WORDS * 4) ? mem[a[15:2]] : 32'hdead_beef; end
    endfunction

    function [31:0] xorshift(input [31:0] x);
        reg [31:0] y;
        begin
            y = x ^ (x << 13);
            y = y ^ (y >> 17);
            y = y ^ (y << 5);
            xorshift = y;
        end
    endfunction

    // ------------------------------------------------------------------ bus agents (id 0: instruction, 1: data)
    integer    b_mode [0:1];     // 0 ready, 1 random, 2 latency 0..7, 3 periodic, 4 sparse
    reg [31:0] b_rng  [0:1];
    integer    b_wc   [0:1];
    reg        b_pend [0:1];
    integer    b_per  [0:1];
    integer    b_ph   [0:1];
    reg        b_hold [0:1];     // force not ready
    integer    cyc;
    reg        rdy;

    task gen_ready(input integer id, input v);
        begin
            b_rng[id] = xorshift(b_rng[id]);
            case (b_mode[id])
                0: rdy = 1'b1;
                1: rdy = b_rng[id][7];
                2: begin
                    if (!v) begin b_pend[id] = 0; rdy = 1'b0; end
                    else begin
                        if (!b_pend[id]) begin b_pend[id] = 1; b_wc[id] = b_rng[id][11:9]; end
                        if (b_wc[id] == 0) begin rdy = 1'b1; b_pend[id] = 0; end
                        else begin rdy = 1'b0; b_wc[id] = b_wc[id] - 1; end
                    end
                end
                3: rdy = (((cyc + b_ph[id]) % b_per[id]) == 0);
                default: rdy = (b_rng[id][10:8] == 3'd0);
            endcase
            if (b_hold[id]) rdy = 1'b0;
        end
    endtask

    reg        qi_v, qi_r, qd_v, qd_r;
    reg [31:0] qi_a, qd_a, qd_w;
    reg [3:0]  qd_s;
    reg        st_i, st_d;                       // the previous cycle was a request that was not accepted
    reg [31:0] pi_a, pd_a, pd_w;
    reg [3:0]  pd_s;
    reg        started;
    integer    errors, bus_errors;
    reg [31:0] junk;
    reg        ri_n, rd_n;

    task bus_error(input [8*60-1:0] what);
        begin
            bus_errors = bus_errors + 1;
            if (bus_errors <= 5) $display("FAIL bus protocol: %0s (time %0t)", what, $time);
            errors = errors + 1;
        end
    endtask

    initial begin
        b_mode[0] = 0; b_mode[1] = 0; b_rng[0] = 32'h1badc0de; b_rng[1] = 32'h2badc0de;
        b_wc[0] = 0; b_wc[1] = 0; b_pend[0] = 0; b_pend[1] = 0; b_per[0] = 2; b_per[1] = 2; b_ph[0] = 0; b_ph[1] = 0;
        b_hold[0] = 0; b_hold[1] = 0; cyc = 0; started = 0; errors = 0; bus_errors = 0; junk = 32'h5eed_0001;
        st_i = 0; st_d = 0; qi_v = 0; qi_r = 0; qd_v = 0; qd_r = 0; qi_a = 0; qd_a = 0; qd_w = 0; qd_s = 0;
        pi_a = 0; pd_a = 0; pd_w = 0; pd_s = 0;
    end

    // At every falling edge the core's outputs are settled: check the protocol, decide ready for the next rising edge.
    always @(negedge clk) begin
        if (started && rst_n) begin
            if (imem_valid === 1'b1) begin
                if (imem_addr[1:0] !== 2'b00) bus_error("imem_addr is not word aligned");
                if (trap !== 1'b0) bus_error("instruction request while trap is set");
            end else if (imem_valid !== 1'b0) bus_error("imem_valid is not 0 or 1");
            if (dmem_valid === 1'b1) begin
                if (dmem_addr[1:0] !== 2'b00) bus_error("dmem_addr is not word aligned");
                if (trap !== 1'b0) bus_error("data request while trap is set");
                if (^dmem_wstrb === 1'bx) bus_error("dmem_wstrb is X");
                if (dmem_wstrb !== 4'b0000 && (^dmem_wdata === 1'bx)) bus_error("dmem_wdata is X on a write");
            end else if (dmem_valid !== 1'b0) bus_error("dmem_valid is not 0 or 1");
            if (dmem_valid !== 1'b1 && dmem_wstrb !== 4'b0000) bus_error("write strobe without a request");
            if (trap === 1'bx) bus_error("trap is X");
            if (st_i) begin
                if (imem_valid !== 1'b1 || imem_addr !== pi_a) bus_error("an instruction request that was not accepted changed");
            end
            if (st_d) begin
                if (dmem_valid !== 1'b1 || dmem_addr !== pd_a || dmem_wstrb !== pd_s ||
                    (pd_s != 4'b0000 && dmem_wdata !== pd_w))
                    bus_error("a data request that was not accepted changed");
            end
        end
        gen_ready(0, imem_valid === 1'b1); ri_n = rdy;
        gen_ready(1, dmem_valid === 1'b1); rd_n = rdy;
        imem_ready <= ri_n;
        dmem_ready <= rd_n;
        qi_v = (imem_valid === 1'b1); qi_r = ri_n; qi_a = imem_addr;
        qd_v = (dmem_valid === 1'b1); qd_r = rd_n; qd_a = dmem_addr; qd_w = dmem_wdata; qd_s = dmem_wstrb;
        st_i = qi_v && !ri_n; st_d = qd_v && !rd_n;
        pi_a = imem_addr; pd_a = dmem_addr; pd_w = dmem_wdata; pd_s = dmem_wstrb;
    end

    // The transfer happens at the rising edge, with the values decided at the falling edge. The answer follows one
    // cycle later (#1 after the edge); without a request the data bus carries junk.
    reg        tohost_seen;
    reg [31:0] tohost_val;
    integer    tohost_cyc, rel_cyc;
    reg [31:0] old_w;
    reg        d_acc, i_acc;
    always @(posedge clk) begin
        cyc = cyc + 1;
        if (rst_n) rel_cyc = rel_cyc + 1;
        junk = xorshift(junk);
        i_acc = rst_n && qi_v && qi_r;
        d_acc = rst_n && qd_v && qd_r;
        imem_rdata <= #1 (i_acc ? rd_mem(qi_a) : junk);
        if (d_acc) begin
            if (qd_s != 4'b0000) begin
                dmem_rdata <= #1 junk;
                if (qd_a == TOHOST) begin
                    tohost_seen = 1; tohost_val = qd_w; tohost_cyc = rel_cyc;
                end else if (qd_a < MEM_WORDS * 4) begin
                    old_w = mem[qd_a[15:2]];
                    if (qd_s[0]) old_w[7:0]   = qd_w[7:0];
                    if (qd_s[1]) old_w[15:8]  = qd_w[15:8];
                    if (qd_s[2]) old_w[23:16] = qd_w[23:16];
                    if (qd_s[3]) old_w[31:24] = qd_w[31:24];
                    mem[qd_a[15:2]] <= old_w;
                end else begin
                    errors = errors + 1;
                    $display("FAIL write to unmapped address %h", qd_a);
                end
            end else begin
                dmem_rdata <= #1 rd_mem(qd_a);
            end
        end else begin
            dmem_rdata <= #1 junk;
        end
    end

    // ------------------------------------------------------------------ reference model (RV32I, written from the ISA)
    reg [31:0] mr [0:31];                // registers
    reg [31:0] mwr;                      // bit i: register i has been written
    reg [31:0] mpc;
    reg        mbug;                     // the program reads a register it never wrote
    // result of one step
    reg        x_trap, x_wr, x_tohost;
    reg [31:0] x_insn, x_npc, x_rs1v, x_rs2v, x_rdv, x_maddr, x_wdata, x_rdata, x_tval;
    reg [4:0]  x_rs1a, x_rs2a, x_rda;
    reg [3:0]  x_rmask, x_wmask;

    function [31:0] rreg(input [4:0] n);
        begin
            if (n == 5'd0) rreg = 32'd0;
            else begin
                rreg = mr[n];
                if (!mwr[n]) mbug = 1;
            end
        end
    endfunction

    function legal_insn(input [31:0] i);
        reg [2:0] f3; reg [6:0] f7;
        begin
            f3 = i[14:12]; f7 = i[31:25];
            case (i[6:0])
                7'b0110111, 7'b0010111, 7'b1101111: legal_insn = 1;
                7'b1100111: legal_insn = (f3 == 3'd0);
                7'b1100011: legal_insn = (f3 != 3'd2 && f3 != 3'd3);
                7'b0000011: legal_insn = (f3 == 3'd0 || f3 == 3'd1 || f3 == 3'd2 || f3 == 3'd4 || f3 == 3'd5);
                7'b0100011: legal_insn = (f3 == 3'd0 || f3 == 3'd1 || f3 == 3'd2);
                7'b0010011: legal_insn = (f3 == 3'd1) ? (f7 == 7'd0) : (f3 == 3'd5) ? (f7 == 7'd0 || f7 == 7'h20) : 1'b1;
                7'b0110011: legal_insn = (f7 == 7'd0) || (f7 == 7'h20 && (f3 == 3'd0 || f3 == 3'd5));
                7'b0001111: legal_insn = (f3 == 3'd0);
                default:    legal_insn = 0;
            endcase
        end
    endfunction

    reg signed [31:0] s_sa;
    reg [31:0] s_i, s_a, s_b, s_imm, s_ea, s_res, s_tgt, s_w, s_sh;
    reg        s_tk, s_wr;
    reg [2:0]  s_f3;
    reg [1:0]  s_sz;
    task model_step;
        begin
            s_i = (mpc < MEM_WORDS * 4) ? mm[mpc[15:2]] : 32'h0;
            s_f3 = s_i[14:12];
            x_insn = s_i; x_trap = 0; x_wr = 0; x_tohost = 0; x_npc = mpc + 32'd4; x_rs1a = 0; x_rs2a = 0; x_rda = 0;
            x_rs1v = 0; x_rs2v = 0; x_rdv = 0; x_maddr = 0; x_wdata = 0; x_rdata = 0; x_rmask = 0; x_wmask = 0; x_tval = 0;
            s_res = 0; s_wr = 0;
            if (mpc[1:0] != 2'b00 || !legal_insn(s_i)) x_trap = 1;
            else begin
                case (s_i[6:0])
                    7'b0110111: begin s_res = {s_i[31:12], 12'b0}; s_wr = 1; end
                    7'b0010111: begin s_res = mpc + {s_i[31:12], 12'b0}; s_wr = 1; end
                    7'b1101111: begin
                        s_tgt = mpc + {{11{s_i[31]}}, s_i[31], s_i[19:12], s_i[20], s_i[30:21], 1'b0};
                        if (s_tgt[1:0] != 2'b00) x_trap = 1;
                        else begin s_res = mpc + 32'd4; s_wr = 1; x_npc = s_tgt; end
                    end
                    7'b1100111: begin
                        x_rs1a = s_i[19:15]; x_rs1v = rreg(x_rs1a);
                        s_tgt = (x_rs1v + {{20{s_i[31]}}, s_i[31:20]}) & 32'hffff_fffe;
                        if (s_tgt[1:0] != 2'b00) x_trap = 1;
                        else begin s_res = mpc + 32'd4; s_wr = 1; x_npc = s_tgt; end
                    end
                    7'b1100011: begin
                        x_rs1a = s_i[19:15]; x_rs2a = s_i[24:20]; x_rs1v = rreg(x_rs1a); x_rs2v = rreg(x_rs2a);
                        case (s_f3)
                            3'd0: s_tk = (x_rs1v == x_rs2v);
                            3'd1: s_tk = (x_rs1v != x_rs2v);
                            3'd4: s_tk = ($signed(x_rs1v) <  $signed(x_rs2v));
                            3'd5: s_tk = ($signed(x_rs1v) >= $signed(x_rs2v));
                            3'd6: s_tk = (x_rs1v <  x_rs2v);
                            default: s_tk = (x_rs1v >= x_rs2v);
                        endcase
                        s_tgt = mpc + {{19{s_i[31]}}, s_i[31], s_i[7], s_i[30:25], s_i[11:8], 1'b0};
                        if (s_tk) begin
                            if (s_tgt[1:0] != 2'b00) x_trap = 1; else x_npc = s_tgt;
                        end
                    end
                    7'b0000011: begin
                        x_rs1a = s_i[19:15]; x_rs1v = rreg(x_rs1a);
                        s_ea = x_rs1v + {{20{s_i[31]}}, s_i[31:20]};
                        s_sz = s_f3[1:0];
                        if ((s_sz == 2'd1 && s_ea[0]) || (s_sz == 2'd2 && s_ea[1:0] != 2'b00)) x_trap = 1;
                        else begin
                            x_maddr = {s_ea[31:2], 2'b00};
                            x_rdata = (x_maddr < MEM_WORDS * 4) ? mm[x_maddr[15:2]] : 32'hdead_beef;
                            s_sh = x_rdata >> {s_ea[1:0], 3'b000};
                            case (s_f3)
                                3'd0: s_res = {{24{s_sh[7]}}, s_sh[7:0]};
                                3'd1: s_res = {{16{s_sh[15]}}, s_sh[15:0]};
                                3'd2: s_res = s_sh;
                                3'd4: s_res = {24'b0, s_sh[7:0]};
                                default: s_res = {16'b0, s_sh[15:0]};
                            endcase
                            x_rmask = ((s_sz == 2'd0) ? 4'b0001 : (s_sz == 2'd1) ? 4'b0011 : 4'b1111) << s_ea[1:0];
                            s_wr = 1;
                        end
                    end
                    7'b0100011: begin
                        x_rs1a = s_i[19:15]; x_rs2a = s_i[24:20]; x_rs1v = rreg(x_rs1a); x_rs2v = rreg(x_rs2a);
                        s_ea = x_rs1v + {{20{s_i[31]}}, s_i[31:25], s_i[11:7]};
                        s_sz = s_f3[1:0];
                        if ((s_sz == 2'd1 && s_ea[0]) || (s_sz == 2'd2 && s_ea[1:0] != 2'b00)) x_trap = 1;
                        else begin
                            x_maddr = {s_ea[31:2], 2'b00};
                            x_wmask = ((s_sz == 2'd0) ? 4'b0001 : (s_sz == 2'd1) ? 4'b0011 : 4'b1111) << s_ea[1:0];
                            x_wdata = x_rs2v << {s_ea[1:0], 3'b000};
                            if (x_maddr == TOHOST) begin x_tohost = 1; x_tval = x_rs2v; end
                            else if (x_maddr < MEM_WORDS * 4) begin
                                s_w = mm[x_maddr[15:2]];
                                if (x_wmask[0]) s_w[7:0]   = x_wdata[7:0];
                                if (x_wmask[1]) s_w[15:8]  = x_wdata[15:8];
                                if (x_wmask[2]) s_w[23:16] = x_wdata[23:16];
                                if (x_wmask[3]) s_w[31:24] = x_wdata[31:24];
                                mm[x_maddr[15:2]] = s_w;
                            end
                        end
                    end
                    7'b0010011, 7'b0110011: begin
                        x_rs1a = s_i[19:15]; x_rs1v = rreg(x_rs1a);
                        if (s_i[6:0] == 7'b0110011) begin x_rs2a = s_i[24:20]; x_rs2v = rreg(x_rs2a); s_b = x_rs2v; end
                        else s_b = {{20{s_i[31]}}, s_i[31:20]};
                        s_a = x_rs1v;
                        case (s_f3)
                            3'd0: s_res = (s_i[6:0] == 7'b0110011 && s_i[30]) ? s_a - s_b : s_a + s_b;
                            3'd1: s_res = s_a << s_b[4:0];
                            3'd2: s_res = ($signed(s_a) < $signed(s_b)) ? 32'd1 : 32'd0;
                            3'd3: s_res = (s_a < s_b) ? 32'd1 : 32'd0;
                            3'd4: s_res = s_a ^ s_b;
                            3'd5: begin
                                s_sa = s_a;
                                if (s_i[30]) begin s_sa = s_sa >>> s_b[4:0]; s_res = s_sa; end
                                else s_res = s_a >> s_b[4:0];
                            end
                            3'd6: s_res = s_a | s_b;
                            default: s_res = s_a & s_b;
                        endcase
                        s_wr = 1;
                    end
                    default: ;                                  // fence
                endcase
            end
            if (x_trap) begin
                x_maddr = 0; x_rmask = 0; x_wmask = 0; x_wdata = 0; x_rdata = 0; x_tohost = 0; x_npc = mpc;
            end else begin
                if (s_wr && s_i[11:7] != 5'd0) begin
                    x_rda = s_i[11:7]; x_rdv = s_res; mr[x_rda] = s_res; mwr[x_rda] = 1'b1;
                end
                mpc = x_npc;
            end
        end
    endtask

    task model_init;
        integer k;
        begin
            for (k = 0; k < 32; k = k + 1) mr[k] = 32'h0;
            mwr = 32'h0; mpc = 32'h0; mbug = 0;
        end
    endtask

    // ------------------------------------------------------------------ one program
    integer    m_instrs, m_cycle_limit;
    reg        m_ends_trap, m_ends_done;
    integer    img_k;

    task model_prerun;
        integer n;
        reg stop;
        begin
            for (img_k = 0; img_k < MEM_WORDS; img_k = img_k + 1) mm[img_k] = img[img_k];
            model_init;
            n = 0; stop = 0; m_ends_trap = 0; m_ends_done = 0;
            while (!stop && n < 3000000) begin
                model_step;
                n = n + 1;
                if (x_trap) begin stop = 1; m_ends_trap = 1; end
                else if (x_tohost) begin stop = 1; m_ends_done = (x_tval == 32'd1); end
            end
            m_instrs = n;
            for (img_k = 0; img_k < MEM_WORDS; img_k = img_k + 1) gold[img_k] = mm[img_k];
            if (!stop) begin errors = errors + 1; $display("FAIL model: program does not end"); end
            if (mbug) begin errors = errors + 1; $display("FAIL test bug: the program reads a register it never wrote"); end
        end
    endtask

    task do_reset;
        begin
            @(negedge clk);
            #1 rst_n = 1'b0;
            repeat (3) @(negedge clk);
            #1 rst_n = 1'b1;
            started = 1;
            tohost_seen = 0; tohost_val = 0; tohost_cyc = 0; rel_cyc = 0;
        end
    endtask

    // the memory of the core and the checker's own copy of the program, from `img`
    task load_img;
        begin
            for (img_k = 0; img_k < MEM_WORDS; img_k = img_k + 1) mem[img_k] = img[img_k];
        end
    endtask

    task clear_img;
        begin
            for (img_k = 0; img_k < MEM_WORDS; img_k = img_k + 1) img[img_k] = 32'h0;
        end
    endtask

    // ------------------------------------------------------------------ RVFI checker
    reg        chk_on;
    reg        chk_done;           // the store to TOHOST has retired
    reg        chk_dead;           // the model stopped on a trap: nothing may retire any more
    integer    chk_n;
    reg [63:0] chk_order;
    reg [8*100-1:0] cur_name;
    reg [31:0] mskw, pre_pc;
    reg [8*64-1:0] only_name;
    integer only_set, trace;
`ifdef RISCV_FORMAL
    task rv_error(input [8*50-1:0] what);
        begin
            errors = errors + 1;
            if (errors < 12) $display("FAIL rvfi %0s: %0s (instruction %0d, pc %h, insn %h)", cur_name, what, chk_n, rvfi_pc_rdata, rvfi_insn);
        end
    endtask

    always @(negedge clk) begin
        if (chk_on && rst_n && rvfi_valid === 1'b1) begin
            if (chk_dead) rv_error("instruction retired after the trap");
            else begin
                pre_pc = mpc;
                model_step;
                if (trace) $display("TRACE %0d pc %h insn %h npc %h rd x%0d=%h trap %b | model pc %h insn %h npc %h trap %b si %h tgt %h t=%0t", chk_n, rvfi_pc_rdata, rvfi_insn, rvfi_pc_wdata, rvfi_rd_addr, rvfi_rd_wdata, rvfi_trap, pre_pc, x_insn, x_npc, x_trap, s_i, s_tgt, $time);
                if (mbug) begin errors = errors + 1; $display("FAIL test bug: read of a register that was never written (pc %h)", rvfi_pc_rdata); mbug = 0; end
                if (rvfi_order !== chk_order) rv_error("rvfi_order");
                if (rvfi_pc_rdata !== pre_pc) rv_error("pc_rdata");
                else if (rvfi_insn !== x_insn) rv_error("insn");
                else begin
                    if (rvfi_trap !== x_trap) rv_error("trap");
                    if (rvfi_intr !== 1'b0 || rvfi_mode !== 2'd3 || rvfi_ixl !== 2'd1) rv_error("intr/mode/ixl");
                    if (!x_trap) begin
                        if (rvfi_rs1_addr !== x_rs1a) rv_error("rs1_addr");
                        if (rvfi_rs2_addr !== x_rs2a) rv_error("rs2_addr");
                        if (rvfi_rs1_rdata !== x_rs1v) rv_error("rs1_rdata");
                        if (rvfi_rs2_rdata !== x_rs2v) rv_error("rs2_rdata");
                        if (rvfi_rd_addr !== x_rda) rv_error("rd_addr");
                        if (rvfi_rd_wdata !== x_rdv) rv_error("rd_wdata");
                        if (rvfi_pc_wdata !== x_npc) rv_error("pc_wdata");
                        if (rvfi_mem_rmask !== x_rmask) rv_error("mem_rmask");
                        if (rvfi_mem_wmask !== x_wmask) rv_error("mem_wmask");
                        if (x_rmask != 0 || x_wmask != 0) if (rvfi_mem_addr !== x_maddr) rv_error("mem_addr");
                        mskw = {{8{x_rmask[3]}}, {8{x_rmask[2]}}, {8{x_rmask[1]}}, {8{x_rmask[0]}}};
                        if ((rvfi_mem_rdata & mskw) !== (x_rdata & mskw)) rv_error("mem_rdata");
                        mskw = {{8{x_wmask[3]}}, {8{x_wmask[2]}}, {8{x_wmask[1]}}, {8{x_wmask[0]}}};
                        if ((rvfi_mem_wdata & mskw) !== (x_wdata & mskw)) rv_error("mem_wdata");
                    end else begin
                        if (rvfi_rd_addr !== 5'd0 || rvfi_mem_rmask !== 4'd0 || rvfi_mem_wmask !== 4'd0) rv_error("trap has an effect");
                    end
                end
                chk_order = chk_order + 1; chk_n = chk_n + 1;
                if (x_trap) chk_dead = 1;
                if (x_tohost) chk_done = 1;
            end
        end
    end
`endif

    // Run the program in `mem` (and `img`) once. exp_trap: 1 the program must end in a trap, 0 it must end with the
    // store of 1 to TOHOST. Compares memory with the model's end state and the bus behaviour after the end.
    integer    run_end;            // 0 done, 1 trap, 2 limit
    integer    p_cycles, p_instrs;
    integer    runs_total;
    task run_checked(input integer exp_trap);
        integer c, k, bad;
        reg ended;
        begin
            model_prerun;
            if (m_ends_trap != exp_trap || (!exp_trap && !m_ends_done)) begin
                errors = errors + 1;
                $display("FAIL %0s: the model says trap=%0d done=%0d, the test expects trap=%0d", cur_name, m_ends_trap, m_ends_done, exp_trap);
            end
            load_img;
            do_reset;
            // the checker starts a fresh model (its memory is the program image)
            for (k = 0; k < MEM_WORDS; k = k + 1) mm[k] = img[k];
            model_init;
            chk_order = 0; chk_n = 0; chk_done = 0; chk_dead = 0; chk_on = 1;
            c = 0; run_end = 2; ended = 0;
            while (c < LIMIT && !ended) begin
                @(negedge clk);
                c = c + 1;
                if (exp_trap) begin if (trap === 1'b1) begin run_end = 1; ended = 1; end end
                else if (tohost_seen) begin run_end = 0; ended = 1; end
                else if (trap === 1'b1) begin run_end = 1; ended = 1; end
            end
            p_cycles = tohost_cyc; p_instrs = m_instrs;
            if (!ended) begin
                errors = errors + 1; $display("FAIL %0s: no end after %0d cycles", cur_name, LIMIT);
            end else if (exp_trap && run_end != 1) begin
                errors = errors + 1; $display("FAIL %0s: no trap", cur_name);
            end else if (!exp_trap && run_end == 1) begin
                errors = errors + 1; $display("FAIL %0s: unexpected trap", cur_name);
            end else if (!exp_trap && tohost_val !== 32'd1) begin
                errors = errors + 1; $display("FAIL %0s: test case %0d failed", cur_name, tohost_val >> 1);
            end
            // let the pipeline drain: every retirement is still checked, and nothing may happen on the buses after a trap
            for (k = 0; k < 40; k = k + 1) begin
                @(negedge clk);
                if (exp_trap && ended) begin
                    if (trap !== 1'b1 || imem_valid !== 1'b0 || dmem_valid !== 1'b0) begin
                        errors = errors + 1; $display("FAIL %0s: after the trap: trap %b imem_valid %b dmem_valid %b", cur_name, trap, imem_valid, dmem_valid); k = 99;
                    end
                end
                if (!exp_trap && ended && trap !== 1'b0) begin errors = errors + 1; $display("FAIL %0s: trap after the end", cur_name); k = 99; end
            end
            @(posedge clk);                 // the checker (falling edge) is done with this program
            chk_on = 0;
`ifdef RISCV_FORMAL
            if (ended && (exp_trap ? !chk_dead : !chk_done)) begin
                errors = errors + 1; $display("FAIL %0s: the core did not retire the last instruction (%0d retired of %0d)", cur_name, chk_n, m_instrs);
            end
            if (ended && chk_n < m_instrs) begin
                errors = errors + 1; $display("FAIL %0s: %0d instructions retired, the model needs %0d", cur_name, chk_n, m_instrs);
            end
`endif
            bad = 0;
            for (k = 0; k < MEM_WORDS; k = k + 1)
                if (mem[k] !== gold[k]) begin
                    bad = bad + 1;
                    if (bad <= 3) $display("FAIL %0s: memory word %0d (address %h) is %h, expected %h", cur_name, k, k * 4, mem[k], gold[k]);
                end
            if (bad != 0) errors = errors + 1;
            runs_total = runs_total + 1;
        end
    endtask

    // ------------------------------------------------------------------ bus configurations
    // 0 ready/ready, 1 imem random, 2 dmem random, 3 both random, 4 both latency, 5 both sparse
    integer seed_base;
    task set_cfg(input integer cfg, input integer seed);
        begin
            case (cfg)
                0: begin b_mode[0] = 0; b_mode[1] = 0; end
                1: begin b_mode[0] = 1; b_mode[1] = 0; end
                2: begin b_mode[0] = 0; b_mode[1] = 1; end
                3: begin b_mode[0] = 1; b_mode[1] = 1; end
                4: begin b_mode[0] = 2; b_mode[1] = 2; end
                default: begin b_mode[0] = 4; b_mode[1] = 4; end
            endcase
            b_rng[0] = 32'h1badc0de + 32'h9e3779b9 * (cfg * 16 + seed + 1);
            b_rng[1] = 32'h2badc0de + 32'h7f4a7c15 * (cfg * 16 + seed + 1);
            b_wc[0] = 0; b_wc[1] = 0; b_pend[0] = 0; b_pend[1] = 0;
        end
    endtask
    task set_periodic(input integer pi, input integer phi, input integer pd, input integer phd);
        begin
            b_mode[0] = 3; b_mode[1] = 3; b_per[0] = pi; b_ph[0] = phi; b_per[1] = pd; b_ph[1] = phd;
        end
    endtask

    function [8*8-1:0] cfg_name(input integer c);
        begin
            case (c)
                0: cfg_name = "ready";
                1: cfg_name = "i-rand";
                2: cfg_name = "d-rand";
                3: cfg_name = "rand";
                4: cfg_name = "latency";
                default: cfg_name = "sparse";
            endcase
        end
    endfunction

    // ------------------------------------------------------------------ test lists
    reg [8*256-1:0] hexdir;
    integer cfgs, sets, nrand, nseeds, sweep;
    integer isa_instr, isa_cyc, rnd_instr, rnd_cyc, pipe_instr, pipe_cyc;
    integer failfast;

    // +failfast stops at the first error (for the mutation runs)
    always @(errors) if (failfast != 0 && errors != 0) begin
        $display("FAIL stopped at the first error (+failfast)");
        $finish;
    end

    task load_hex(input [8*64-1:0] name);
        reg [8*320-1:0] path;
        integer f, wi;
        reg [31:0] w;
        begin
            $sformat(path, "%0s/%0s.hex", hexdir, name);
            f = $fopen(path, "r");
            clear_img;
            if (f == 0) begin
                errors = errors + 1; $display("FAIL cannot open %0s", path);
            end else begin
                wi = 0;
                while ($fscanf(f, "%h\n", w) == 1) begin img[wi] = w; wi = wi + 1; end
                $fclose(f);
            end
        end
    endtask

    task run_cfgs(input [8*64-1:0] name, input integer exp_trap, input integer kind);
        integer c, s, nrep;
        begin
          if (!only_set || name == only_name) begin
            for (c = 0; c < 6; c = c + 1) begin
                if ((cfgs >> c) & 1) begin
                    nrep = (c == 0) ? 1 : nseeds;
                    for (s = 0; s < nrep; s = s + 1) begin
                        set_cfg(c, s + seed_base);
                        load_hex(name);
                        $sformat(cur_name, "%0s (%0s)", name, cfg_name(c));
                        run_checked(exp_trap);
                        if (c == 0 && !exp_trap) begin
                            if (kind == 0) begin isa_instr = isa_instr + p_instrs; isa_cyc = isa_cyc + p_cycles; end
                            if (kind == 1) begin pipe_instr = pipe_instr + p_instrs; pipe_cyc = pipe_cyc + p_cycles; end
                            if (kind == 2) begin rnd_instr = rnd_instr + p_instrs; rnd_cyc = rnd_cyc + p_cycles; end
                        end
                    end
                end
            end
          end
        end
    endtask

    // every phase of periodic ready on both buses (periods 2, 3, 4; phase 0..period-1) for one program
    task run_sweep(input [8*64-1:0] name, input integer exp_trap);
        integer pi, phi, pd, phd;
        begin
            for (pi = 2; pi <= 4; pi = pi + 1)
                for (phi = 0; phi < pi; phi = phi + 1)
                    for (pd = 2; pd <= 4; pd = pd + 1)
                        for (phd = 0; phd < pd; phd = phd + 1) begin
                            set_periodic(pi, phi, pd, phd);
                            load_hex(name);
                            $sformat(cur_name, "%0s (periodic i%0d.%0d d%0d.%0d)", name, pi, phi, pd, phd);
                            run_checked(exp_trap);
                        end
        end
    endtask

    // ------------------------------------------------------------------ instruction encoders (built-in directed tests)
    function [31:0] i_type(input integer imm, input [4:0] rs1, input [2:0] f3, input [4:0] rd, input [6:0] op);
        reg [11:0] v;
        begin v = imm; i_type = {v, rs1, f3, rd, op}; end
    endfunction
    function [31:0] s_type(input integer imm, input [4:0] rs2, input [4:0] rs1, input [2:0] f3);
        reg [11:0] v;
        begin v = imm; s_type = {v[11:5], rs2, rs1, f3, v[4:0], 7'b0100011}; end
    endfunction
    function [31:0] b_type(input integer imm, input [4:0] rs2, input [4:0] rs1, input [2:0] f3);
        reg [12:0] v;
        begin v = imm; b_type = {v[12], v[10:5], rs2, rs1, f3, v[4:1], v[11], 7'b1100011}; end
    endfunction
    function [31:0] u_type(input [19:0] imm, input [4:0] rd, input [6:0] op);
        begin u_type = {imm, rd, op}; end
    endfunction
    function [31:0] j_type(input integer imm, input [4:0] rd);
        reg [20:0] v;
        begin v = imm; j_type = {v[20], v[10:1], v[11], v[19:12], rd, 7'b1101111}; end
    endfunction
    function [31:0] r_type(input [6:0] f7, input [4:0] rs2, input [4:0] rs1, input [2:0] f3, input [4:0] rd);
        begin r_type = {f7, rs2, rs1, f3, rd, 7'b0110011}; end
    endfunction

    localparam [6:0] OP_IMM = 7'b0010011, OP_LOAD = 7'b0000011, OP_JALR = 7'b1100111;

    integer wp;
    task put(input [31:0] w);
        begin img[wp] = w; wp = wp + 1; end
    endtask
    task put_done;                                     // lui x31,0x10000; addi x30,x0,1; sw x30,0(x31); j .
        begin
            put(u_type(20'h10000, 5'd31, 7'b0110111));
            put(i_type(1, 5'd0, 3'b000, 5'd30, OP_IMM));
            put(s_type(0, 5'd30, 5'd31, 3'b010));
            put(j_type(0, 5'd0));
        end
    endtask
    task put_prologue;                                 // x1 = 5; sw x1,0x100(x0)
        begin
            put(i_type(5, 5'd0, 3'b000, 5'd1, OP_IMM));
            put(s_type(256, 5'd1, 5'd0, 3'b010));
        end
    endtask
    task put_after;                                    // must not run after a trap: sw x1,0x104(x0)
        begin
            put(s_type(260, 5'd1, 5'd0, 3'b010));
            put_done;
        end
    endtask

    // a trap case: prologue, the instruction, then code that must not run, in the bus configurations
    task trap_case(input [8*40-1:0] name, input [31:0] w);
        integer c;
        begin
            for (c = 0; c < 6; c = c + 1)
                if ((cfgs >> c) & 1) begin
                    set_cfg(c, seed_base);
                    clear_img; wp = 0;
                    put_prologue; put(w); put_after;
                    $sformat(cur_name, "%0s (%0s)", name, cfg_name(c));
                    run_checked(1);
                    if (mem[32'h40] !== 32'd5) begin errors = errors + 1; $display("FAIL %0s: code before the trap did not run", cur_name); end
                    if (mem[32'h41] !== 32'd0) begin errors = errors + 1; $display("FAIL %0s: code after the trap ran", cur_name); end
                end
        end
    endtask

    reg [31:0] illegal [0:23];
    initial begin
        illegal[0]  = 32'h0000_0000;
        illegal[1]  = 32'hffff_ffff;
        illegal[2]  = 32'h3020_0073;                                   // mret
        illegal[3]  = 32'h3057_1073;                                   // csrrw
        illegal[4]  = 32'h0000_100f;                                   // fence.i
        illegal[5]  = r_type(7'b0000001, 5'd2, 5'd1, 3'b000, 5'd3);    // mul
        illegal[6]  = 32'h0000_4501;                                   // a compressed instruction
        illegal[7]  = r_type(7'b0100000, 5'd2, 5'd1, 3'b001, 5'd3);    // sll with funct7 = 0100000
        illegal[8]  = i_type(32'h400 | 1, 5'd1, 3'b001, 5'd3, OP_IMM);// slli with funct7 = 0100000
        illegal[9]  = r_type(7'b0100000, 5'd2, 5'd1, 3'b111, 5'd3);    // and with funct7 = 0100000
        illegal[10] = i_type(0, 5'd0, 3'b011, 5'd3, OP_LOAD);          // ld
        illegal[11] = s_type(0, 5'd1, 5'd0, 3'b011);                   // sd
        illegal[12] = b_type(8, 5'd0, 5'd0, 3'b010);                   // branch funct3 = 010
        illegal[13] = i_type(0, 5'd0, 3'b001, 5'd3, OP_JALR);          // jalr funct3 = 001
        illegal[14] = {25'b0, 7'b0101111};                             // AMO
        illegal[15] = {25'b0, 7'b0000111};                             // LOAD-FP
        illegal[16] = {25'b0, 7'b0111011};                             // OP-32
        illegal[17] = {25'b0, 7'b0001011};                             // custom-0
        illegal[18] = {25'b0, 7'b1010011};                             // OP-FP
        illegal[19] = i_type(0, 5'd0, 3'b010, 5'd0, 7'b0001111);       // fence funct3 = 010
        illegal[20] = i_type(32'h105, 5'd0, 3'b000, 5'd0, 7'b1110011); // wfi
        illegal[21] = i_type(0, 5'd0, 3'b100, 5'd0, 7'b1110011);       // SYSTEM funct3 = 100
        illegal[22] = i_type(0, 5'd0, 3'b101, 5'd3, OP_IMM) | 32'h2000_0000; // srli with funct7 bit 5 set
        illegal[23] = i_type(0, 5'd0, 3'b111, 5'd3, 7'b1100111);       // jalr funct3 = 111
    end

    task directed;
        integer n, c;
        begin
            trap_case("ecall",  32'h0000_0073);
            trap_case("ebreak", 32'h0010_0073);
            for (n = 0; n < 24; n = n + 1) trap_case("illegal", illegal[n]);
            trap_case("lw  @+1", i_type(32'h101, 5'd0, 3'b010, 5'd3, OP_LOAD));
            trap_case("lw  @+2", i_type(32'h102, 5'd0, 3'b010, 5'd3, OP_LOAD));
            trap_case("lh  @+1", i_type(32'h101, 5'd0, 3'b001, 5'd3, OP_LOAD));
            trap_case("lhu @+3", i_type(32'h103, 5'd0, 3'b101, 5'd3, OP_LOAD));
            trap_case("sw  @+3", s_type(32'h10b, 5'd1, 5'd0, 3'b010));
            trap_case("sh  @+1", s_type(32'h10d, 5'd1, 5'd0, 3'b001));
            trap_case("jal  +6",  j_type(6, 5'd2));
            trap_case("beq  +6",  b_type(6, 5'd0, 5'd0, 3'b000));
            trap_case("bge  +6",  b_type(6, 5'd0, 5'd0, 3'b101));
            trap_case("jalr +2",  i_type(2, 5'd0, 3'b000, 5'd2, OP_JALR));
            trap_case("jalr 6",   i_type(7, 5'd0, 3'b000, 5'd2, OP_JALR));
            for (c = 0; c < 6; c = c + 1) begin
                if ((cfgs >> c) & 1) begin
                    set_cfg(c, seed_base);
                    // things that must not trap
                    clear_img; wp = 0;
                    put(i_type(5, 5'd0, 3'b000, 5'd1, OP_IMM));
                    put(s_type(256, 5'd1, 5'd0, 3'b010));
                    put(b_type(6, 5'd0, 5'd1, 3'b000));                      // beq x1,x0,+6: not taken
                    put(i_type(32'h102, 5'd0, 3'b001, 5'd3, OP_LOAD));       // lh
                    put(i_type(32'h103, 5'd0, 3'b000, 5'd3, OP_LOAD));       // lb
                    put(s_type(32'h105, 5'd1, 5'd0, 3'b000));                // sb
                    put(s_type(32'h106, 5'd1, 5'd0, 3'b001));                // sh
                    put(32'h0ff0_000f);                                      // fence
                    put(i_type(41, 5'd0, 3'b000, 5'd2, OP_JALR));            // jalr x2, 41(x0): to 40
                    put(32'h0000_0000);                                      // skipped
                    put_done;
                    $sformat(cur_name, "no-trap cases (%0s)", cfg_name(c));
                    run_checked(0);
                    if (mem[32'h41] !== 32'h0005_0500 || mem[32'h40] !== 32'd5) begin
                        errors = errors + 1; $display("FAIL no-trap cases: memory %h %h", mem[32'h40], mem[32'h41]);
                    end
                    // x0 stays zero
                    clear_img; wp = 0;
                    img[32'h42] = 32'hdead_beef; img[32'h40] = 32'hffff_ffff; img[32'h41] = 32'hffff_ffff; img[32'h43] = 32'hffff_ffff;
                    put(i_type(5, 5'd0, 3'b000, 5'd0, OP_IMM));
                    put(u_type(20'h12345, 5'd0, 7'b0110111));
                    put(u_type(20'h12345, 5'd0, 7'b0010111));
                    put(i_type(32'h108, 5'd0, 3'b010, 5'd0, OP_LOAD));
                    put(j_type(4, 5'd0));
                    put(i_type(28, 5'd0, 3'b000, 5'd0, OP_JALR));
                    put(32'h0000_0000);
                    put(s_type(256, 5'd0, 5'd0, 3'b010));
                    put(r_type(7'b0, 5'd0, 5'd0, 3'b000, 5'd0));
                    put(s_type(260, 5'd0, 5'd0, 3'b010));
                    put(r_type(7'b0, 5'd0, 5'd0, 3'b100, 5'd3));
                    put(s_type(268, 5'd3, 5'd0, 3'b010));
                    put(s_type(264, 5'd0, 5'd0, 3'b010));
                    put_done;
                    $sformat(cur_name, "x0 stays zero (%0s)", cfg_name(c));
                    run_checked(0);
                    if (mem[32'h40] !== 0 || mem[32'h41] !== 0 || mem[32'h42] !== 0 || mem[32'h43] !== 0) begin
                        errors = errors + 1; $display("FAIL x0 stays zero: %h %h %h %h", mem[32'h40], mem[32'h41], mem[32'h42], mem[32'h43]);
                    end
                end
            end
        end
    endtask

    // ------------------------------------------------------------------ reset behaviour
    task check_first_fetch(input [8*40-1:0] what);
        begin
            if (imem_valid !== 1'b1 || imem_addr !== 32'h0 || dmem_valid !== 1'b0 || dmem_wstrb !== 4'b0 || trap !== 1'b0) begin
                errors = errors + 1;
                $display("FAIL reset (%0s): not fetching address 0 with an idle data bus: ivalid %b iaddr %h dvalid %b dwstrb %b trap %b",
                         what, imem_valid, imem_addr, dmem_valid, dmem_wstrb, trap);
            end
        end
    endtask

    // abort a program at a given cycle (random bus waits), reset, run it again from the start with the full check
    task reset_midrun(input [8*64-1:0] name, input integer cfg, input integer at_cycle, input integer hold_d, input integer hold_i);
        integer k;
        begin
            set_cfg(cfg, seed_base + at_cycle);
            load_hex(name);
            load_img;
            do_reset;
            chk_on = 0;
            repeat (at_cycle) @(negedge clk);
            // the data hold starts at the first data request seen from the given cycle on (the cycle of that request
            // depends on the pipeline timing, so a fixed cycle would not always find one)
            if (hold_d) begin
                k = 0;
                while (dmem_valid !== 1'b1 && k < 400) begin @(negedge clk); k = k + 1; end
                b_hold[1] = 1;
            end
            if (hold_i) b_hold[0] = 1;
            if (hold_d || hold_i) repeat (12) @(negedge clk);       // let a request wait on the bus
            if ((hold_d && dmem_valid !== 1'b1) || (hold_i && imem_valid !== 1'b1)) begin
                errors = errors + 1; $display("FAIL reset test setup: no request is waiting on the bus (d%0d i%0d at %0d)", hold_d, hold_i, at_cycle);
            end
            #1 rst_n = 1'b0;
            @(negedge clk);
            check_first_fetch("one cycle after rst_n low");
            @(negedge clk);
            check_first_fetch("still in reset");
            b_hold[0] = 0; b_hold[1] = 0;
            // the aborted accesses must not have changed anything that the program image does not have: reload memory
            // while the core is in reset, then run it for real
            for (k = 0; k < MEM_WORDS; k = k + 1) mem[k] = img[k];
            #1 rst_n = 1'b1;
            tohost_seen = 0;
            $sformat(cur_name, "reset in the middle of %0s at %0d (hold d%0d i%0d)", name, at_cycle, hold_d, hold_i);
            // the real run, started like a normal one except that the core is already running from reset
            model_prerun;
            for (k = 0; k < MEM_WORDS; k = k + 1) mm[k] = img[k];
            model_init;
            chk_order = 0; chk_n = 0; chk_done = 0; chk_dead = 0; chk_on = 1; rel_cyc = 0;
            k = 0;
            while (k < LIMIT && !tohost_seen) begin @(negedge clk); k = k + 1; end
            repeat (40) @(negedge clk);
            @(posedge clk);
            chk_on = 0;
            if (!tohost_seen || tohost_val !== 32'd1) begin errors = errors + 1; $display("FAIL %0s: the program did not finish", cur_name); end
`ifdef RISCV_FORMAL
            if (chk_n < m_instrs) begin errors = errors + 1; $display("FAIL %0s: %0d retired, model %0d", cur_name, chk_n, m_instrs); end
`endif
            k = 0;
            for (img_k = 0; img_k < MEM_WORDS; img_k = img_k + 1) if (mem[img_k] !== gold[img_k]) k = k + 1;
            if (k != 0) begin errors = errors + 1; $display("FAIL %0s: %0d memory words differ", cur_name, k); end
            runs_total = runs_total + 1;
        end
    endtask

    task reset_tests;
        integer t;
        begin
            // a store waiting on the bus, a fetch waiting on the bus, and resets at assorted cycles of a busy program
            reset_midrun("fwd_full", 0, 40, 1, 0);
            reset_midrun("fwd_full", 0, 61, 1, 0);
            reset_midrun("fwd_full", 0, 55, 0, 1);
            reset_midrun("fwd_full", 3, 77, 1, 1);
            for (t = 0; t < 12; t = t + 1) reset_midrun("fwd_full", 3 + (t % 3), 20 + 7 * t, 0, 0);
            // a reset after a trap clears trap and restarts
            set_cfg(0, 0);
            clear_img; wp = 0;
            put(32'h0000_0073);
            load_img; model_prerun;
            do_reset;
            t = 0; while (t < 200 && trap !== 1'b1) begin @(negedge clk); t = t + 1; end
            if (trap !== 1'b1) begin errors = errors + 1; $display("FAIL reset: no trap to clear"); end
            #1 rst_n = 1'b0;
            @(negedge clk); check_first_fetch("after a trap");
            @(negedge clk);
            #1 rst_n = 1'b1;
            t = 0; while (t < 200 && trap !== 1'b1) begin @(negedge clk); t = t + 1; end
            if (trap !== 1'b1) begin errors = errors + 1; $display("FAIL reset: no trap after restart"); end
        end
    endtask

    // ------------------------------------------------------------------ main
    reg [8*64-1:0] tname;
    reg [8*16-1:0] tkind;
    integer fd, fd2, ret, tsweep, texp, n_seen, nr_run;
    integer s_i0;

    initial begin : main
        if (!$value$plusargs("hexdir=%s", hexdir)) hexdir = "fw/hex";
        if (!$value$plusargs("cfgs=%d", cfgs)) cfgs = 63;
        if (!$value$plusargs("sets=%d", sets)) sets = 31;
        if (!$value$plusargs("nrand=%d", nrand)) nrand = 1000;
        if (!$value$plusargs("nseeds=%d", nseeds)) nseeds = 1;
        if (!$value$plusargs("sweep=%d", sweep)) sweep = 1;
        if (!$value$plusargs("seed=%d", seed_base)) seed_base = 0;
        failfast = $test$plusargs("failfast") ? 1 : 0;
        trace = $test$plusargs("trace") ? 1 : 0;
        only_set = $value$plusargs("only=%s", only_name);
        isa_instr = 0; isa_cyc = 0; rnd_instr = 0; rnd_cyc = 0; pipe_instr = 0; pipe_cyc = 0; runs_total = 0;
        chk_on = 0; chk_done = 0; chk_dead = 0; chk_n = 0; chk_order = 0; tohost_seen = 0; tohost_val = 0; tohost_cyc = 0;
        rel_cyc = 0; wp = 0; mbug = 0;
        started = 0;
        if (sets & 1) begin
            fd = $fopen({hexdir, "/tests.txt"}, "r");
            if (fd == 0) begin $display("FAIL cannot open %0s/tests.txt", hexdir); $finish; end
            while ($fscanf(fd, "%s\n", tname) == 1) run_cfgs(tname, 0, 0);
            $fclose(fd);
            $display("INFO ISA tests: %0d runs so far, %0d errors", runs_total, errors);
        end
        if (sets & 14) begin
            fd2 = $fopen({hexdir, "/tests_pipe.txt"}, "r");
            if (fd2 == 0) begin $display("FAIL cannot open %0s/tests_pipe.txt", hexdir); $finish; end
            nr_run = 0;
            // line: <name> <kind: dir|trap|rand> <sweep 0|1>
            while ($fscanf(fd2, "%s %s %d\n", tname, tkind, tsweep) == 3) begin
                if (tkind == "rand") begin
                    if ((sets & 4) && nr_run < nrand) begin nr_run = nr_run + 1; run_cfgs(tname, 0, 2); end
                end else if (sets & 2) begin
                    texp = (tkind == "trap") ? 1 : 0;
                    run_cfgs(tname, texp, 1);
                    if (tsweep && sweep) run_sweep(tname, texp);
                end
            end
            $fclose(fd2);
            $display("INFO generated tests: %0d runs so far, %0d errors", runs_total, errors);
        end
        if (sets & 8) begin
            directed;
            $display("INFO built-in directed tests: %0d runs so far, %0d errors", runs_total, errors);
        end
        if (sets & 16) begin
            reset_tests;
            $display("INFO reset tests: %0d runs so far, %0d errors", runs_total, errors);
        end
        if (isa_instr > 0)
            $display("INFO CPI ISA tests (always-ready memories): %0d instructions in %0d cycles, CPI %0d.%03d", isa_instr, isa_cyc,
                     isa_cyc / isa_instr, ((isa_cyc * 1000) / isa_instr) % 1000);
        if (pipe_instr > 0)
            $display("INFO CPI directed programs (always ready): %0d instructions in %0d cycles, CPI %0d.%03d", pipe_instr, pipe_cyc,
                     pipe_cyc / pipe_instr, ((pipe_cyc * 1000) / pipe_instr) % 1000);
        if (rnd_instr > 0)
            $display("INFO CPI random programs (always ready): %0d instructions in %0d cycles, CPI %0d.%03d", rnd_instr, rnd_cyc,
                     rnd_cyc / rnd_instr, ((rnd_cyc * 1000) / rnd_instr) % 1000);
        $display("INFO %0d program runs", runs_total);
        if (errors == 0 && runs_total > 0) $display("PASS");
        else $display("FAIL %0d errors in %0d runs", errors, runs_total);
        $finish;
    end

endmodule
