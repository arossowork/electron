// icflow_check.vh: helpers for self-checking benches. Every bench compiled by icflow finds this file with
// `include "icflow_check.vh"` (the directory is on the include path, read-only; docs/chip-yaml.md, "Testbench verdict").
//
// ICFLOW_NO_X(SIG, ARMED): from the moment ARMED is true, any X or Z bit in SIG (a net, a reg or a concatenation)
// prints a line starting with FAIL and ends the simulation, so the test cannot pass. Use it on the outputs the bench
// observes, with ARMED true once the design is out of reset. It looks at every change of SIG and of ARMED, so an X
// that is already there when ARMED rises is caught too.
//
//     reg armed = 0;                         // set to 1 after reset
//     `ICFLOW_NO_X({tx, busy}, armed)
//
// Compare with `===` and `!==` everywhere else: `==` and `!=` give X for an X operand, and `if (X)` takes the else branch,
// which lets a bench pass on an unknown value.
`ifndef ICFLOW_CHECK_VH
`define ICFLOW_CHECK_VH
`define ICFLOW_NO_X(SIG, ARMED) \
    always @(SIG or ARMED) \
        if ((ARMED) && ((^(SIG)) === 1'bx)) begin \
            $display("FAIL: X or Z on %0s at %0t ps", `"SIG`", $time); \
            $finish; \
        end
`endif
