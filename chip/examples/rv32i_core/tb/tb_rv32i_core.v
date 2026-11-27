// Self-checking testbench for rv32i_core. Prints exactly one PASS line at the end, or lines starting with FAIL.
//
// 1. The riscv-tests rv32ui set (fw/hex/<name>.hex, listed in fw/hex/tests.txt) runs against a behavioural memory
//    in three bus modes: 0 always ready, 1 ready at random each cycle (also while mem_valid is low), 2 a random
//    0..7 cycle latency after every request. The pseudo-random sequence has a fixed seed.
// 2. Directed tests for what the ISA tests do not cover: trap on ecall, ebreak and illegal opcodes, trap on
//    misaligned load, store and jump, x0 stays zero, reset behaviour. They run in the same three modes.
// 3. A bus protocol check on every cycle: a request that is not accepted stays unchanged, mem_addr[1:0] = 0,
//    instruction fetches never write, a trapped core does not request.
//
// Memory: 64 KiB at 0. A write to TOHOST (0x1000_0000) ends a test: 1 is pass, 2n+1 is failed test case n.
// The bench uses ports only, so the same file runs on the RTL and on the gate-level netlist (it relies on the
// default RESET_VECTOR of 0). Plusargs: +hexdir=<dir> (default fw/hex), +modes=<mask> (bit i runs mode i, default 7), +list=<file> (ISA test list in hexdir, default tests.txt), +directed=0 (skip the directed tests),
// +limit=<cycles per program> (default 200000).
//
// 4. Before any other test, with the register file still as power-up left it (X in simulation: it has no reset),
//    a program that reads registers it never wrote through the register fields an instruction does not use.
//    Nothing on the bus or in the results may be X (x_start_test, README "Register file without reset").
`timescale 1ns/1ps
`include "icflow_check.vh"
// The clock period comes from chip.yaml (icflow passes ICFLOW_CLOCK_PERIOD_NS); 10 ns when run by hand.
`ifndef ICFLOW_CLOCK_PERIOD_NS
`define ICFLOW_CLOCK_PERIOD_NS 10.0
`endif
module tb_rv32i_core;
    localparam [31:0] TOHOST    = 32'h1000_0000;
    localparam integer MEM_WORDS = 16384;
    integer limit = 200000;                    // cycles per program; +limit=<n> raises it for long programs

    reg         clk = 1'b0;
    reg         rst_n = 1'b0;
    wire        mem_valid, mem_instr, trap;
    reg         mem_ready = 1'b0;
    wire [31:0] mem_addr, mem_wdata;
    wire [3:0]  mem_wstrb;
    wire [31:0] mem_rdata;

    rv32i_core dut (.clk(clk), .rst_n(rst_n), .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
                    .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rdata(mem_rdata),
                    .trap(trap));

    always #(`ICFLOW_CLOCK_PERIOD_NS / 2.0) clk = ~clk;

    // ------------------------------------------------------------------ memory and bus agent
    reg [31:0] mem [0:MEM_WORDS-1];
    wire       in_mem = (mem_addr < MEM_WORDS * 4);
    assign mem_rdata = in_mem ? mem[mem_addr[15:2]] : 32'hdead_beef;

    integer bus_mode;
    reg     stall_data;          // hold ready low for data accesses (reset test)
    reg [31:0] rng;
    reg [3:0]  wcnt;
    reg        pending;

    function [31:0] xorshift(input [31:0] x);
        reg [31:0] y;
        begin
            y = x ^ (x << 13);
            y = y ^ (y >> 17);
            y = y ^ (y << 5);
            xorshift = y;
        end
    endfunction

    // At every falling edge (the core's outputs are settled) decide ready for the next rising edge and check the bus.
    reg        q_valid, q_ready, q_instr;
    reg [31:0] q_addr, q_wdata;
    reg [3:0]  q_wstrb;
    reg        stalled;                          // the previous cycle was a request that was not accepted
    reg        p_instr;
    reg [31:0] p_addr, p_wdata;
    reg [3:0]  p_wstrb;
    reg        started;                          // the core has been reset once
    reg        x_control = 1'b0;                 // the x_start control program stores an X on purpose
    integer    errors;
    integer    bus_errors;
    reg        tohost_seen;
    reg [31:0] tohost_val;
    integer    cyc, instrs;
    reg        rdy;

    initial begin
        rng = 32'h1badc0de; wcnt = 0; pending = 0; stalled = 0; started = 0; bus_errors = 0;
        q_valid = 0; q_ready = 0; q_instr = 0; q_addr = 0; q_wdata = 0; q_wstrb = 0;
        p_instr = 0; p_addr = 0; p_wdata = 0; p_wstrb = 0;
        stall_data = 0; bus_mode = 0; errors = 0; tohost_seen = 0; tohost_val = 0; cyc = 0; instrs = 0;
    end

    always @(negedge clk) begin
        rng = xorshift(rng);
        // protocol check (only once the core is out of its first reset)
        if (started && rst_n) begin
            if (mem_valid === 1'b1) begin
                if (mem_addr[1:0] !== 2'b00) bus_error("mem_addr is not word aligned");
                if (mem_instr === 1'b1 && mem_wstrb !== 4'b0000) bus_error("write strobe on an instruction fetch");
                if (trap !== 1'b0) bus_error("request while trap is set");
            end else if (mem_valid !== 1'b0) begin
                bus_error("mem_valid is not 0 or 1");
            end
            if (trap === 1'bx) bus_error("trap is X");
            if (mem_valid === 1'b1 && ((^{mem_instr, mem_addr, mem_wstrb}) === 1'bx ||
                                       (!x_control && mem_wstrb !== 4'b0000 && (^mem_wdata) === 1'bx)))
                bus_error("X on mem_instr, mem_addr, mem_wstrb or the data of a write");
            if (stalled) begin
                if (mem_valid !== 1'b1 || mem_instr !== p_instr || mem_addr !== p_addr || mem_wstrb !== p_wstrb ||
                    (p_wstrb != 4'b0000 && mem_wdata !== p_wdata))
                    bus_error("a request that was not accepted changed");
            end
        end
        // ready
        case (bus_mode)
            0: rdy = 1'b1;
            1: rdy = rng[7];
            default: begin
                if (mem_valid !== 1'b1) begin pending = 0; rdy = 1'b0; end
                else begin
                    if (!pending) begin pending = 1; wcnt = rng[11:9]; end
                    if (wcnt == 0) begin rdy = 1'b1; pending = 0; end
                    else begin rdy = 1'b0; wcnt = wcnt - 1; end
                end
            end
        endcase
        if (stall_data && mem_instr !== 1'b1) rdy = 1'b0;
        mem_ready <= rdy;
        q_valid = (mem_valid === 1'b1); q_ready = rdy; q_instr = mem_instr;
        q_addr = mem_addr; q_wdata = mem_wdata; q_wstrb = mem_wstrb;
        stalled = q_valid && !rdy;
        p_instr = mem_instr; p_addr = mem_addr; p_wdata = mem_wdata; p_wstrb = mem_wstrb;
    end

    task bus_error(input [8*60-1:0] what);
        begin
            bus_errors = bus_errors + 1;
            if (bus_errors <= 5) $display("FAIL bus protocol: %0s (time %0t)", what, $time);
            errors = errors + 1;
        end
    endtask

    // The transfer happens at the rising edge, with the values the agent decided on at the falling edge.
    reg [31:0] old_w;
    always @(posedge clk) begin
        cyc = cyc + 1;
        if (rst_n && q_valid && q_ready) begin
            if (q_instr) instrs = instrs + 1;
            if (q_wstrb != 4'b0000) begin
                if (q_addr == TOHOST) begin
                    tohost_seen = 1; tohost_val = q_wdata;
                end else if (q_addr < MEM_WORDS * 4) begin
                    old_w = mem[q_addr[15:2]];
                    if (q_wstrb[0]) old_w[7:0]   = q_wdata[7:0];
                    if (q_wstrb[1]) old_w[15:8]  = q_wdata[15:8];
                    if (q_wstrb[2]) old_w[23:16] = q_wdata[23:16];
                    if (q_wstrb[3]) old_w[31:24] = q_wdata[31:24];
                    mem[q_addr[15:2]] <= old_w;
                end else begin
                    errors = errors + 1;
                    $display("FAIL write to unmapped address %h", q_addr);
                end
            end
        end
    end

    // ------------------------------------------------------------------ helpers
    task clear_mem;
        integer i;
        begin
            for (i = 0; i < MEM_WORDS; i = i + 1) mem[i] = 32'h0;
        end
    endtask

    task do_reset;
        begin
            @(negedge clk);
            #1 rst_n = 1'b0;
            repeat (3) @(negedge clk);
            #1 rst_n = 1'b1;
            started = 1;
            tohost_seen = 0;
        end
    endtask

    // Run until a write to TOHOST, a trap or the cycle limit. ends: 0 tohost, 1 trap, 2 limit.
    integer run_end, run_cycles;
    task run_program;
        integer c;
        begin
            c = 0;
            run_end = 2;
            while (c < limit && run_end == 2) begin
                @(negedge clk);
                c = c + 1;
                if (tohost_seen) run_end = 0;
                else if (trap === 1'b1) run_end = 1;
            end
            run_cycles = c;
        end
    endtask

    function [8*8-1:0] mode_name(input integer m);
        begin
            case (m)
                0: mode_name = "ready";
                1: mode_name = "random";
                default: mode_name = "latency";
            endcase
        end
    endfunction

    // ------------------------------------------------------------------ instruction encoders (directed tests)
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

    integer wp;                                        // write pointer (word index) of the program being built
    task put(input [31:0] w);
        begin mem[wp] = w; wp = wp + 1; end
    endtask
    task put_done;                                     // lui x31,0x10000; addi x30,x0,1; sw x30,0(x31); j .
        begin
            put(u_type(20'h10000, 5'd31, 7'b0110111));
            put(i_type(1, 5'd0, 3'b000, 5'd30, OP_IMM));
            put(s_type(0, 5'd30, 5'd31, 3'b010));
            put(j_type(0, 5'd0));
        end
    endtask

    // Scratch words checked by the directed tests: byte addresses 0x100 and 0x104 (word 0x40 and 0x41).
    // A directed program writes 5 to 0x100 first; whatever is placed after the instruction under test must not run
    // when the test expects a trap, so it writes to 0x104.
    task expect_trap(input [8*40-1:0] name, input integer m);
        begin
            run_program;
            if (run_end != 1) begin
                errors = errors + 1; $display("FAIL directed %0s (%0s): no trap", name, mode_name(m));
            end else begin
                repeat (20) @(negedge clk);
                if (trap !== 1'b1 || mem_valid !== 1'b0) begin
                    errors = errors + 1; $display("FAIL directed %0s (%0s): trap not sticky or bus active", name, mode_name(m));
                end
                if (mem[32'h40] !== 32'd5) begin
                    errors = errors + 1; $display("FAIL directed %0s (%0s): code before the trap did not run", name, mode_name(m));
                end
                if (mem[32'h41] !== 32'd0) begin
                    errors = errors + 1; $display("FAIL directed %0s (%0s): code after the trap ran", name, mode_name(m));
                end
            end
        end
    endtask

    // prologue: x1 = 5; sw x1,0x100(x0)
    task put_prologue;
        begin
            put(i_type(5, 5'd0, 3'b000, 5'd1, OP_IMM));
            put(s_type(256, 5'd1, 5'd0, 3'b010));
        end
    endtask
    // epilogue that must not run after a trap: sw x1,0x104(x0); done
    task put_after;
        begin
            put(s_type(260, 5'd1, 5'd0, 3'b010));
            put_done;
        end
    endtask

    task trap_case(input [8*40-1:0] name, input [31:0] w, input integer m);
        begin
            clear_mem; wp = 0;
            put_prologue; put(w); put_after;
            do_reset;
            expect_trap(name, m);
        end
    endtask

    // One program that must NOT trap and must reach the end. Memory words 0x40.. are inspected by the caller.
    task expect_done(input [8*40-1:0] name, input integer m);
        begin
            run_program;
            if (run_end != 0 || tohost_val !== 32'd1) begin
                errors = errors + 1;
                $display("FAIL directed %0s (%0s): did not finish (end %0d, trap %b)", name, mode_name(m), run_end, trap);
            end
        end
    endtask

    // ------------------------------------------------------------------ directed tests
    integer k;
    reg [31:0] illegal [0:23];
    initial begin
        illegal[0]  = 32'h0000_0000;                                   // all zero
        illegal[1]  = 32'hffff_ffff;
        illegal[2]  = 32'h3020_0073;                                   // mret
        illegal[3]  = 32'h3057_1073;                                   // csrrw
        illegal[4]  = 32'h0000_100f;                                   // fence.i
        illegal[5]  = r_type(7'b0000001, 5'd2, 5'd1, 3'b000, 5'd3);    // mul
        illegal[6]  = 32'h0000_4501;                                   // a 16-bit (compressed) instruction
        illegal[7]  = r_type(7'b0100000, 5'd2, 5'd1, 3'b001, 5'd3);    // sll with funct7 = 0100000
        illegal[8]  = i_type(32'h400 | 1, 5'd1, 3'b001, 5'd3, OP_IMM);// slli with funct7 = 0100000
        illegal[9]  = r_type(7'b0100000, 5'd2, 5'd1, 3'b111, 5'd3);    // and with funct7 = 0100000
        illegal[10] = i_type(0, 5'd0, 3'b011, 5'd3, OP_LOAD);          // ld
        illegal[11] = s_type(0, 5'd1, 5'd0, 3'b011);                   // sd
        illegal[12] = b_type(8, 5'd0, 5'd0, 3'b010);                   // branch funct3 = 010
        illegal[13] = i_type(0, 5'd0, 3'b001, 5'd3, OP_JALR);          // jalr with funct3 = 001
        illegal[14] = {25'b0, 7'b0101111};                             // AMO opcode
        illegal[15] = {25'b0, 7'b0000111};                             // LOAD-FP
        illegal[16] = {25'b0, 7'b0111011};                             // OP-32
        illegal[17] = {25'b0, 7'b0001011};                             // custom-0
        illegal[18] = {25'b0, 7'b1010011};                             // OP-FP
        illegal[19] = i_type(0, 5'd0, 3'b010, 5'd0, 7'b0001111);       // fence with funct3 = 010
        illegal[20] = i_type(32'h105, 5'd0, 3'b000, 5'd0, 7'b1110011); // wfi
        illegal[21] = i_type(0, 5'd0, 3'b100, 5'd0, 7'b1110011);       // SYSTEM funct3 = 100
        illegal[22] = i_type(0, 5'd0, 3'b101, 5'd3, OP_IMM) | 32'h2000_0000; // srli with funct7 bit 5 set
        illegal[23] = i_type(0, 5'd0, 3'b111, 5'd3, 7'b1100111);       // jalr with funct3 = 111
    end

    task directed(input integer m);
        integer n;
        begin
            bus_mode = m;
            // --- ecall, ebreak
            trap_case("ecall",  32'h0000_0073, m);
            trap_case("ebreak", 32'h0010_0073, m);
            // --- illegal opcodes
            for (n = 0; n < 24; n = n + 1) trap_case("illegal", illegal[n], m);
            // --- misaligned load, store (x1 = 5, so x1 + imm is the address: use x0 + imm)
            trap_case("lw  @+1", i_type(32'h101, 5'd0, 3'b010, 5'd3, OP_LOAD), m);
            trap_case("lw  @+2", i_type(32'h102, 5'd0, 3'b010, 5'd3, OP_LOAD), m);
            trap_case("lh  @+1", i_type(32'h101, 5'd0, 3'b001, 5'd3, OP_LOAD), m);
            trap_case("lhu @+3", i_type(32'h103, 5'd0, 3'b101, 5'd3, OP_LOAD), m);
            // a misaligned store writes nothing: the word it points into stays 0
            trap_case("sw  @+3", s_type(32'h10b, 5'd1, 5'd0, 3'b010), m);
            if (mem[32'h42] !== 32'd0) begin errors = errors + 1; $display("FAIL directed misaligned sw wrote memory (%0s)", mode_name(m)); end
            trap_case("sh  @+1", s_type(32'h10d, 5'd1, 5'd0, 3'b001), m);
            if (mem[32'h43] !== 32'd0) begin errors = errors + 1; $display("FAIL directed misaligned sh wrote memory (%0s)", mode_name(m)); end
            // --- misaligned jump targets (jal +6, taken beq +6, jalr to an odd word offset)
            trap_case("jal  +6",  j_type(6, 5'd2), m);
            trap_case("beq  +6",  b_type(6, 5'd0, 5'd0, 3'b000), m);
            trap_case("bge  +6",  b_type(6, 5'd0, 5'd0, 3'b101), m);
            trap_case("jalr +2",  i_type(2, 5'd0, 3'b000, 5'd2, OP_JALR), m);
            // jalr: bit 0 of the target is cleared, so an odd target 5 -> 4 is fine; target 6 -> trap
            trap_case("jalr 6",   i_type(7, 5'd0, 3'b000, 5'd2, OP_JALR), m);
            // --- things that must not trap
            // not-taken branch to a misaligned target, aligned halfword/byte accesses, jalr with bit 0 set,
            // fence, and x0 as a destination
            clear_mem; wp = 0;
            put(i_type(5, 5'd0, 3'b000, 5'd1, OP_IMM));                              // x1 = 5
            put(s_type(256, 5'd1, 5'd0, 3'b010));                                    // sw x1, 0x100
            put(b_type(6, 5'd0, 5'd1, 3'b000));                                      // beq x1,x0,+6: not taken
            put(i_type(32'h102, 5'd0, 3'b001, 5'd3, OP_LOAD));                       // lh x3, 0x102(x0)
            put(i_type(32'h103, 5'd0, 3'b000, 5'd3, OP_LOAD));                       // lb x3, 0x103(x0)
            put(s_type(32'h105, 5'd1, 5'd0, 3'b000));                                // sb x1, 0x105(x0)
            put(s_type(32'h106, 5'd1, 5'd0, 3'b001));                                // sh x1, 0x106(x0)
            put(32'h0ff0_000f);                                                      // fence iorw,iorw
            put(i_type(41, 5'd0, 3'b000, 5'd2, OP_JALR));                            // jalr x2, 41(x0): to 40 (word 10)
            put(32'h0000_0000);                                                      // word 9: skipped (illegal if run)
            put_done;                                                                // word 10
            do_reset;
            expect_done("no-trap cases", m);
            if (mem[32'h41] !== 32'h0005_0500 || mem[32'h40] !== 32'd5) begin
                errors = errors + 1; $display("FAIL directed no-trap cases: memory %h %h (%0s)", mem[32'h40], mem[32'h41], mode_name(m));
            end
            // --- x0 stays zero
            clear_mem; wp = 0;
            mem[32'h42] = 32'hdead_beef; mem[32'h40] = 32'hffff_ffff; mem[32'h41] = 32'hffff_ffff; mem[32'h43] = 32'hffff_ffff;
            put(i_type(5, 5'd0, 3'b000, 5'd0, OP_IMM));              // addi x0,x0,5
            put(u_type(20'h12345, 5'd0, 7'b0110111));                // lui  x0,0x12345
            put(u_type(20'h12345, 5'd0, 7'b0010111));                // auipc x0,0x12345
            put(i_type(32'h108, 5'd0, 3'b010, 5'd0, OP_LOAD));       // lw   x0,0x108(x0)  (loads 0xdeadbeef)
            put(j_type(4, 5'd0));                                    // jal  x0,+4
            put(i_type(28, 5'd0, 3'b000, 5'd0, OP_JALR));            // jalr x0,28(x0)  (word 7, skips word 6)
            put(32'h0000_0000);                                      // word 6: skipped
            put(s_type(256, 5'd0, 5'd0, 3'b010));                    // word 7: sw x0,0x100(x0)
            put(r_type(7'b0, 5'd0, 5'd0, 3'b000, 5'd0));             // add x0,x0,x0
            put(s_type(260, 5'd0, 5'd0, 3'b010));                    // sw x0,0x104(x0)
            put(r_type(7'b0, 5'd0, 5'd0, 3'b100, 5'd3));             // xor x3,x0,x0  (x3 = 0)
            put(s_type(268, 5'd3, 5'd0, 3'b010));                    // sw x3,0x10c(x0)
            put(s_type(264, 5'd0, 5'd0, 3'b010));                    // sw x0,0x108(x0)
            put_done;
            do_reset;
            expect_done("x0 stays zero", m);
            if (mem[32'h40] !== 0 || mem[32'h41] !== 0 || mem[32'h42] !== 0 || mem[32'h43] !== 0) begin
                errors = errors + 1; $display("FAIL directed x0 stays zero: %h %h %h %h (%0s)", mem[32'h40], mem[32'h41], mem[32'h42], mem[32'h43], mode_name(m));
            end
            reset_tests(m);
        end
    endtask

    // ------------------------------------------------------------------ register file that starts as X
    // The register file has no reset, so right after power-up every register is X in simulation (the flip-flop models
    // start at X). Software that follows the contract only reads registers it has written; the hardware must then never
    // let the X of the registers it did not write reach the bus, trap or a result. An instruction reads rs1 and rs2
    // from its own bits whether it uses them or not: lui, auipc and jal take them from the immediate, an OP-IMM from
    // imm[4:0]. This program aims those unused fields at registers x20..x25, which stay unwritten.
    reg x_ok;
    reg [19:0] ximm;
    task x_start_test;
        begin
            clear_mem; wp = 0;
            ximm = (20 << 8) | (21 << 3);                                              // rs2 field = x20, rs1 field = x21
            put(i_type(5, 5'd0, 3'b000, 5'd1, OP_IMM));                                // 0: x1 = 5
            put(u_type(ximm, 5'd2, 7'b0110111));                                       // 1: lui x2
            put(s_type(256, 5'd2, 5'd0, 3'b010));                                      // 2: sw x2, 0x100
            ximm = (22 << 8) | (23 << 3) | 1;
            put(u_type(ximm, 5'd3, 7'b0010111));                                       // 3: auipc x3 (at address 12)
            put(s_type(260, 5'd3, 5'd0, 3'b010));                                      // 4: sw x3, 0x104
            put(j_type(8, 5'd4));                                                      // 5: jal x4, +8: the rs2 field is x8, unwritten
            put(32'h0000_0000);                                                        // 6: skipped
            put(s_type(264, 5'd4, 5'd0, 3'b010));                                      // 7: sw x4, 0x108 (the link: 24)
            put(i_type(32'd22, 5'd1, 3'b000, 5'd5, OP_IMM));                           // 8: addi x5, x1, 22 (rs2 field x22)
            put(s_type(268, 5'd5, 5'd0, 3'b010));                                      // 9: sw x5, 0x10c
            put(i_type(32'd23, 5'd1, 3'b111, 5'd6, OP_IMM));                           // 10: andi x6, x1, 23 (rs2 field x23)
            put(s_type(272, 5'd6, 5'd0, 3'b010));                                      // 11: sw x6, 0x110
            put(i_type(32'd24, 5'd1, 3'b100, 5'd7, OP_IMM));                           // 12: xori x7, x1, 24 (rs2 field x24)
            put(s_type(276, 5'd7, 5'd0, 3'b010));                                      // 13: sw x7, 0x114
            put(i_type(32'd25, 5'd1, 3'b010, 5'd8, OP_IMM));                           // 14: slti x8, x1, 25 (rs2 field x25)
            put(s_type(280, 5'd8, 5'd0, 3'b010));                                      // 15: sw x8, 0x118
            put(b_type(8, 5'd1, 5'd1, 3'b001));                                        // 16: bne x1, x1, +8: not taken
            put(s_type(284, 5'd1, 5'd0, 3'b010));                                      // 17: sw x1, 0x11c
            put_done;
            bus_mode = 0;
            do_reset;
            run_program;
            x_ok = 1;
            if (run_end != 0 || tohost_val !== 32'd1) begin
                x_ok = 0; $display("FAIL x_start: program did not finish (end %0d, trap %b)", run_end, trap);
            end
            // 0x40.. = words at 0x100..: lui, auipc, link, addi, andi, xori, slti, x1
            if (mem[32'h40] !== ((20 << 8 | 21 << 3) << 12) || mem[32'h41] !== (12 + (((22 << 8) | (23 << 3) | 1) << 12)) ||
                mem[32'h42] !== 32'd24 || mem[32'h43] !== 32'd27 || mem[32'h44] !== 32'd5 || mem[32'h45] !== 32'd29 ||
                mem[32'h46] !== 32'd1 || mem[32'h47] !== 32'd5) x_ok = 0;
            if (!x_ok) begin
                errors = errors + 1;
                $display("FAIL x_start: results %h %h %h %h %h %h %h %h", mem[32'h40], mem[32'h41], mem[32'h42], mem[32'h43],
                         mem[32'h44], mem[32'h45], mem[32'h46], mem[32'h47]);
            end
            // Control: x10 was never written, so storing it must put X in memory. If it does not, the register file did not
            // start as X and the test above proved nothing.
            clear_mem; wp = 0;
            put(s_type(256, 5'd10, 5'd0, 3'b010));
            put_done;
            x_control = 1;
            do_reset;
            run_program;
            x_control = 0;
`ifdef VERILATOR
            // A 2-state simulator (Verilator): nothing starts as X, so the control cannot hold and the test above checks only that the
            // results are right. The X evidence comes from the Icarus runs of this bench (rv32i_rtl, rv32i_gate).
            if (run_end != 0) begin
                errors = errors + 1;
                $display("FAIL x_start control: the program did not finish");
            end
            $display("INFO x_start: 2-state simulator, X control skipped; errors so far %0d", errors);
`else
            if (run_end != 0 || (^mem[32'h40]) !== 1'bx) begin
                errors = errors + 1;
                $display("FAIL x_start control: an unwritten register did not read as X (%h): the test is vacuous", mem[32'h40]);
            end
            $display("INFO x_start: register file started as X, results known, an unwritten register reads X; errors so far %0d", errors);
`endif
        end
    endtask

    // ------------------------------------------------------------------ reset behaviour
    task check_first_fetch(input [8*40-1:0] what, input integer m);
        begin
            if (mem_valid !== 1'b1 || mem_instr !== 1'b1 || mem_addr !== 32'h0 || mem_wstrb !== 4'b0 || trap !== 1'b0) begin
                errors = errors + 1;
                $display("FAIL directed reset (%0s): not fetching address 0 after reset: valid %b instr %b addr %h wstrb %b trap %b (%0s)",
                         what, mem_valid, mem_instr, mem_addr, mem_wstrb, trap, mode_name(m));
            end
        end
    endtask

    task reset_tests(input integer m);
        begin
            // (a) reset while a store waits for the bus: it must not complete, the core restarts at the reset vector
            clear_mem; wp = 0;
            put(i_type(7, 5'd0, 3'b000, 5'd1, OP_IMM));
            put(s_type(256, 5'd1, 5'd0, 3'b010));
            put_done;
            stall_data = 1;
            do_reset;
            repeat (30) @(negedge clk);
            if (!(mem_valid === 1'b1 && mem_instr === 1'b0 && mem_wstrb === 4'b1111 && mem_addr === 32'h100)) begin
                errors = errors + 1; $display("FAIL directed reset: the store is not waiting on the bus (%0s)", mode_name(m));
            end
            #1 rst_n = 1'b0;
            @(negedge clk);
            check_first_fetch("during a stalled store", m);
            @(negedge clk);
            check_first_fetch("still in reset", m);
            #1 rst_n = 1'b1;
            stall_data = 0;
            tohost_seen = 0;
            if (mem[32'h40] !== 32'd0) begin errors = errors + 1; $display("FAIL directed reset: the aborted store wrote memory (%0s)", mode_name(m)); end
            expect_done("restart after reset", m);
            if (mem[32'h40] !== 32'd7) begin errors = errors + 1; $display("FAIL directed reset: program did not run again (%0s)", mode_name(m)); end
            // (b) reset clears trap and restarts at the reset vector
            clear_mem; wp = 0;
            put(32'h0000_0073);                                // ecall
            do_reset;
            run_program;
            if (run_end != 1) begin errors = errors + 1; $display("FAIL directed reset: no trap to clear (%0s)", mode_name(m)); end
            #1 rst_n = 1'b0;
            @(negedge clk);
            check_first_fetch("after a trap", m);
            #1 rst_n = 1'b1;
            run_program;
            if (run_end != 1) begin errors = errors + 1; $display("FAIL directed reset: no trap after restart (%0s)", mode_name(m)); end
        end
    endtask

    // ------------------------------------------------------------------ ISA tests
    reg [8*256-1:0] hexdir;
    reg [8*64-1:0]  tname;
    reg [8*320-1:0] listpath;
    reg [8*64-1:0]  listname;                          // +list=<file in hexdir>: the ISA tests to run (default tests.txt)
    integer         do_directed;                       // +directed=0 skips the directed tests
    integer fd, cnt, nmodes_run, modes;
    integer cyc0, instrs0, cyc_sum, instr_sum;
    integer m, ret, n_isa, n_pass;
    integer errs_before;

    task run_isa(input [8*64-1:0] name, input integer mode);
        reg [8*320-1:0] path;
        integer f, wi;
        reg [31:0] w;
        begin
            bus_mode = mode;
            clear_mem;
            $sformat(path, "%0s/%0s.hex", hexdir, name);
            f = $fopen(path, "r");
            if (f == 0) begin
                errors = errors + 1; $display("FAIL rv32ui-%0s: cannot open %0s", name, path);
            end else begin
                wi = 0;
                while ($fscanf(f, "%h\n", w) == 1) begin mem[wi] = w; wi = wi + 1; end   // $readmemh warns on short files
                $fclose(f);
                errs_before = errors;
                do_reset;
                cyc0 = cyc; instrs0 = instrs;
                run_program;
                n_isa = n_isa + 1;
                if (run_end == 0 && tohost_val === 32'd1) begin
                    if (errors == errs_before) n_pass = n_pass + 1;
                    if (mode == 0) begin cyc_sum = cyc_sum + (cyc - cyc0); instr_sum = instr_sum + (instrs - instrs0); end
                end else if (run_end == 0) begin
                    errors = errors + 1;
                    $display("FAIL rv32ui-%0s: test case %0d failed (%0s)", name, tohost_val >> 1, mode_name(mode));
                end else if (run_end == 1) begin
                    errors = errors + 1;
                    $display("FAIL rv32ui-%0s: unexpected trap after %0d cycles (%0s)", name, run_cycles, mode_name(mode));
                end else begin
                    errors = errors + 1;
                    $display("FAIL rv32ui-%0s: no result after %0d cycles (%0s)", name, limit, mode_name(mode));
                end
            end
        end
    endtask

    initial begin : main
        if (!$value$plusargs("hexdir=%s", hexdir)) hexdir = "fw/hex";
        if (!$value$plusargs("modes=%d", modes)) modes = 7;
        if (!$value$plusargs("list=%s", listname)) listname = "tests.txt";
        if (!$value$plusargs("directed=%d", do_directed)) do_directed = 1;
        if (!$value$plusargs("limit=%d", limit)) limit = 200000;
        n_isa = 0; n_pass = 0; cyc_sum = 0; instr_sum = 0;
        $sformat(listpath, "%0s/%0s", hexdir, listname);
        fd = $fopen(listpath, "r");
        if (fd == 0) begin
            $display("FAIL cannot open %0s/%0s", hexdir, listname);
            $finish;
        end
        started = 0;
        x_start_test;                                   // first: the register file still holds X
        for (m = 0; m < 3; m = m + 1) begin
            if ((modes >> m) & 1) begin
                ret = $rewind(fd);
                while ($fscanf(fd, "%s\n", tname) == 1) run_isa(tname, m);
                $display("INFO ISA tests, bus mode %0s: %0d runs so far, %0d errors", mode_name(m), n_isa, errors);
                if (do_directed != 0) begin
                    directed(m);
                    $display("INFO directed tests, bus mode %0s: %0d errors in total", mode_name(m), errors);
                end
            end
        end
        $fclose(fd);
        if (instr_sum > 0)
            $display("INFO always-ready memory: %0d instructions in %0d cycles, CPI %0d.%02d", instr_sum, cyc_sum,
                     cyc_sum / instr_sum, (cyc_sum * 100 / instr_sum) % 100);
        if (errors == 0 && n_pass == n_isa && n_isa > 0) $display("PASS");
        else $display("FAIL %0d errors, %0d of %0d ISA runs passed", errors, n_pass, n_isa);
        $finish;
    end

endmodule
