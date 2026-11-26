# Firmware of the moe-tile controller (docs/moe-tile.md section 6). RV32I, no stack, no data memory: state lives in
# registers, I/O is memory-mapped (the base of the MMIO block is in s0).
#
# The precision belongs to the record (note 3.2, 4.3 decision A): CONFIG reads the 4 index words, a miss loads exactly the
# record n (2 + 32 b words from its own offset), and the unit's precision comes from word 0 of the loaded slot.
# Registers:   s0 MMIO base          s1 tag of slot 0 (-1: invalid)      s2 tag of slot 1 (-1: invalid)
#              s3 mru (slot used last)
#              s4 index summary, field n = bits [8n+7:8n]: [3:0] P_n = sum over the records i < n of (1 << pc_i), [5:4] pc_n
#                 (the offset of record n is 2 n + 64 P_n, its length is 2 + (64 << pc_n): no multiplier)
#              s5 MATVEC W1 command word without sh, base and prec   s6 the same for W2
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
        .equ PEEK,     0x40             # word k of slot s: PEEK + 16 s + 4 k, k = 0..3
        # CMD word: op[2:0] a[5:3] d[8:6] n[12:9] sh[17:13] imm[27:18] prec[29:28] g[30]
        .equ C_W1,     (0 | (0 << 3) | (1 << 6) | (7 << 9) | (1 << 30))      # MATVEC a=0 d=1 R=8 G=2
        .equ C_W2,     (0 | (1 << 3) | (2 << 6) | (15 << 9))                 # MATVEC a=1 d=2 R=16 G=1
        .equ C_INIT,   (4 | (3 << 3) | (3 << 6))                             # LUT sel 0 on register 3, element 0 only
        .equ C_LUT,    (4 | (1 << 3) | (1 << 6) | (7 << 9))                  # LUT sel 0 (SILU) a=1 d=1 len 8, in place

        .section .text.init
        .globl _start
_start:
        lui   s0, 0x40000
        li    s1, -1                    # both slots invalid, mru = 0 (CONFIG does the same later)
        li    s2, -1
        li    s3, 0
        li    s4, 0                     # empty index until the first CONFIG
        li    s5, C_W1
        li    s6, C_W2
        # The unit's word-address counter (ws_q, the MATVEC address) has no reset: it is X after power-up. In RTL the
        # first command loads it. In the synthesized netlist the next-state logic of its higher bits depends on the
        # lower bits through the incrementer's carry and does not mask that carry while a command is taken, so with
        # ws_q unknown the first MATVEC got an X base address in bits 2..9 (gate level on gf180mcuD, moe_unit.v is
        # shared and not edited here). Ten commands (one more known bit each, in the worst case of a ripple, the counter
        # has 10 bits) that load ws_q = 0 make it known: LUT on register 3, one element (its content is X and is
        # overwritten by the first EMBED, nothing reads it before).
        li    t3, C_INIT
        li    t0, 10
init_unit:
        sw    t3, CMD(s0)               # waits while the unit is busy
        addi  t0, t0, -1
        bnez  t0, init_unit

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
        slli  t3, a3, 4
        add   t3, t3, s0
        lw    t4, PEEK(t3)              # word 0 of the slot: sh1 | pc << 5
        lw    t5, PEEK+4(t3)            # word 1: sh2
        andi  t0, t4, 31                # sh1
        srli  t4, t4, 5
        andi  t4, t4, 3                 # pc of the record that sits in the slot (cmd_prec: 0, 1, 2 = 2, 4, 8 bits)
        slli  t1, t4, 28                # prec field of the command words
        slli  t6, a3, 8
        slli  t3, a3, 1
        add   t6, t6, t3
        addi  t6, t6, 2                 # base of W1 = slot*258 + 2
        slli  t0, t0, 13
        slli  t3, t6, 18
        or    t0, t0, t3
        or    t0, t0, s5
        or    t0, t0, t1
        sw    t0, CMD(s0)               # MATVEC W1: xn (register 0) -> hidden (register 1)
        li    t3, C_LUT
        sw    t3, CMD(s0)               # SILU on the 8 hidden elements, in place
        li    t2, 32
        sll   t2, t2, t4                # 16 b = 32 << pc
        add   t6, t6, t2                # base of W2 = base of W1 + 16 b
        slli  t5, t5, 13
        slli  t6, t6, 18
        or    t5, t5, t6
        or    t5, t5, s6
        or    t5, t5, t1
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
do_config:                              # the payload byte is reserved (0); reads the index table of the slow memory
        li    t3, 0x40FFC               # 4 words from 0x0FFC into slot 0 (words 0..3), which CONFIG empties anyway
        sw    t3, SM_GO(s0)
        li    s1, -1                    # both slots invalid, mru = 0
        li    s2, -1
        li    s3, 0
        lw    zero, SM_WAIT(s0)         # the load has finished
        lw    t0, PEEK(s0)              # pc of the records 0 .. 3
        lw    t1, PEEK+4(s0)
        lw    t2, PEEK+8(s0)
        lw    t3, PEEK+12(s0)
        li    t4, 1
        sll   t5, t4, t0                # P_1 = 1 << pc_0
        slli  s4, t0, 4                 # field 0 = pc_0 << 4 (P_0 = 0)
        slli  t6, t1, 4
        or    t6, t6, t5                # field 1 = P_1 | pc_1 << 4
        slli  t6, t6, 8
        or    s4, s4, t6
        sll   t6, t4, t1
        add   t5, t5, t6                # P_2 = P_1 + (1 << pc_1)
        slli  t6, t2, 4
        or    t6, t6, t5
        slli  t6, t6, 16
        or    s4, s4, t6
        sll   t6, t4, t2
        add   t5, t5, t6                # P_3 = P_2 + (1 << pc_2)
        slli  t6, t3, 4
        or    t6, t6, t5
        slli  t6, t6, 24
        or    s4, s4, t6
        li    t3, 7                     # ACK
        sw    t3, TX_GO(s0)
        j     done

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
lk_load:                                # record n: address 2 n + 64 P_n, length 2 + (64 << pc_n), into slot a3
        slli  t3, a2, 3
        srl   t3, s4, t3                # field n of the index summary in bits [7:0]
        andi  t4, t3, 15                # P_n
        srli  t3, t3, 4
        andi  t3, t3, 3                 # pc_n
        slli  t4, t4, 6
        slli  t5, a2, 1
        add   t4, t4, t5                # address
        li    t5, 64
        sll   t5, t5, t3
        addi  t5, t5, 2                 # words
        slli  t5, t5, 16
        or    t4, t4, t5
        slli  t5, a3, 25
        or    t4, t4, t5
        sw    t4, SM_GO(s0)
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
