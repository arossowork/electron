// Fast memory of the tile: 2 slots x 258 words x 8 bits in flip-flops (no reset, no macro). Slot s, word w is at
// word address s*258 + w. One write port (the slow-memory loader), one combinational read port (the unit's weight-memory
// port, 10-bit address, addresses above 515 read 0) and a peek of the first four words of a slot (the two header words
// of a record, and the four index words that CONFIG loads into slot 0).
module moe_tile_fmem (
    input  wire       clk,
    input  wire       we,
    input  wire [9:0] waddr,
    input  wire [7:0] wdata,
    input  wire [9:0] raddr,
    output wire [7:0] rdata,
    input  wire       pk_slot,
    input  wire [1:0] pk_word,
    output wire [7:0] pk_data
);
    reg [7:0] m [0:515];

    always @(posedge clk) begin
        if (we && waddr < 10'd516) m[waddr] <= wdata;
    end

    assign rdata   = (raddr < 10'd516) ? m[raddr] : 8'd0;
    wire [9:0] pk_a = pk_slot ? (10'd258 + {8'd0, pk_word}) : {8'd0, pk_word};
    assign pk_data = m[pk_a];
endmodule
