// RV32I register file: x1..x31 as plain flip-flops (no SRAM macro, no reset), x0 reads as zero.
// Two asynchronous read ports and one synchronous write port. A write to x0 is ignored.
// The registers have no reset: software must not read a register it has not written (the test environment
// clears them first).
module rv32i_regfile (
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
