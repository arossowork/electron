// RV32I register file for rv32i_pipe: x1..x31 as plain flip-flops WITHOUT reset, x0 reads as zero.
// Two asynchronous read ports, one synchronous write port. A write enable for x0 must not be given (the core
// never does: its write enable already includes rd != 0).
//
// Why no reset: a reset on 992 flip-flops costs an AND gate in front of every data input (area, and one more gate on
// the write path) and a 992-load reset net. The price is X-safety: a register that was never written reads as X in
// simulation (and as an undefined value in silicon). Software must write a register before it reads it; the test
// environment (fw/env/riscv_test.h) and the random-test generator clear x1..x31 first. The core's control flip-flops
// do have a reset, and no control signal depends on the value of a register that nothing uses.
module rv32i_pipe_regfile (
    input  wire        clk,
    input  wire        we,
    input  wire [4:0]  waddr,
    input  wire [31:0] wdata,
    input  wire [4:0]  raddr1,
    output wire [31:0] rdata1,
    input  wire [4:0]  raddr2,
    output wire [31:0] rdata2
);
    // All 32 registers side by side: register i is flat[32*i +: 32]. Register 0 is the constant zero.
    wire [32*32-1:0] flat;
    assign flat[31:0] = 32'b0;

    genvar i;
    generate
        for (i = 1; i < 32; i = i + 1) begin : g_reg
            reg [31:0] q;
            always @(posedge clk) begin
                if (we && waddr == i[4:0]) q <= wdata;
            end
            assign flat[32*i +: 32] = q;
        end
    endgenerate

    assign rdata1 = flat[32*raddr1 +: 32];
    assign rdata2 = flat[32*raddr2 +: 32];
endmodule
