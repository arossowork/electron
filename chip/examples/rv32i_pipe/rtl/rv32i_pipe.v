// rv32i_pipe: pipelined RV32I core (base integer ISA, unprivileged; no M, C, CSR or interrupts), designed for clock
// frequency. Written from scratch. Same ISA and trap behaviour as rv32i_core. README.md has the pipeline, the hazards,
// the bus timing and the numbers.
//
// Pipeline (F is the instruction memory, which is synchronous):
//   F   imem_valid/imem_addr come from registers; the instruction comes back one cycle after the request is accepted
//       and goes into a 4-entry queue (credit-based, so the memory never needs to wait for the core).
//   D   head of the queue: decode, register file read, write-back bypass, hazard check, jal target and redirect.
//   X   operand forwarding (one-hot selects registered in D), ALU, branch compare, store alignment.
//   M   dmem request: dmem_valid, dmem_addr, dmem_wdata and dmem_wstrb are the outputs of this stage's registers.
//   W   the load data comes back one cycle after the request was accepted; it is aligned and sign extended here.
//   B   register file write (from registers), the last forwarding source.
// Branches (taken) and jalr are resolved in X: predict not taken, 3 bubbles when taken. jal is resolved in D: 2 bubbles.
//
// A memory that is not ready (dmem_valid and not dmem_ready) freezes F-queue pops, D and X, and M itself; W and B
// keep draining. A load result is not forwarded before it is aligned and registered (end of W): a use directly behind
// a load waits 2 cycles, one instruction later 1 cycle.
//
// ecall, ebreak, illegal instructions, misaligned loads, stores and taken jump targets stop the core: the trapping
// instruction retires as a trap (no side effect), everything younger is squashed, older instructions complete, then
// `trap` goes high, stays high until reset, and both buses are idle.
module rv32i_pipe #(
    parameter [31:0] RESET_VECTOR = 32'h0000_0000   // address of the first instruction; bits [1:0] are ignored
) (
    input  wire        clk,
    input  wire        rst_n,        // synchronous, active low

    // instruction memory: request on valid/ready, data one cycle after the accepted request (no ready for the data)
    output wire        imem_valid,
    input  wire        imem_ready,
    output wire [31:0] imem_addr,
    input  wire [31:0] imem_rdata,

    // data memory: same timing; dmem_wstrb is 0 for a read
    output wire        dmem_valid,
    input  wire        dmem_ready,
    output wire [31:0] dmem_addr,
    output wire [31:0] dmem_wdata,
    output wire [3:0]  dmem_wstrb,
    input  wire [31:0] dmem_rdata,

    output wire        trap          // 1 after a trap, until rst_n
`ifdef RISCV_FORMAL
    ,
    output wire        rvfi_valid,
    output wire [63:0] rvfi_order,
    output wire [31:0] rvfi_insn,
    output wire        rvfi_trap,
    output wire        rvfi_halt,
    output wire        rvfi_intr,
    output wire [1:0]  rvfi_mode,
    output wire [1:0]  rvfi_ixl,
    output wire [4:0]  rvfi_rs1_addr,
    output wire [4:0]  rvfi_rs2_addr,
    output wire [31:0] rvfi_rs1_rdata,
    output wire [31:0] rvfi_rs2_rdata,
    output wire [4:0]  rvfi_rd_addr,
    output wire [31:0] rvfi_rd_wdata,
    output wire [31:0] rvfi_pc_rdata,
    output wire [31:0] rvfi_pc_wdata,
    output wire [31:0] rvfi_mem_addr,
    output wire [3:0]  rvfi_mem_rmask,
    output wire [3:0]  rvfi_mem_wmask,
    output wire [31:0] rvfi_mem_rdata,
    output wire [31:0] rvfi_mem_wdata
`endif
);
    localparam [6:0] OP_LUI    = 7'b0110111,
                     OP_AUIPC  = 7'b0010111,
                     OP_JAL    = 7'b1101111,
                     OP_JALR   = 7'b1100111,
                     OP_BRANCH = 7'b1100011,
                     OP_LOAD   = 7'b0000011,
                     OP_STORE  = 7'b0100011,
                     OP_IMM    = 7'b0010011,
                     OP_REG    = 7'b0110011,
                     OP_FENCE  = 7'b0001111;

    // Late signals, declared first because the fetch unit uses them.
    wire        flush;          // a redirect this cycle (taken branch or jalr in X, jal in D)
    wire        x_trap_fire;    // the instruction in X traps and leaves X this cycle
    wire        d_adv;          // the instruction at the head of the queue moves to X this cycle
    wire        m_stall;        // the instruction in M waits for dmem_ready
    wire [31:2] flush_tgt;
    reg  [31:0] m_res, w_res;   // result registers of M and W (for a load: the address)
    reg         w_is_load;
    reg  [31:0] ld_val;         // the load data in W, aligned and extended (from dmem_rdata, this cycle)

    // ============================================================================================ F: fetch + queue
    reg  [31:2] fa;             // address of the request on the bus, or of the next one when req = 0
    reg  [31:2] dpc;            // pc of the instruction at the head of the queue (or the next to arrive)
    reg         req;            // imem_valid
    reg         pend;           // the request on the bus is stale (a redirect came while it waited); fa <= dpc when accepted
    reg         infl;           // a response arrives this cycle
    reg         drop;           // ... and it belongs to the old path: discard it
    reg         killed;         // a trap was found in X: nothing younger may enter, nothing is fetched
    reg  [31:0] fq0, fq1, fq2, fq3;
    reg  [1:0]  wp, rp;
    reg  [2:0]  cnt;

    wire held   = req & ~imem_ready;
    wire acc    = req & imem_ready;
    wire store  = infl & ~drop;
    wire [3:0] occ = {1'b0, cnt} + {3'b0, store} + {3'b0, acc};     // committed entries, pops ignored
    wire killed_n = killed | x_trap_fire;

    assign imem_valid = req;
    assign imem_addr  = {fa, 2'b00};

    always @(posedge clk) begin
        if (!rst_n) begin
            fa <= RESET_VECTOR[31:2];
            dpc <= RESET_VECTOR[31:2];
            req <= 1'b1; pend <= 1'b0; infl <= 1'b0; drop <= 1'b0; killed <= 1'b0;
            cnt <= 3'd0; wp <= 2'd0; rp <= 2'd0;
        end else begin
            infl   <= acc;
            drop   <= acc & (flush | pend);
            killed <= killed_n;
            // A request that waits for ready is never withdrawn or changed (bus rule); a redirect during that time is
            // remembered in pend and applied when it is accepted.
            req    <= held | (~killed_n & (flush | (occ < 4'd4)));
            if (flush & ~held) fa <= flush_tgt;
            else if (acc)      fa <= pend ? dpc : fa + 30'd1;
            pend   <= held & (pend | flush);
            dpc    <= flush ? flush_tgt : (d_adv ? dpc + 30'd1 : dpc);
            if (flush) begin
                cnt <= 3'd0; wp <= 2'd0; rp <= 2'd0;
            end else begin
                cnt <= cnt + {2'b0, store} - {2'b0, d_adv};
                wp  <= wp + {1'b0, store};
                rp  <= rp + {1'b0, d_adv};
            end
        end
    end

    always @(posedge clk) begin
        if (store) begin
            case (wp)
                2'd0: fq0 <= imem_rdata;
                2'd1: fq1 <= imem_rdata;
                2'd2: fq2 <= imem_rdata;
                default: fq3 <= imem_rdata;
            endcase
        end
    end

    wire [31:0] ir = (rp == 2'd0) ? fq0 : (rp == 2'd1) ? fq1 : (rp == 2'd2) ? fq2 : fq3;
    wire d_have = (cnt != 3'd0) & ~killed;

    // ============================================================================================ D: decode
    wire [6:0] opcode = ir[6:0];
    wire [2:0] funct3 = ir[14:12];
    wire [6:0] funct7 = ir[31:25];
    wire [4:0] rd     = ir[11:7];
    wire [4:0] rs1    = ir[19:15];
    wire [4:0] rs2    = ir[24:20];

    wire [31:0] imm_i = {{20{ir[31]}}, ir[31:20]};
    wire [31:0] imm_s = {{20{ir[31]}}, ir[31:25], ir[11:7]};
    wire [31:0] imm_b = {{19{ir[31]}}, ir[31], ir[7], ir[30:25], ir[11:8], 1'b0};
    wire [31:0] imm_u = {ir[31:12], 12'b0};
    wire [31:0] imm_j = {{11{ir[31]}}, ir[31], ir[19:12], ir[20], ir[30:21], 1'b0};

    wire is_lui    = (opcode == OP_LUI);
    wire is_auipc  = (opcode == OP_AUIPC);
    wire is_jal    = (opcode == OP_JAL);
    wire is_jalr   = (opcode == OP_JALR)   && (funct3 == 3'b000);
    wire is_branch = (opcode == OP_BRANCH) && (funct3 != 3'b010) && (funct3 != 3'b011);
    wire is_load   = (opcode == OP_LOAD)   && (funct3 == 3'b000 || funct3 == 3'b001 || funct3 == 3'b010 ||
                                               funct3 == 3'b100 || funct3 == 3'b101);
    wire is_store  = (opcode == OP_STORE)  && (funct3 == 3'b000 || funct3 == 3'b001 || funct3 == 3'b010);
    wire is_fence  = (opcode == OP_FENCE)  && (funct3 == 3'b000);
    wire f7_zero   = (funct7 == 7'b0000000);
    wire f7_alt    = (funct7 == 7'b0100000);
    wire is_opimm  = (opcode == OP_IMM) && (funct3 == 3'b001 ? f7_zero :
                                            funct3 == 3'b101 ? (f7_zero || f7_alt) : 1'b1);
    wire is_opreg  = (opcode == OP_REG) && (f7_zero || (f7_alt && (funct3 == 3'b000 || funct3 == 3'b101)));
    wire legal     = is_lui | is_auipc | is_jal | is_jalr | is_branch | is_load | is_store | is_fence |
                     is_opimm | is_opreg;
    // jal with a target that is not a multiple of 4 traps (pc is aligned, so bit 1 of the target is imm bit 1)
    wire d_trap    = ~legal | (is_jal & ir[21]);

    wire use_rs1   = is_jalr | is_branch | is_load | is_store | is_opimm | is_opreg;
    wire use_rs2   = is_branch | is_store | is_opreg;
    wire d_writes  = (is_lui | is_auipc | is_jal | is_jalr | is_load | is_opimm | is_opreg) & (rd != 5'd0);

    // ALU controls, one-hot, registered into X
    wire alu_op    = is_opreg | is_opimm;
    wire d_op_sub  = is_opreg & (funct3 == 3'b000) & ir[30];
    wire d_op_add  = alu_op ? ((funct3 == 3'b000) & ~d_op_sub) : (is_load | is_store);
    wire d_op_sll  = alu_op & (funct3 == 3'b001);
    wire d_op_slt  = alu_op & (funct3 == 3'b010);
    wire d_op_sltu = alu_op & (funct3 == 3'b011);
    wire d_op_xor  = alu_op & (funct3 == 3'b100);
    wire d_op_srl  = alu_op & (funct3 == 3'b101) & ~ir[30];
    wire d_op_sra  = alu_op & (funct3 == 3'b101) & ir[30];
    wire d_op_or   = alu_op & (funct3 == 3'b110);
    wire d_op_and  = alu_op & (funct3 == 3'b111);
    wire d_op_aux  = is_lui | is_auipc | is_jal | is_jalr;
    wire d_bimm    = ~(is_opreg | is_branch);                      // operand b is an immediate
    wire [31:0] d_imm = is_store ? imm_s : imm_i;

    // pc-relative adder: branch and jal targets, auipc; lui is 0 + imm
    wire [31:2] d_base = is_lui ? 30'd0 : dpc;
    wire [31:2] d_off  = is_jal ? imm_j[31:2] : (is_branch ? imm_b[31:2] : imm_u[31:2]);
    wire [31:2] d_tgt  = d_base + d_off;
    wire [31:2] d_pc4  = dpc + 30'd1;
    wire [31:2] d_aux  = (is_jal | is_jalr) ? d_pc4 : d_tgt;

    // ---- register file and write-back bypass
    wire [31:0] rf_r1, rf_r2;
    wire        b_we;
    wire [4:0]  b_rd;
    wire [31:0] b_val;
    rv32i_pipe_regfile u_rf (
        .clk(clk), .we(b_we), .waddr(b_rd), .wdata(b_val),
        .raddr1(rs1), .rdata1(rf_r1), .raddr2(rs2), .rdata2(rf_r2)
    );

    // ---- hazards: producers in X (e_), M (m_), W (w_), B (b_). Youngest wins.
    reg         e_valid, e_we, e_is_load;
    reg  [4:0]  e_rd;
    reg         m_we, m_is_load;
    reg  [4:0]  m_rd;
    reg         w_we;
    reg  [4:0]  w_rd;

    wire hx1 = use_rs1 & e_we & (e_rd == rs1);
    wire hm1 = use_rs1 & m_we & (m_rd == rs1);
    wire hw1 = use_rs1 & w_we & (w_rd == rs1);
    wire hb1 = b_we & (b_rd == rs1);
    wire hx2 = use_rs2 & e_we & (e_rd == rs2);
    wire hm2 = use_rs2 & m_we & (m_rd == rs2);
    wire hw2 = use_rs2 & w_we & (w_rd == rs2);
    wire hb2 = b_we & (b_rd == rs2);

    // A load result exists after W: a load in X or M cannot feed the instruction in D yet.
    wire ld_use = (hx1 ? e_is_load : (hm1 & m_is_load)) | (hx2 ? e_is_load : (hm2 & m_is_load));
    assign d_adv = d_have & ~ld_use & ~m_stall;

    // Only the producer that is in X now (it will be in M when the consumer is in X) needs forwarding in X, from m_res.
    // Every older producer already has its result in a register (or, for a load in W, aligned from dmem_rdata) during
    // the cycle the consumer is in D, so the consumer takes it there and X sees a plain register.
    wire s1_m  = hx1;
    wire s1_r  = ~hx1;
    wire s2_m  = hx2;
    wire s2_r  = ~hx2;
    wire [31:0] w_fwd = w_is_load ? ld_val : w_res;
    wire [31:0] d_rs1 = hm1 ? m_res : (hw1 ? w_fwd : (hb1 ? b_val : rf_r1));
    wire [31:0] d_rs2 = hm2 ? m_res : (hw2 ? w_fwd : (hb2 ? b_val : rf_r2));

    // ============================================================================================ X: execute
    reg         e_trap, e_is_store, e_is_branch, e_is_jalr, e_bk_eq, e_bk_lt, e_bk_ltu, e_binv, e_jmis;
    reg  [2:0]  e_f3;
    reg         e_op_add, e_op_sub, e_op_sll, e_op_srl, e_op_sra, e_op_slt, e_op_sltu, e_op_xor, e_op_or, e_op_and, e_op_aux;
    reg  [31:0] e_imm, e_rs1, e_rs2;
    reg  [31:2] e_aux;
    reg         e_sa_m, e_sa_r;                                   // operand a
    reg         e_sb_m, e_sb_r, e_sb_i;                           // operand b
    reg         e_sr_m, e_sr_r;                                   // rs2 for store data

    reg  [31:0] m_wdata;
    reg  [3:0]  m_wstrb;
    reg         m_mem;

    wire [31:0] xa  = ({32{e_sa_m}} & m_res) | ({32{e_sa_r}} & e_rs1);
    wire [31:0] xb  = ({32{e_sb_m}} & m_res) | ({32{e_sb_r}} & e_rs2) | ({32{e_sb_i}} & e_imm);
    wire [31:0] xr2 = ({32{e_sr_m}} & m_res) | ({32{e_sr_r}} & e_rs2);

    wire [31:0] alu_sum, alu_res;
    wire        c_eq, c_lt, c_ltu;
    rv32i_pipe_alu u_alu (
        .a(xa), .b(xb),
        .op_add(e_op_add), .op_sub(e_op_sub), .op_sll(e_op_sll), .op_srl(e_op_srl), .op_sra(e_op_sra),
        .op_slt(e_op_slt), .op_sltu(e_op_sltu), .op_xor(e_op_xor), .op_or(e_op_or), .op_and(e_op_and),
        .sum(alu_sum), .result(alu_res), .eq(c_eq), .lt(c_lt), .ltu(c_ltu)
    );
    wire [31:0] x_res = alu_res | ({32{e_op_aux}} & {e_aux, 2'b00});

    wire br_cond  = (e_bk_eq & c_eq) | (e_bk_lt & c_lt) | (e_bk_ltu & c_ltu);
    wire br_taken = e_is_branch & (br_cond ^ e_binv);
    wire [1:0] sz = e_f3[1:0];
    wire x_misal  = (e_is_load | e_is_store) & ((sz == 2'b01 & alu_sum[0]) | (sz == 2'b10 & (alu_sum[1] | alu_sum[0])));
    wire x_trap   = e_valid & (e_trap | x_misal | (e_is_jalr & alu_sum[1]) | (br_taken & e_jmis));

    assign x_trap_fire = ~m_stall & x_trap;
    wire   x_redirect  = ~m_stall & e_valid & (br_taken | e_is_jalr);
    wire   x_kill      = x_redirect | x_trap_fire;
    wire   d_redirect  = d_adv & is_jal & ~ir[21];
    assign flush       = x_redirect | d_redirect;
    assign flush_tgt   = x_redirect ? (e_is_jalr ? alu_sum[31:2] : e_aux) : d_tgt;

    // store data and strobes (the offset is the low two bits of the address)
    reg [31:0] st_data;
    reg [3:0]  st_strb;
    always @* begin
        case (sz)
            2'b00:   begin st_data = {4{xr2[7:0]}};  st_strb = 4'b0001 << alu_sum[1:0]; end
            2'b01:   begin st_data = {2{xr2[15:0]}}; st_strb = alu_sum[1] ? 4'b1100 : 4'b0011; end
            default: begin st_data = xr2;            st_strb = 4'b1111; end
        endcase
    end

    // ---- ID/EX registers. When X is frozen (m_stall) the forwarded operands are captured into the plain registers and
    // the selects point to them, so a producer that moves on in the meantime does not matter.
    always @(posedge clk) begin
        if (!rst_n) begin
            e_valid <= 1'b0;
            e_we    <= 1'b0;
        end else if (!m_stall) begin
            e_valid <= d_adv & ~x_kill;
            e_we    <= d_adv & ~x_kill & d_writes;
        end
    end

    always @(posedge clk) begin
        if (!m_stall) begin
            e_rd <= rd; e_is_load <= is_load; e_is_store <= is_store; e_is_branch <= is_branch; e_is_jalr <= is_jalr;
            e_trap <= d_trap; e_f3 <= funct3;
            e_bk_eq <= (funct3[2:1] == 2'b00); e_bk_lt <= (funct3[2:1] == 2'b10); e_bk_ltu <= (funct3[2:1] == 2'b11);
            e_binv <= funct3[0];
            e_jmis <= ir[8];                                         // bit 1 of a branch offset
            e_op_add <= d_op_add; e_op_sub <= d_op_sub; e_op_sll <= d_op_sll; e_op_srl <= d_op_srl; e_op_sra <= d_op_sra;
            e_op_slt <= d_op_slt; e_op_sltu <= d_op_sltu; e_op_xor <= d_op_xor; e_op_or <= d_op_or; e_op_and <= d_op_and;
            e_op_aux <= d_op_aux;
            e_imm <= d_imm; e_aux <= d_aux;
            e_rs1 <= d_rs1; e_rs2 <= d_rs2;
            e_sa_m <= s1_m; e_sa_r <= s1_r;
            e_sb_m <= ~d_bimm & s2_m; e_sb_r <= ~d_bimm & s2_r; e_sb_i <= d_bimm;
            e_sr_m <= s2_m; e_sr_r <= s2_r;
        end else begin
            e_rs1 <= xa; e_rs2 <= xr2;
            e_sa_m <= 1'b0; e_sa_r <= 1'b1;
            e_sb_m <= 1'b0; e_sb_r <= ~e_sb_i;
            e_sr_m <= 1'b0; e_sr_r <= 1'b1;
        end
    end

    // ============================================================================================ M: memory request
    reg         m_valid, m_trap;
    reg  [2:0]  m_f3;

    assign m_stall    = m_mem & ~dmem_ready;
    assign dmem_valid = m_mem;
    assign dmem_addr  = {m_res[31:2], 2'b00};
    assign dmem_wdata = m_wdata;
    assign dmem_wstrb = m_wstrb;

    always @(posedge clk) begin
        if (!rst_n) begin
            m_valid <= 1'b0; m_we <= 1'b0; m_mem <= 1'b0; m_trap <= 1'b0; m_wstrb <= 4'b0000;
        end else if (!m_stall) begin
            m_valid <= e_valid;
            m_trap  <= x_trap;
            m_we    <= e_we & ~x_trap;
            m_mem   <= e_valid & (e_is_load | e_is_store) & ~x_trap;
            m_wstrb <= (e_valid & e_is_store & ~x_trap) ? st_strb : 4'b0000;
        end
    end

    always @(posedge clk) begin
        if (!m_stall) begin
            m_res <= x_res; m_wdata <= st_data; m_rd <= e_rd; m_is_load <= e_is_load; m_f3 <= e_f3;
        end
    end

    // ============================================================================================ W: load data
    reg         w_valid, w_trap;
    reg  [2:0]  w_f3;

    always @(posedge clk) begin
        if (!rst_n) begin
            w_valid <= 1'b0; w_we <= 1'b0; w_trap <= 1'b0;
        end else begin
            w_valid <= m_valid & ~m_stall;
            w_we    <= m_we & ~m_stall;
            w_trap  <= m_trap & ~m_stall;
        end
    end
    always @(posedge clk) begin
        w_res <= m_res; w_rd <= m_rd; w_is_load <= m_is_load; w_f3 <= m_f3;
    end

    wire [31:0] ld_sh = dmem_rdata >> {w_res[1:0], 3'b000};
    always @* begin
        case (w_f3)
            3'b000:  ld_val = {{24{ld_sh[7]}},  ld_sh[7:0]};
            3'b001:  ld_val = {{16{ld_sh[15]}}, ld_sh[15:0]};
            3'b100:  ld_val = {24'b0, ld_sh[7:0]};
            3'b101:  ld_val = {16'b0, ld_sh[15:0]};
            default: ld_val = ld_sh;
        endcase
    end

    // ============================================================================================ B: write back
    reg         b_valid, b_trap, tpend, trap_r;
    reg  [4:0]  b_rd_r;
    reg  [31:0] b_val_r;
    reg         b_we_r;
    assign b_we  = b_we_r;
    assign b_rd  = b_rd_r;
    assign b_val = b_val_r;

    always @(posedge clk) begin
        if (!rst_n) begin
            b_valid <= 1'b0; b_we_r <= 1'b0; b_trap <= 1'b0; tpend <= 1'b0; trap_r <= 1'b0;
        end else begin
            b_valid <= w_valid;
            b_we_r  <= w_we;
            b_trap  <= w_trap;
            tpend   <= tpend | b_trap;
            trap_r  <= tpend & ~req;           // the pipeline is empty, no instruction request is waiting
        end
    end
    always @(posedge clk) begin
        b_rd_r  <= w_rd;
        b_val_r <= w_is_load ? ld_val : w_res;
    end
    assign trap = trap_r;

`ifdef RISCV_FORMAL
    // ---- RVFI trace, carried along the pipeline (costs nothing when RISCV_FORMAL is not defined)
    reg  [31:0] e_insn;  reg [31:2] e_pc, e_tgt;  reg [4:0] e_rs1a, e_rs2a;  reg e_is_jal;
    reg  [31:0] m_insn;  reg [31:2] m_pc, m_npc;  reg [4:0] m_rs1a, m_rs2a;  reg [31:0] m_rs1v, m_rs2v, m_maddr;
    reg  [3:0]  m_rmask;
    reg  [31:0] w_insn;  reg [31:2] w_pc, w_npc;  reg [4:0] w_rs1a, w_rs2a;  reg [31:0] w_rs1v, w_rs2v, w_maddr, w_wdata;
    reg  [3:0]  w_rmask, w_wmask;
    reg  [31:0] b_insn;  reg [31:2] b_pc, b_npc;  reg [4:0] b_rs1a, b_rs2a;  reg [31:0] b_rs1v, b_rs2v, b_maddr, b_wdata, b_rdata;
    reg  [3:0]  b_rmask, b_wmask;
    reg  [63:0] order;

    wire [31:2] x_npc = (e_is_jal | br_taken) ? e_tgt : (e_is_jalr ? alu_sum[31:2] : e_pc + 30'd1);
    wire [3:0]  x_rmask = (sz == 2'b00) ? (4'b0001 << alu_sum[1:0]) : (sz == 2'b01) ? (alu_sum[1] ? 4'b1100 : 4'b0011) : 4'b1111;

    always @(posedge clk) begin
        if (!m_stall) begin
            e_insn <= ir; e_pc <= dpc; e_tgt <= d_tgt; e_is_jal <= is_jal;
            e_rs1a <= use_rs1 ? rs1 : 5'd0; e_rs2a <= use_rs2 ? rs2 : 5'd0;
            m_insn <= e_insn; m_pc <= e_pc; m_npc <= x_npc; m_rs1a <= e_rs1a; m_rs2a <= e_rs2a;
            m_rs1v <= (e_rs1a == 5'd0) ? 32'd0 : xa;
            m_rs2v <= (e_rs2a == 5'd0) ? 32'd0 : xr2;
            m_maddr <= {alu_sum[31:2], 2'b00};
            m_rmask <= (e_valid & e_is_load & ~x_trap) ? x_rmask : 4'b0000;
        end
        w_insn <= m_insn; w_pc <= m_pc; w_npc <= m_npc; w_rs1a <= m_rs1a; w_rs2a <= m_rs2a; w_rs1v <= m_rs1v;
        w_rs2v <= m_rs2v; w_maddr <= m_maddr; w_wdata <= m_wdata; w_rmask <= m_rmask; w_wmask <= m_wstrb;
        b_insn <= w_insn; b_pc <= w_pc; b_npc <= w_npc; b_rs1a <= w_rs1a; b_rs2a <= w_rs2a; b_rs1v <= w_rs1v;
        b_rs2v <= w_rs2v; b_maddr <= w_maddr; b_wdata <= w_wdata; b_rmask <= w_rmask; b_wmask <= w_wmask;
        b_rdata <= dmem_rdata;
    end
    always @(posedge clk) begin
        if (!rst_n) order <= 64'd0;
        else if (b_valid) order <= order + 64'd1;
    end

    assign rvfi_valid     = b_valid;
    assign rvfi_order     = order;
    assign rvfi_insn      = b_insn;
    assign rvfi_trap      = b_trap;
    assign rvfi_halt      = b_trap;
    assign rvfi_intr      = 1'b0;
    assign rvfi_mode      = 2'd3;
    assign rvfi_ixl       = 2'd1;
    assign rvfi_rs1_addr  = b_rs1a;
    assign rvfi_rs2_addr  = b_rs2a;
    assign rvfi_rs1_rdata = b_rs1v;
    assign rvfi_rs2_rdata = b_rs2v;
    assign rvfi_rd_addr   = b_we_r ? b_rd_r : 5'd0;
    assign rvfi_rd_wdata  = b_we_r ? b_val_r : 32'd0;
    assign rvfi_pc_rdata  = {b_pc, 2'b00};
    assign rvfi_pc_wdata  = b_trap ? {b_pc, 2'b00} : {b_npc, 2'b00};
    assign rvfi_mem_addr  = b_maddr;
    assign rvfi_mem_rmask = b_rmask;
    assign rvfi_mem_wmask = b_wmask;
    assign rvfi_mem_rdata = b_rdata;
    assign rvfi_mem_wdata = b_wdata;
`endif
endmodule
