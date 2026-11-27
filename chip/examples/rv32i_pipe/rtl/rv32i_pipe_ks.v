// Kogge-Stone carry network: c[i] is the carry into bit i of a + b + cin (c[0] = cin, c[N] = carry out).
// log2(N) levels of one AND-OR gate each, instead of the 2*log2(N)-1 levels of the Brent-Kung tree that Yosys
// builds for the + operator. It is used for the ALU adder and the comparators of rv32i_pipe.
module rv32i_pipe_ks #(
    parameter N = 32,
    parameter L = 5                  // ceil(log2(N))
) (
    input  wire [N-1:0] a,
    input  wire [N-1:0] b,
    input  wire         cin,
    output wire [N:0]   c
);
    wire [N*(L+1)-1:0] g, p;
    assign g[N-1:0] = {a[N-1:1] & b[N-1:1], (a[0] & b[0]) | ((a[0] ^ b[0]) & cin)};
    assign p[N-1:0] = a ^ b;

    genvar l, i;
    generate
        for (l = 0; l < L; l = l + 1) begin : g_lvl
            for (i = 0; i < N; i = i + 1) begin : g_bit
                if (i >= (1 << l)) begin : g_op
                    assign g[N*(l+1)+i] = g[N*l+i] | (p[N*l+i] & g[N*l+i-(1<<l)]);
                    assign p[N*(l+1)+i] = p[N*l+i] & p[N*l+i-(1<<l)];
                end else begin : g_pass
                    assign g[N*(l+1)+i] = g[N*l+i];
                    assign p[N*(l+1)+i] = p[N*l+i];
                end
            end
        end
    endgenerate

    assign c[0] = cin;
    assign c[N:1] = g[N*(L+1)-1:N*L];
endmodule
