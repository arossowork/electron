// RV32I integer ALU: purely combinational, one result per cycle (barrel shifter, no iteration).
// `funct3` selects the operation as in the OP and OP-IMM encodings; `alt` is instruction bit 30
// (SUB instead of ADD, SRA instead of SRL). The flags eq, lt and ltu compare a with b and serve the branches.
module rv32i_alu (
    input  wire [31:0] a,
    input  wire [31:0] b,
    input  wire [2:0]  funct3,
    input  wire        alt,
    output reg  [31:0] result,
    output wire        eq,
    output wire        lt,
    output wire        ltu
);
    assign eq  = (a == b);
    assign lt  = ($signed(a) < $signed(b));
    assign ltu = (a < b);

    wire [4:0]  shamt = b[4:0];
    wire [31:0] sum   = alt ? (a - b) : (a + b);
    // Arithmetic right shift: extend the sign bit only for SRA.
    wire signed [32:0] sra_in = {alt & a[31], a};
    wire [31:0] shr   = sra_in >>> shamt;

    always @* begin
        case (funct3)
            3'b000:  result = sum;
            3'b001:  result = a << shamt;
            3'b010:  result = {31'b0, lt};
            3'b011:  result = {31'b0, ltu};
            3'b100:  result = a ^ b;
            3'b101:  result = shr;
            3'b110:  result = a | b;
            default: result = a & b;
        endcase
    end
endmodule
