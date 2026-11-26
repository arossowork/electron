# Firmware of the moe-tile controller (docs/moe-tile.md section 6). RV32I, no stack, no data memory: state lives in
# registers, I/O is memory-mapped (the base of the MMIO block is in s0).
#
# Registers:   s0 MMIO base          s1 tag of slot 0 (-1: invalid)      s2 tag of slot 1 (-1: invalid)
#              s3 mru (slot used last)   s4 p = b/4 (0: 2 bits, 1: 4 bits, 2: 8 bits)
#              s5 MATVEC W1 command word without sh and base   s6 the same for W2   s7 offset of W2 in a record
#              a0 header byte 1, a1 header byte 2, a2 n (local record index), a3 slot, a4 1 on a cache hit
# Several MMIO accesses wait on purpose (the core is held by the bus): RX_HDR until a message is pending, CMD while the
# unit is busy, TX_GO until the unit is idle, POP until the reply is sent, SM_GO and SM_WAIT while the loader runs.
        .option norvc
        .equ RX_HDR,   0x00
        .equ RX_B1,    0x04
        .equ RX_B2,    0x08
        .equ POP,      0x10
        .equ TX_GO,    0x14
        .equ CMD,      0x18
        .equ SM_GO,    0x1c
        .equ SM_WAIT,  0x20
        .equ EVT,      0x24
        .equ PEEK,     0x40
        # CMD word: op[2:0] a[5:3] d[8:6] n[12:9] sh[17:13] imm[27:18] prec[29:28] g[30]
        .equ C_W1,     (0 | (0 << 3) | (1 << 6) | (7 << 9) | (1 << 30))      # MATVEC a=0 d=1 R=8 G=2
        .equ C_W2,     (0 | (1 << 3) | (2 << 6) | (15 << 9))                 # MATVEC a=1 d=2 R=16 G=1
        .equ C_LUT,    (4 | (1 << 3) | (1 << 6) | (7 << 9))                  # LUT sel 0 (SILU) a=1 d=1 len 8, in place

        .section .text.init
        .globl _start
_start:
        lui   s0, 0x40000
        li    s1, -1                    # both slots invalid, mru = 0 (CONFIG does the same later)
        li    s2, -1
        li    s3, 0
        li    a0, 8                     # 8 bits until the first CONFIG
        jal   ra, cfg

main:
        lw    t0, RX_HDR(s0)            # waits until a message is pending
        lw    a0, RX_B1(s0)
        lw    a1, RX_B2(s0)
        srli  t3, a1, 2                 # n = layer*2 + (expert >> 2)   (used by ACT and PREFETCH)
        slli  t4, a0, 1
        add   a2, t3, t4
        srli  t0, t0, 4                 # type
        li    t1, 1
        beq   t0, t1, do_act
        li    t1, 2
        beq   t0, t1, do_pf
        li    t1, 3
        beq   t0, t1, do_config
        li    t1, 5
        beq   t0, t1, do_embed
done:                                   # unknown type: dropped
        sw    zero, POP(s0)             # waits until the reply has been sent, then frees the receiver
        j     main

# ---------------------------------------------------------------------------------------------------------- ACT
do_act:
        jal   ra, lookup
        li    t3, 1                     # evt_act_hit
        bnez  a4, act_ev
        li    t3, 2                     # evt_act_miss
act_ev:
        sw    t3, EVT(s0)
        lw    zero, SM_WAIT(s0)         # the load of a miss has finished
        slli  t3, a3, 3
        add   t3, t3, s0
        lw    t4, PEEK(t3)              # sh1 of the slot
        lw    t5, PEEK+4(t3)            # sh2
        slli  t6, a3, 8
        slli  t3, a3, 1
        add   t6, t6, t3
        addi  t6, t6, 2                 # base of W1 = slot*258 + 2
        slli  t4, t4, 13
        slli  t3, t6, 18
        or    t4, t4, t3
        or    t4, t4, s5
        sw    t4, CMD(s0)               # MATVEC W1: xn (register 0) -> hidden (register 1)
        li    t3, C_LUT
        sw    t3, CMD(s0)               # SILU on the 8 hidden elements, in place
        add   t6, t6, s7                # base of W2 = base of W1 + 16 b
        slli  t5, t5, 13
        slli  t6, t6, 18
        or    t5, t5, t6
        or    t5, t5, s6
        sw    t5, CMD(s0)               # MATVEC W2: hidden -> y (register 2)
        li    t3, 4                     # RES
        sw    t3, TX_GO(s0)
        j     done

# ----------------------------------------------------------------------------------------------------- PREFETCH
do_pf:
        jal   ra, lookup
        bnez  a4, done                  # resident: only marked most recently used
        li    t3, 4                     # evt_pf_load
        sw    t3, EVT(s0)
        lw    zero, SM_WAIT(s0)         # the next message must not see a half-loaded slot
        j     done

# ------------------------------------------------------------------------------------------------------- CONFIG
do_config:
        jal   ra, cfg
        li    t3, 7                     # ACK
        sw    t3, TX_GO(s0)
        j     done

# a0 = b (2, 4 or 8): set the precision, clear the valid bits and mru.
cfg:
        srli  s4, a0, 2
        li    s1, -1
        li    s2, -1
        li    s3, 0
        slli  t3, s4, 28
        li    t4, C_W1
        or    s5, t3, t4
        li    t4, C_W2
        or    s6, t3, t4
        li    s7, 32
        sll   s7, s7, s4
        ret

# ------------------------------------------------------------------------------------------------------- EMBED
do_embed:                               # a0 = token id: load the 16-byte row at 0x1000 + 16 token into register 3
        slli  t3, a0, 4
        lui   t4, 1
        add   t3, t3, t4
        lui   t4, 0x4100                # 16 words << 16 | destination 2 (vector register 3) << 25
        or    t3, t3, t4
        sw    t3, SM_GO(s0)
        lw    zero, SM_WAIT(s0)
        li    t3, 6                     # ROW
        sw    t3, TX_GO(s0)
        j     done

# ------------------------------------------------------------------------------------------ cache lookup (4.4)
# in a2 = n; out a3 = slot, a4 = 1 on a hit. On a miss: victim = lowest invalid slot, else the least recently used
# (the one that is not mru); tag set, victim becomes mru, load started (SM_GO).
lookup:
        beq   a2, s1, lk_hit0
        beq   a2, s2, lk_hit1
        bltz  s1, lk_v0
        bltz  s2, lk_v1
        xori  a3, s3, 1
        j     lk_set
lk_v0:  li    a3, 0
        j     lk_set
lk_v1:  li    a3, 1
lk_set: mv    s3, a3
        bnez  a3, lk_t1
        mv    s1, a2
        j     lk_load
lk_t1:  mv    s2, a2
lk_load:                                # address n*(2+32b) = (n << 1) + (n << (6+p)), words 2 + (64 << p), slot
        slli  t3, a2, 1
        addi  t4, s4, 6
        sll   t4, a2, t4
        add   t3, t3, t4
        li    t4, 64
        sll   t4, t4, s4
        addi  t4, t4, 2
        slli  t4, t4, 16
        or    t3, t3, t4
        slli  t4, a3, 25
        or    t3, t3, t4
        sw    t3, SM_GO(s0)
        li    a4, 0
        ret
lk_hit0: li   a3, 0
        li    s3, 0
        li    a4, 1
        ret
lk_hit1: li   a3, 1
        li    s3, 1
        li    a4, 1
        ret
