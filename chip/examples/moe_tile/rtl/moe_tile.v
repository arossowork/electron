// moe_tile: one tile of the moe-tile demonstrator (docs/moe-tile.md sections 5 to 8; the memory map, the MMIO registers
// and the firmware flow are in section 6). An rv32i_core runs a firmware from a combinational ROM; it drives a
// compute unit (NV = 4), a fast memory (2 slots of 258 words in flip-flops), a slow-memory loader and the link engines
// through memory-mapped registers. There is no data RAM and no stack.
//
// Bus: instruction fetches (mem_instr = 1) read the ROM; data accesses in 0x4000_0000..0x4FFF_FFFF are MMIO (only
// address bits 7:2 are decoded). The bus is always ready except for the accesses that wait on purpose (RX_HDR read
// until a message is pending, CMD write while the unit is busy, TX_GO write while the unit or the transmitter is busy,
// POP write while the transmitter is busy, SM_GO write and SM_WAIT read while the loader is busy).
module moe_tile (
    input  wire       clk,
    input  wire       rst_n,                 // synchronous, active low

    // link from the control die (docs/moe-tile.md 8.1): a byte moves at the edge where rx_v and rx_r are 1
    input  wire [7:0] rx_d,
    input  wire       rx_v,
    input  wire       rx_l,
    output wire       rx_r,
    // link to the control die
    output wire [7:0] tx_d,
    output wire       tx_v,
    output wire       tx_l,
    input  wire       tx_r,

    // slow memory (section 7)
    output wire       sm_cs_n,
    output wire       sm_mosi,
    input  wire       sm_miso,

    // one-cycle event pulses, raised by firmware writes to EVT
    output wire       evt_act_hit,
    output wire       evt_act_miss,
    output wire       evt_pf_load
);
    // ------------------------------------------------------------------ the core and its bus
    wire        mem_valid, mem_instr, mem_ready, trap;
    wire [31:0] mem_addr, mem_wdata, mem_rdata;
    wire [3:0]  mem_wstrb;

    rv32i_core u_core (
        .clk(clk), .rst_n(rst_n),
        .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
        .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rdata(mem_rdata),
        .trap(trap)
    );

    wire [31:0] rom_q;
    moe_tile_rom u_rom (.addr(mem_addr[9:2]), .q(rom_q));

    // ------------------------------------------------------------------ MMIO decode
    localparam [5:0] A_RX_HDR = 6'h00, A_RX_B1 = 6'h01, A_RX_B2 = 6'h02,   // 0x00 0x04 0x08  read
                     A_POP    = 6'h04, A_TX_GO = 6'h05, A_CMD   = 6'h06,   // 0x10 0x14 0x18  write
                     A_SM_GO  = 6'h07, A_SM_WAIT = 6'h08, A_EVT = 6'h09;   // 0x1C write, 0x20 read, 0x24 write
    wire        io  = (mem_addr[31:28] == 4'h4) & ~mem_instr;
    wire        wr  = |mem_wstrb;
    wire [5:0]  off = mem_addr[7:2];
    wire        pk  = io & ~wr & (off[5:3] == 3'b010);                       // 0x40..0x5F: peek of the fast memory

    wire        rx_pending, tx_busy, unit_busy, sm_busy;

    wire rd_hdr  = io & ~wr & (off == A_RX_HDR);
    wire w_pop   = io &  wr & (off == A_POP);
    wire w_txgo  = io &  wr & (off == A_TX_GO);
    wire w_cmd   = io &  wr & (off == A_CMD);
    wire w_smgo  = io &  wr & (off == A_SM_GO);
    wire rd_smw  = io & ~wr & (off == A_SM_WAIT);
    wire w_evt   = io &  wr & (off == A_EVT);

    wire stall = (rd_hdr & ~rx_pending) | (w_pop & tx_busy) | (w_txgo & (unit_busy | tx_busy)) |
                 (w_cmd & unit_busy) | (w_smgo & sm_busy) | (rd_smw & sm_busy);
    assign mem_ready = ~stall;

    wire fire     = mem_valid & mem_ready;
    wire pop      = fire & w_pop;
    wire go_tx    = fire & w_txgo;
    wire go_sm    = fire & w_smgo;
    wire cmd_val  = mem_valid & w_cmd;                    // the unit takes it at the edge where it is not busy
    wire evt_we   = fire & w_evt;

    // ------------------------------------------------------------------ events
    reg [2:0] evt_q;
    always @(posedge clk) begin
        if (!rst_n) evt_q <= 3'd0;
        else        evt_q <= evt_we ? mem_wdata[2:0] : 3'd0;
    end
    assign evt_act_hit  = evt_q[0];
    assign evt_act_miss = evt_q[1];
    assign evt_pf_load  = evt_q[2];

    // ------------------------------------------------------------------ link receive and transmit
    wire [7:0] rx_hdr, rx_b1, rx_b2;
    wire       rx_vw_en;
    wire [3:0] rx_vw_idx;
    wire [7:0] rx_vw_data;

    moe_tile_rx u_rx (
        .clk(clk), .rst_n(rst_n), .d(rx_d), .v(rx_v), .l(rx_l), .r(rx_r),
        .pending(rx_pending), .hdr(rx_hdr), .b1(rx_b1), .b2(rx_b2), .pop(pop),
        .vw_en(rx_vw_en), .vw_idx(rx_vw_idx), .vw_data(rx_vw_data)
    );

    wire [2:0] tx_vr_reg;
    wire [3:0] tx_vr_idx;
    wire [7:0] vr_data;

    moe_tile_tx u_tx (
        .clk(clk), .rst_n(rst_n), .d(tx_d), .v(tx_v), .l(tx_l), .r(tx_r),
        .go(go_tx), .typ(mem_wdata[2:0]), .tag(rx_hdr[3:0]), .b1(rx_b1), .b2(rx_b2),
        .vr_reg(tx_vr_reg), .vr_idx(tx_vr_idx), .vr_data(vr_data), .busy(tx_busy)
    );

    // ------------------------------------------------------------------ slow-memory loader and fast memory
    wire       fm_we;
    wire [9:0] fm_waddr, wm_addr;
    wire [7:0] fm_wdata, wm_data, pk_data;
    wire       sm_vw_en;
    wire [3:0] sm_vw_idx;
    wire [7:0] sm_vw_data;

    moe_tile_sm u_sm (
        .clk(clk), .rst_n(rst_n), .go(go_sm), .cmd(mem_wdata[26:0]), .busy(sm_busy),
        .sm_cs_n(sm_cs_n), .sm_mosi(sm_mosi), .sm_miso(sm_miso),
        .fm_we(fm_we), .fm_addr(fm_waddr), .fm_data(fm_wdata),
        .vw_en(sm_vw_en), .vw_idx(sm_vw_idx), .vw_data(sm_vw_data)
    );

    moe_tile_fmem u_fmem (
        .clk(clk), .we(fm_we), .waddr(fm_waddr), .wdata(fm_wdata), .raddr(wm_addr), .rdata(wm_data),
        .pk_slot(mem_addr[4]), .pk_word(mem_addr[3:2]), .pk_data(pk_data)
    );

    // ------------------------------------------------------------------ compute unit
    // CMD word: [2:0] op, [5:3] a, [8:6] d, [12:9] n, [17:13] sh, [27:18] imm, [29:28] prec, [30] g.
    // The loader (register 3) and the receive engine (register 0) share the vector write port; they never run at once.
    wire       vw_en   = sm_vw_en | rx_vw_en;
    wire [2:0] vw_reg  = sm_vw_en ? 3'd3 : 3'd0;
    wire [3:0] vw_idx  = sm_vw_en ? sm_vw_idx : rx_vw_idx;
    wire [7:0] vw_data = sm_vw_en ? sm_vw_data : rx_vw_data;
    wire [23:0] acc_unused;

    moe_unit #(.NV(4)) u_unit (
        .clk(clk), .rst_n(rst_n),
        .cmd_valid(cmd_val), .cmd_op(mem_wdata[2:0]), .cmd_a(mem_wdata[5:3]), .cmd_b(3'd0), .cmd_d(mem_wdata[8:6]),
        .cmd_n(mem_wdata[12:9]), .cmd_sh(mem_wdata[17:13]), .cmd_imm(mem_wdata[27:18]), .cmd_prec(mem_wdata[29:28]),
        .cmd_g(mem_wdata[30]), .cmd_keep(1'b0), .busy(unit_busy),
        .vw_en(vw_en), .vw_reg(vw_reg), .vw_idx(vw_idx), .vw_data(vw_data),
        .vr_reg(tx_vr_reg), .vr_idx(tx_vr_idx), .vr_data(vr_data),
        .acc(acc_unused), .wm_addr(wm_addr), .wm_data(wm_data)
    );

    // ------------------------------------------------------------------ read data
    reg [31:0] io_rd;
    always @* begin
        io_rd = 32'd0;
        if (pk)                      io_rd = {24'd0, pk_data};
        else case (off)
            A_RX_HDR: io_rd = {24'd0, rx_hdr};
            A_RX_B1:  io_rd = {24'd0, rx_b1};
            A_RX_B2:  io_rd = {24'd0, rx_b2};
            default:  io_rd = 32'd0;
        endcase
    end
    assign mem_rdata = mem_instr ? rom_q : io_rd;
endmodule
