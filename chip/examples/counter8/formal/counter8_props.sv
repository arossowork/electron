// Formal properties of counter8, in a wrapper so the RTL stays untouched. Run by the `formal` stage (SymbiYosys).
// The wrapper has the same inputs as counter8; its own cycle counter starts a reset in the first cycle.
module counter8_props (
    input wire clk,
    input wire rst,
    input wire en
);
    wire [7:0] count;
    counter8 dut (.clk(clk), .rst(rst), .en(en), .count(count));

    reg f_past_valid = 1'b0;
    always @(posedge clk) f_past_valid <= 1'b1;
    always @(*) if (!f_past_valid) assume(rst);              // the first cycle is a reset

    always @(posedge clk) if (f_past_valid) begin
        // reset wins over enable and clears the count
        if ($past(rst))                          assert(count == 8'd0);
        // without enable the count holds
        if (!$past(rst) && !$past(en))           assert(count == $past(count));
        // with enable it counts up by one
        if (!$past(rst) && $past(en))            assert(count == $past(count) + 8'd1);
        // and wraps from 255 to 0
        if (!$past(rst) && $past(en) && $past(count) == 8'hff) assert(count == 8'd0);
    end

    // counting is reachable from reset: sixteen steps of enable reach 16 (keeps the properties above from being vacuous)
    always @(posedge clk) cover(f_past_valid && count == 8'd16);
endmodule
