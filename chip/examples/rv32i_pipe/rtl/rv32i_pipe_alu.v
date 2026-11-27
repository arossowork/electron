// Execute-stage ALU of rv32i_pipe: purely combinational. The operation is selected by registered one-hot controls
// (decoded one stage earlier), so no decoding sits in front of the data path. `sum` is also the address of loads,
// stores and jalr. eq, lt and ltu compare a with b and serve the branches. The result of lui, auipc, jal and jalr
// does not come from here (the core selects it from the `aux` register).
module rv32i_pipe_alu (
    input  wire [31:0] a,
    input  wire [31:0] b,
    input  wire        op_add, op_sub, op_sll, op_srl, op_sra, op_slt, op_sltu, op_xor, op_or, op_and,
    output wire [31:0] sum,
    output wire [31:0] result,
    output wire        eq,
    output wire        lt,
    output wire        ltu
);
    assign eq  = (a == b);

    // adder: a + b, or a - b = a + ~b + 1 (op_sub), on an explicit parallel-prefix carry network
    wire [31:0] bx = b ^ {32{op_sub}};
    wire [32:0] cs;
    rv32i_pipe_ks #(.N(32), .L(5)) u_add (.a(a), .b(bx), .cin(op_sub), .c(cs));
    assign sum = (a ^ bx) ^ cs[31:0];

    // comparators: the carry out of a + ~b + 1 is 1 when a >= b (unsigned)
    wire [32:0] cc;
    rv32i_pipe_ks #(.N(32), .L(5)) u_cmp (.a(a), .b(~b), .cin(1'b1), .c(cc));
    assign ltu = ~cc[32];
    assign lt  = (a[31] ^ b[31]) ? a[31] : ~cc[32];

    wire [4:0]  shamt = b[4:0];
    wire [31:0] shl   = a << shamt;
    wire signed [32:0] sr_in = {op_sra & a[31], a};
    wire [31:0] shr   = sr_in >>> shamt;

    assign result = ({32{op_add | op_sub}} & sum)
                  | ({32{op_sll}}  & shl)
                  | ({32{op_srl | op_sra}} & shr)
                  | ({32{op_slt}}  & {31'b0, lt})
                  | ({32{op_sltu}} & {31'b0, ltu})
                  | ({32{op_xor}}  & (a ^ b))
                  | ({32{op_or}}   & (a | b))
                  | ({32{op_and}}  & (a & b));
endmodule
