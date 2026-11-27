// Not part of the flow: measures cycles per instruction of rv32i_core on the programs of rv32i_pipe (the generated
// random and directed ones), always-ready memory, to compare with rv32i_pipe. Instructions are counted as the bus
// fetches of rv32i_core (one per executed instruction).
//   iverilog -g2012 -o /tmp/cpi.vvp tb/tb_core_cpi.v ../rv32i_core/rtl/*.v
//   vvp -n /tmp/cpi.vvp +hexdir=fw/hex +list=tests_pipe.txt +kind=rand
`timescale 1ns/1ps
module tb_core_cpi;
    reg clk = 0, rst_n = 0;
    wire mem_valid, mem_instr, trap;
    reg mem_ready = 1;
    wire [31:0] mem_addr, mem_wdata, mem_rdata;
    wire [3:0] mem_wstrb;
    rv32i_core dut (.clk(clk), .rst_n(rst_n), .mem_valid(mem_valid), .mem_instr(mem_instr), .mem_ready(mem_ready),
                    .mem_addr(mem_addr), .mem_wdata(mem_wdata), .mem_wstrb(mem_wstrb), .mem_rdata(mem_rdata), .trap(trap));
    always #5 clk = ~clk;
    reg [31:0] mem [0:16383];
    assign mem_rdata = (mem_addr < 65536) ? mem[mem_addr[15:2]] : 32'hdead_beef;
    integer cyc, instrs, done, i, fd, f, wi, tot_c, tot_i, n;
    reg [31:0] w;
    reg [8*64-1:0] name, kind, listf, hexdir;
    reg [8*320-1:0] path;
    integer sweep;
    always @(posedge clk) if (rst_n) begin
        cyc = cyc + 1;
        if (mem_valid && mem_ready) begin
            if (mem_instr) instrs = instrs + 1;
            if (mem_wstrb != 0) begin
                if (mem_addr == 32'h1000_0000) done = 1;
                else begin
                    if (mem_wstrb[0]) mem[mem_addr[15:2]][7:0] <= mem_wdata[7:0];
                    if (mem_wstrb[1]) mem[mem_addr[15:2]][15:8] <= mem_wdata[15:8];
                    if (mem_wstrb[2]) mem[mem_addr[15:2]][23:16] <= mem_wdata[23:16];
                    if (mem_wstrb[3]) mem[mem_addr[15:2]][31:24] <= mem_wdata[31:24];
                end
            end
        end
    end
    initial begin
        if (!$value$plusargs("hexdir=%s", hexdir)) hexdir = "fw/hex";
        if (!$value$plusargs("list=%s", listf)) listf = "tests_pipe.txt";
        if (!$value$plusargs("kind=%s", kind)) kind = "rand";
        tot_c = 0; tot_i = 0;
        $sformat(path, "%0s/%0s", hexdir, listf);
        fd = $fopen(path, "r");
        while ($fscanf(fd, "%s %s %d\n", name, path, sweep) == 3) begin
            if (path == kind) begin
                for (i = 0; i < 16384; i = i + 1) mem[i] = 0;
                $sformat(path, "%0s/%0s.hex", hexdir, name);
                f = $fopen(path, "r"); wi = 0;
                while ($fscanf(f, "%h\n", w) == 1) begin mem[wi] = w; wi = wi + 1; end
                $fclose(f);
                rst_n = 0; cyc = 0; instrs = 0; done = 0;
                repeat (3) @(negedge clk);
                rst_n = 1;
                n = 0;
                while (!done && n < 3000000) begin @(negedge clk); n = n + 1; end
                tot_c = tot_c + cyc; tot_i = tot_i + instrs;
            end
        end
        $display("rv32i_core: %0d instructions in %0d cycles, CPI %0d.%03d", tot_i, tot_c, tot_c / tot_i, ((tot_c * 1000) / tot_i) % 1000);
        $finish;
    end
endmodule
