# A long program for the simulator speed comparison (written for this project, not from riscv-tests).
# 30000 rounds of xorshift32 on x11, a store and a load back through a 16-word buffer, and a checksum of the loaded
# words. About 14 instructions a round, so about 420000 instructions. The expected checksum is computed with the same
# steps in Python (see build.sh).
#include "riscv_test.h"

RVTEST_RV32U
RVTEST_CODE_BEGIN
        li   x10, 30000
        li   x11, 12345
        li   x12, 0
        la   x13, buf
loop:
        slli x14, x11, 13
        xor  x11, x11, x14
        srli x14, x11, 17
        xor  x11, x11, x14
        slli x14, x11, 5
        xor  x11, x11, x14
        andi x15, x11, 0x3c
        add  x16, x13, x15
        sw   x11, 0(x16)
        lw   x17, 0(x16)
        add  x12, x12, x17
        addi x10, x10, -1
        bnez x10, loop
        li   TESTNUM, 1
        li   x7, 0x255ac0c2
        bne  x12, x7, fail
        RVTEST_PASS
fail:
        RVTEST_FAIL
RVTEST_CODE_END

        .data
RVTEST_DATA_BEGIN
buf:    .skip 64
RVTEST_DATA_END
