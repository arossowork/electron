// rv32i_core: a small multi-cycle RV32I core (base integer ISA, unprivileged; no M, C, CSR or interrupts).
// See README.md for the state machine, the bus protocol and what is not implemented.
//
// States:   FETCH -> EXEC -> (MEM ->) FETCH ...     any error: -> TRAP (sticky until rst_n)
//   FETCH  reads the instruction at pc over the bus (mem_instr = 1) and latches it.
//   EXEC   decodes it, reads the registers, runs the ALU, writes the result register and updates pc.
//          A load or store only computes its address here and goes on to MEM.
//   MEM    one data bus transfer; a load writes its register when the transfer completes.
//   TRAP   ecall, ebreak, any other SYSTEM instruction, an illegal instruction, a misaligned load, store or
//          jump/branch target. The core stops: mem_valid = 0, trap = 1, until the next reset.
//
// Bus: one valid/ready port for instructions and data. A transfer completes at the clock edge where
// mem_valid and mem_ready are both high. mem_valid, mem_instr, mem_addr, mem_wdata and mem_wstrb stay unchanged
// until then. mem_addr is always a multiple of 4; mem_wstrb picks the bytes of a write and is 0 for a read.
module rv32i_core #(
    parameter [31:0] RESET_VECTOR = 32'h0000_0000   // address of the first instruction; bits [1:0] are ignored
) (
    input  wire        clk,
    input  wire        rst_n,       // synchronous, active low

    output wire        mem_valid,
    output wire        mem_instr,   // 1: instruction fetch, 0: data access
    input  wire        mem_ready,
    output wire [31:0] mem_addr,
    output wire [31:0] mem_wdata,
    output wire [3:0]  mem_wstrb,
    input  wire [31:0] mem_rdata,

    output wire        trap         // 1 after a trap, until rst_n
);
    localparam [1:0] S_FETCH = 2'd0, S_EXEC = 2'd1, S_MEM = 2'd2, S_TRAP = 2'd3;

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

    reg  [1:0]  state;
    reg  [31:2] pc;
    reg  [31:0] ir;

    // ---------------------------------------------------------------- decode
    wire [6:0] opcode = ir[6:0];
    wire [2:0] funct3 = ir[14:12];
    wire [6:0] funct7 = ir[31:25];
    wire [4:0] rd     = ir[11:7];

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
    // Shifts need funct7 = 0, or 0100000 for SRA/SRI; ADD and SUB take the same two values; the rest needs 0.
    wire f7_zero   = (funct7 == 7'b0000000);
    wire f7_alt    = (funct7 == 7'b0100000);
    wire is_opimm  = (opcode == OP_IMM) && (funct3 == 3'b001 ? f7_zero :
                                            funct3 == 3'b101 ? (f7_zero || f7_alt) : 1'b1);
    wire is_opreg  = (opcode == OP_REG) && (f7_zero || (f7_alt && (funct3 == 3'b000 || funct3 == 3'b101)));
    // ecall, ebreak and every other SYSTEM encoding fall in "illegal" here: the core has no CSRs.
    wire legal     = is_lui | is_auipc | is_jal | is_jalr | is_branch | is_load | is_store | is_fence |
                     is_opimm | is_opreg;

    // ---------------------------------------------------------------- register file and ALU
    wire [31:0] rs1_val, rs2_val;
    reg         rf_we;
    reg  [31:0] rf_wdata;

    rv32i_regfile u_rf (
        .clk(clk), .we(rf_we), .waddr(rd), .wdata(rf_wdata),
        .raddr1(ir[19:15]), .rdata1(rs1_val), .raddr2(ir[24:20]), .rdata2(rs2_val)
    );

    // ALU: OP and OP-IMM use their own funct3; loads, stores and JALR use it as an adder (rs1 + immediate).
    wire        alu_is_op  = is_opreg | is_opimm;
    wire [31:0] alu_b      = (is_opreg | is_branch) ? rs2_val : (is_store ? imm_s : imm_i);
    wire [2:0]  alu_funct3 = alu_is_op ? funct3 : 3'b000;
    wire        alu_alt    = ir[30] & (is_opreg | (is_opimm & funct3 == 3'b101));
    wire [31:0] alu_result;
    wire        cmp_eq, cmp_lt, cmp_ltu;

    rv32i_alu u_alu (
        .a(rs1_val), .b(alu_b), .funct3(alu_funct3), .alt(alu_alt),
        .result(alu_result), .eq(cmp_eq), .lt(cmp_lt), .ltu(cmp_ltu)
    );

    // Address adder (rs1 + immediate) for loads, stores: the ALU sum, taken here.
    wire [31:0] ea = alu_result;

    // pc-relative adder for branches, JAL and AUIPC.
    wire [31:0] pc_offset = is_jal ? imm_j : (is_auipc ? imm_u : imm_b);
    wire [31:0] pc_target = {pc, 2'b00} + pc_offset;
    wire [31:2] pc_plus4  = pc + 30'd1;

    // ---------------------------------------------------------------- branches and jumps
    reg br_taken;
    always @* begin
        case (funct3)
            3'b000:  br_taken = cmp_eq;
            3'b001:  br_taken = !cmp_eq;
            3'b100:  br_taken = cmp_lt;
            3'b101:  br_taken = !cmp_lt;
            3'b110:  br_taken = cmp_ltu;
            default: br_taken = !cmp_ltu;     // 111: bgeu
        endcase
    end
    wire        take_jump  = is_jal | is_jalr | (is_branch & br_taken);
    wire [31:0] jump_addr  = is_jalr ? {alu_result[31:1], 1'b0} : pc_target;
    wire        jump_misal = take_jump & (jump_addr[1] | jump_addr[0]);

    // ---------------------------------------------------------------- loads and stores
    wire [1:0] size    = funct3[1:0];                 // 0 byte, 1 half, 2 word
    wire       misal   = (size == 2'b01 && ea[0]) || (size == 2'b10 && ea[1:0] != 2'b00);
    wire [31:0] shifted = mem_rdata >> {ea[1:0], 3'b000};
    reg  [31:0] load_val;
    always @* begin
        case (funct3)
            3'b000:  load_val = {{24{shifted[7]}},  shifted[7:0]};     // lb
            3'b001:  load_val = {{16{shifted[15]}}, shifted[15:0]};    // lh
            3'b100:  load_val = {24'b0, shifted[7:0]};                 // lbu
            3'b101:  load_val = {16'b0, shifted[15:0]};                // lhu
            default: load_val = shifted;                               // lw
        endcase
    end

    reg [31:0] st_data;
    reg [3:0]  st_strb;
    always @* begin
        case (size)
            2'b00:   begin st_data = {4{rs2_val[7:0]}};  st_strb = 4'b0001 << ea[1:0]; end
            2'b01:   begin st_data = {2{rs2_val[15:0]}}; st_strb = ea[1] ? 4'b1100 : 4'b0011; end
            default: begin st_data = rs2_val;            st_strb = 4'b1111; end
        endcase
    end

    // ---------------------------------------------------------------- bus outputs
    wire in_fetch = (state == S_FETCH);
    wire in_mem   = (state == S_MEM);
    assign mem_valid = in_fetch | in_mem;
    assign mem_instr = in_fetch;
    assign mem_addr  = in_fetch ? {pc, 2'b00} : {ea[31:2], 2'b00};
    assign mem_wdata = st_data;
    assign mem_wstrb = (in_mem & is_store) ? st_strb : 4'b0000;
    assign trap      = (state == S_TRAP);

    // ---------------------------------------------------------------- result register
    always @* begin
        rf_we    = 1'b0;
        rf_wdata = alu_result;
        if (state == S_EXEC && legal && !jump_misal) begin
            if (is_lui) begin
                rf_we = 1'b1; rf_wdata = imm_u;
            end else if (is_auipc) begin
                rf_we = 1'b1; rf_wdata = pc_target;
            end else if (is_jal | is_jalr) begin
                rf_we = 1'b1; rf_wdata = {pc_plus4, 2'b00};
            end else if (alu_is_op) begin
                rf_we = 1'b1; rf_wdata = alu_result;
            end
        end else if (in_mem && mem_ready && is_load) begin
            rf_we = 1'b1; rf_wdata = load_val;
        end
    end

    // ---------------------------------------------------------------- state machine
    always @(posedge clk) begin
        if (!rst_n) begin
            state <= S_FETCH;
            pc    <= RESET_VECTOR[31:2];
        end else begin
            case (state)
                S_FETCH: if (mem_ready) begin
                    ir    <= mem_rdata;
                    state <= S_EXEC;
                end
                S_EXEC: begin
                    if (!legal || jump_misal) begin
                        state <= S_TRAP;
                    end else if (is_load | is_store) begin
                        state <= misal ? S_TRAP : S_MEM;
                    end else begin
                        state <= S_FETCH;
                        pc    <= take_jump ? jump_addr[31:2] : pc_plus4;
                    end
                end
                S_MEM: if (mem_ready) begin
                    state <= S_FETCH;
                    pc    <= pc_plus4;
                end
                default: state <= S_TRAP;
            endcase
        end
    end
endmodule
