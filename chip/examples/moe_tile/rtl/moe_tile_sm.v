// Slow-memory loader of the tile (docs/moe-tile.md section 7 and 6).
//
// `go` with a command word starts one read of `n` words from word address A:
//   cmd[15:0]  A (address bits 23..16 are sent as 0: the images of the demonstrator are below 64 Ki words)
//   cmd[24:16] n, 1..511
//   cmd[26:25] destination: 0 fast-memory slot 0, 1 fast-memory slot 1 (word w goes to slot*258 + w),
//              2 vector register 3 of the compute unit (word w goes to element w mod 16)
// Transaction (cycle 0 is the first cycle with sm_cs_n low): cycles 0..23 sm_mosi shows A[23] down to A[0], cycles
// 24..24+8n-1 the memory drives sm_miso, bit 7 of each word first, sampled at the clock edge that ends the cycle; then
// one cycle with sm_cs_n high. `busy` is high for exactly 25 + 8n cycles from the edge where `go` is seen. A word is
// written (fast memory or vector port) in the cycle after its last bit was sampled.
module moe_tile_sm (
    input  wire        clk,
    input  wire        rst_n,
    input  wire        go,
    input  wire [26:0] cmd,
    output wire        busy,
    output wire        sm_cs_n,
    output wire        sm_mosi,
    input  wire        sm_miso,
    // fast memory write port
    output wire        fm_we,
    output wire [9:0]  fm_addr,
    output wire [7:0]  fm_data,
    // vector write port of the unit (register 3)
    output wire        vw_en,
    output wire [3:0]  vw_idx,
    output wire [7:0]  vw_data
);
    localparam [1:0] P_IDLE = 2'd0, P_ADDR = 2'd1, P_DATA = 2'd2, P_TAIL = 2'd3;

    reg [1:0]  ph_q;
    reg        cs_q;
    reg [23:0] asr_q;                     // address shift register, A[23] on top
    reg [4:0]  cnt_q;                     // address phase: cycle 0..23; data phase: bit 0..7 (low 3 bits)
    reg [8:0]  nw_q;                      // words still to complete
    reg [7:0]  sr_q;                      // data shift register
    reg        wen_q;                     // the word in sr_q is complete: write it in this cycle
    reg [9:0]  wa_q;                      // destination word address
    reg        vec_q;

    assign busy    = (ph_q != P_IDLE);
    assign sm_cs_n = cs_q;
    assign sm_mosi = asr_q[23];
    assign fm_we   = wen_q & ~vec_q;
    assign fm_addr = wa_q;
    assign fm_data = sr_q;
    assign vw_en   = wen_q & vec_q;
    assign vw_idx  = wa_q[3:0];
    assign vw_data = sr_q;

    always @(posedge clk) begin
        if (!rst_n) begin
            ph_q  <= P_IDLE;
            cs_q  <= 1'b1;
            wen_q <= 1'b0;
            asr_q <= 24'd0;
        end else begin
            wen_q <= 1'b0;
            if (wen_q) wa_q <= wa_q + 10'd1;
            case (ph_q)
                P_IDLE: if (go) begin
                    ph_q  <= P_ADDR;
                    cs_q  <= 1'b0;
                    asr_q <= {8'd0, cmd[15:0]};
                    cnt_q <= 5'd0;
                    nw_q  <= cmd[24:16];
                    vec_q <= cmd[26];
                    wa_q  <= (cmd[26:25] == 2'b01) ? 10'd258 : 10'd0;
                end
                P_ADDR: begin
                    asr_q <= {asr_q[22:0], 1'b0};
                    cnt_q <= cnt_q + 5'd1;
                    if (cnt_q == 5'd23) begin
                        ph_q  <= P_DATA;
                        cnt_q <= 5'd0;
                    end
                end
                P_DATA: begin
                    sr_q  <= {sr_q[6:0], sm_miso};
                    cnt_q <= cnt_q + 5'd1;
                    if (cnt_q[2:0] == 3'd7) begin
                        wen_q <= 1'b1;
                        nw_q  <= nw_q - 9'd1;
                        if (nw_q == 9'd1) begin
                            ph_q <= P_TAIL;
                            cs_q <= 1'b1;
                        end
                    end
                end
                default: ph_q <= P_IDLE;   // P_TAIL: sm_cs_n is high, the last word is written at the end of this cycle
            endcase
        end
    end
endmodule
