// Minimal test environment for rv32i_core (replaces riscv-tests' env/p/riscv_test.h; written for this project).
// No CSRs, no traps, no interrupts. The program starts at address 0 (see link.ld), clears x1..x31 (the core's
// register file has no reset) and runs the test. The verdict is one store to TOHOST, which the testbench watches:
//   1            pass
//   2*n + 1      failed test case number n (n = TESTNUM, at least 1)
#ifndef RV32I_CORE_RISCV_TEST_H
#define RV32I_CORE_RISCV_TEST_H

#define TOHOST_HI 0x10000000          // lui immediate: TOHOST = 0x1000_0000, outside the memory

#define RVTEST_RV32U
#define RVTEST_RV64U

#define TESTNUM gp

#define RVTEST_CODE_BEGIN \
        .section .text.init,"ax",@progbits; \
        .globl _start; \
_start: \
        li x1,0; li x2,0; li x3,0; li x4,0; li x5,0; li x6,0; li x7,0; li x8,0; li x9,0; li x10,0; li x11,0; li x12,0; li x13,0; li x14,0; li x15,0; li x16,0; li x17,0; li x18,0; li x19,0; li x20,0; li x21,0; li x22,0; li x23,0; li x24,0; li x25,0; li x26,0; li x27,0; li x28,0; li x29,0; li x30,0; li x31,0; \
        .align 2;

#define RVTEST_CODE_END

#define RVTEST_PASS \
        fence; \
        li gp, 1; \
        lui t6, %hi(TOHOST_HI); \
        sw gp, 0(t6); \
1:      j 1b;

#define RVTEST_FAIL \
        fence; \
        bnez gp, 1f; \
        li gp, 1; \
1:      slli gp, gp, 1; \
        ori gp, gp, 1; \
        lui t6, %hi(TOHOST_HI); \
        sw gp, 0(t6); \
2:      j 2b;

#define RVTEST_DATA_BEGIN .align 4; .global begin_signature; begin_signature:
#define RVTEST_DATA_END   .align 4; .global end_signature; end_signature:

#endif
