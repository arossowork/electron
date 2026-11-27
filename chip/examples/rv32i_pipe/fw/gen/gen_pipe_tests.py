#!/usr/bin/env python3
"""Generates the pipeline tests of rv32i_pipe: fw/hex/<name>.hex and fw/hex/tests_pipe.txt.

Needs no compiler and no network: it has its own tiny RV32I assembler. The output is committed, like the ISA tests'.
Everything is deterministic (fixed seeds). The programs have no expected values of their own: the testbench runs its
behavioural reference model over each program and compares the core with it (every retired instruction, and the final
memory). What the programs add is coverage: forwarding paths, load-use stalls, control transfers with poisoned wrong
paths, traps in many pipeline contexts, and a dense random mix.

Usage:  fw/gen/gen_pipe_tests.py [outdir]        (default: fw/hex)
Lines of tests_pipe.txt:  <name> <dir|trap|rand> <sweep 0|1>
"""
import os
import random
import sys

M32 = 0xFFFFFFFF
TOHOST = 0x10000000


# --------------------------------------------------------------------------------------------- encoders
def _r(f7, rs2, rs1, f3, rd, op=0x33):
    return (f7 << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op


def _i(imm, rs1, f3, rd, op):
    assert -2048 <= imm < 2048, imm
    return ((imm & 0xFFF) << 20) | (rs1 << 15) | (f3 << 12) | (rd << 7) | op


def _s(imm, rs2, rs1, f3):
    assert -2048 <= imm < 2048, imm
    imm &= 0xFFF
    return ((imm >> 5) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | ((imm & 0x1F) << 7) | 0x23


def _b(imm, rs2, rs1, f3):
    assert -4096 <= imm < 4096 and imm % 2 == 0, imm
    v = imm & 0x1FFF
    return (((v >> 12) & 1) << 31) | (((v >> 5) & 0x3F) << 25) | (rs2 << 20) | (rs1 << 15) | (f3 << 12) | \
        (((v >> 1) & 0xF) << 8) | (((v >> 11) & 1) << 7) | 0x63


def _u(imm20, rd, op):
    return ((imm20 & 0xFFFFF) << 12) | (rd << 7) | op


def _j(imm, rd):
    assert -(1 << 20) <= imm < (1 << 20) and imm % 2 == 0, imm
    v = imm & 0x1FFFFF
    return (((v >> 20) & 1) << 31) | (((v >> 1) & 0x3FF) << 21) | (((v >> 11) & 1) << 20) | (((v >> 12) & 0xFF) << 12) | \
        (rd << 7) | 0x6F


ALU_R = {"add": (0, 0), "sub": (0x20, 0), "sll": (0, 1), "slt": (0, 2), "sltu": (0, 3), "xor": (0, 4), "srl": (0, 5),
         "sra": (0x20, 5), "or": (0, 6), "and": (0, 7)}
ALU_I = {"addi": 0, "slti": 2, "sltiu": 3, "xori": 4, "ori": 6, "andi": 7}
BR = {"beq": 0, "bne": 1, "blt": 4, "bge": 5, "bltu": 6, "bgeu": 7}
LD = {"lb": 0, "lh": 1, "lw": 2, "lbu": 4, "lhu": 5}
ST = {"sb": 0, "sh": 1, "sw": 2}
ILLEGAL = 0x00000000


class Asm:
    """Straight-line assembler with forward labels. Words are ints; pending fixes are resolved in finish()."""

    def __init__(self):
        self.w = []
        self.fix = {}        # index -> function(addr_of_label)->word
        self.labels = {}
        self.data = {}       # byte address -> word, resolved at finish (value may be a label name)
        self.n = 0

    def pc(self):
        return 4 * len(self.w)

    def emit(self, word):
        self.w.append(word & M32)
        return len(self.w) - 1

    def label(self, name=None):
        if name is None:
            self.n += 1
            name = f".L{self.n}"
        assert name not in self.labels, name
        self.labels[name] = self.pc()
        return name

    def newlabel(self):
        self.n += 1
        return f".L{self.n}"

    # arithmetic
    def alu(self, op, rd, rs1, rs2):
        f7, f3 = ALU_R[op]
        return self.emit(_r(f7, rs2, rs1, f3, rd))

    def alui(self, op, rd, rs1, imm):
        return self.emit(_i(imm, rs1, ALU_I[op], rd, 0x13))

    def shi(self, op, rd, rs1, sh):
        f3, f7 = {"slli": (1, 0), "srli": (5, 0), "srai": (5, 0x20)}[op]
        return self.emit(_r(f7, sh, rs1, f3, rd, 0x13))

    def addi(self, rd, rs1, imm):
        return self.alui("addi", rd, rs1, imm)

    def nop(self):
        return self.addi(0, 0, 0)

    def lui(self, rd, imm20):
        return self.emit(_u(imm20, rd, 0x37))

    def auipc(self, rd, imm20=0):
        return self.emit(_u(imm20, rd, 0x17))

    def li(self, rd, v):
        v &= M32
        lo = v & 0xFFF
        if lo >= 0x800:
            lo -= 0x1000
        hi = ((v - lo) & M32) >> 12
        self.lui(rd, hi)
        self.addi(rd, rd, lo)

    # memory
    def ld(self, op, rd, off, rs1):
        return self.emit(_i(off, rs1, LD[op], rd, 0x03))

    def st(self, op, rs2, off, rs1):
        return self.emit(_s(off, rs2, rs1, ST[op]))

    # control
    def br(self, op, rs1, rs2, target):
        f3 = BR[op]
        i = self.emit(0)
        self.fix[i] = lambda addr, here=4 * i: _b(addr[target] - here, rs2, rs1, f3)
        return i

    def jal(self, rd, target):
        i = self.emit(0)
        self.fix[i] = lambda addr, here=4 * i: _j(addr[target] - here, rd)
        return i

    def jalr(self, rd, rs1, imm=0):
        return self.emit(_i(imm, rs1, 0, rd, 0x67))

    def auipc_to(self, rd, target):
        """auipc rd,0 and return a function that gives the offset to `target` for a jalr/addi right after."""
        i = self.emit(_u(0, rd, 0x17))
        return 4 * i

    def jalr_to(self, rd, rs1, auipc_pc, target):
        i = self.emit(0)
        self.fix[i] = lambda addr: _i(addr[target] - auipc_pc, rs1, 0, rd, 0x67)
        return i

    def fence(self):
        return self.emit(0x0FF0000F)

    def word_at(self, byte_addr, value):
        self.data[byte_addr] = value

    def finish(self):
        for i, fn in self.fix.items():
            self.w[i] = fn(self.labels) & M32
        return self.w


# --------------------------------------------------------------------------------------------- program frame
def build(fn, min_db=0x100):
    """Calls fn(asm, db) twice: the first time to measure the code, the second with the data base placed behind it."""
    a = Asm()
    fn(a, 0x4000)
    code = len(a.w) * 4
    db = (code + 0x40 + 0xFF) & ~0xFF
    db = max(db, min_db)
    a = Asm()
    fn(a, db)
    words = a.finish()
    assert len(words) * 4 <= db, "code overlaps the data"
    top = db + 0x800
    img = [0] * (top // 4)
    img[:len(words)] = words
    for addr, v in a.data.items():
        if isinstance(v, str):
            v = a.labels[v]
        img[(db + addr) // 4] = v & M32
    return img, a


def prologue(a, db, init=None, rng=None):
    """Clear x1..x31 (the register file has no reset), set x30 to the data base."""
    for r in range(1, 31):
        a.addi(r, 0, 0)
    a.li(30, db)
    a.addi(31, 0, 0)


def epilogue(a):
    a.lui(31, TOHOST >> 12)
    a.addi(30, 0, 1)
    a.st("sw", 30, 0, 31)
    a.jal(0, a.label())          # j .


# --------------------------------------------------------------------------------------------- forwarding matrix
def fwd_matrix(compact):
    """Producer, 0..4 independent instructions, consumer: every producer kind, every consumer kind."""

    def fn(a, db):
        rng = random.Random(1001 if compact else 1002)
        prologue(a, db)
        res = [0x180]       # result words: stored through x30
        nptr = [0]

        pool = []
        for k in range(1, 29):
            v = rng.randrange(1, 1 << 31) | rng.choice([0, 0x80000000])
            a.word_at(4 * k, v)
            pool.append((4 * k, v))
        cnt = [0]

        def newval():
            cnt[0] += 1
            return pool[cnt[0] % len(pool)]

        def kword(K):
            """A word that holds K, in the area 0x300..0x400 (cyclic)."""
            cnt[0] += 1
            s = 0x300 + 4 * (cnt[0] % 64)
            a.word_at(s, K)
            return s

        def ptr_slot(target_label=None, off=None):
            nptr[0] += 1
            s = 0x80 + 4 * nptr[0]
            assert s < 0x100
            if target_label is not None:
                a.word_at(s, target_label)             # resolved at the end
            else:
                a.word_at(s, db + off)
            return s

        def filler(d, regs=(20, 21, 22, 23, 24, 25, 26, 27)):
            for k in range(d):
                r = regs[k % len(regs)]
                if k % 3 == 0:
                    a.addi(r, r, 1)
                elif k % 3 == 1:
                    a.alu("add", r, r, r)
                else:
                    a.nop()

        def save(r):
            a.st("sw", r, res[0], 30)
            res[0] += 4
            if res[0] >= 0x1F8:
                res[0] = 0x180

        prods = ["alu", "load", "lui", "auipc", "jal", "jalr", "lbu", "lh"]
        if compact:
            prods = ["alu", "load"]
        cons = ["rs1", "rs2", "both", "sdata", "sbase", "lbase", "jbase"]
        if compact:
            cons = ["rs1", "rs2", "sdata", "sbase", "jbase"]
        dists = range(0, 4) if compact else range(0, 5)
        pregs = [5, 6, 7, 8]
        n = 0
        for prod in prods:
            for c in cons:
                for d in dists:
                    n += 1
                    rp = pregs[n % 4]
                    rq = 9
                    rd = 10 + n % 3
                    other = 14 + n % 3
                    # --- producer
                    needptr = c in ("sbase", "lbase")
                    needtgt = c == "jbase"
                    skip_label = a.newlabel()
                    if needptr:
                        if prod == "alu":
                            a.addi(rp, 30, 0x20 + 4 * (n % 8))
                        elif prod == "load":
                            a.ld("lw", rp, ptr_slot(off=0x20 + 4 * (n % 8)), 30)
                        else:
                            continue
                    elif needtgt:
                        if prod == "alu":
                            ap = a.auipc_to(rp, skip_label)           # the auipc is the producer; jalr uses an offset
                        elif prod == "load":
                            a.ld("lw", rp, ptr_slot(target_label=skip_label), 30)
                        else:
                            continue
                    else:
                        if prod == "alu":
                            a.addi(rp, rq if n % 2 else 0, rng.randrange(-2000, 2000))
                        elif prod == "load":
                            s, v = newval()
                            a.ld("lw", rp, s, 30)
                        elif prod == "lbu":
                            a.ld("lbu", rp, 4 * (1 + n % 20) + n % 4, 30)
                        elif prod == "lh":
                            a.ld("lh", rp, 4 * (1 + n % 20) + 2 * (n % 2), 30)
                        elif prod == "lui":
                            a.lui(rp, rng.randrange(1 << 20))
                        elif prod == "auipc":
                            a.auipc(rp, rng.randrange(1 << 12))
                        elif prod == "jal":
                            nx = a.newlabel()
                            a.jal(rp, nx)
                            a.label(nx)
                        elif prod == "jalr":
                            nx = a.newlabel()
                            ap = a.auipc_to(28, nx)
                            a.jalr_to(rp, 28, ap, nx)
                            a.label(nx)
                    filler(d)
                    # --- consumer
                    if c == "rs1":
                        a.alu("add", rd, rp, other)
                        save(rd)
                    elif c == "rs2":
                        a.alu("sub", rd, other, rp)
                        save(rd)
                    elif c == "both":
                        a.alu("xor", rd, rp, rp)
                        a.alu("add", rd, rp, rp)
                        save(rd)
                    elif c == "sdata":
                        a.st(rng.choice(["sw", "sw", "sh", "sb"]), rp, 0x100 + 4 * (n % 8) + 0, 30)
                    elif c == "sbase":
                        a.st("sw", other, 0, rp)
                        a.ld("lw", rd, 0, rp)
                        save(rd)
                    elif c == "lbase":
                        a.ld("lw", rd, 0, rp)
                        save(rd)
                    elif c == "jbase":
                        if prod == "alu":
                            a.jalr_to(rd, rp, ap, skip_label)
                        else:
                            a.jalr(rd, rp, 0)
                        a.emit(ILLEGAL)                        # skipped by the jump
                        a.label(skip_label)
                        save(rd)
        # branches need a known value: rq holds K, the producer delivers K, so only the right forwarding gives the
        # right outcome (beq: taken over the poison; bne: not taken, the instruction behind it must run)
        for prod in (["alu", "load", "lbu"] if not compact else ["alu", "load"]):
            for d in dists:
                for op in ("beq", "bne"):
                    for operand in (1, 2):
                        n += 1
                        rp = pregs[n % 4]
                        rq = 9
                        K = rng.randrange(1, 200)
                        a.addi(rq, 0, K)
                        filler(5)
                        if prod == "alu":
                            a.addi(rp, 0, K)
                        elif prod == "load":
                            a.ld("lw", rp, kword(K), 30)
                        else:
                            a.ld("lbu", rp, kword(K), 30)
                        filler(d)
                        tgt = a.newlabel()
                        if operand == 1:
                            a.br(op, rp, rq, tgt)
                        else:
                            a.br(op, rq, rp, tgt)
                        if op == "beq":                       # taken: the poison is skipped
                            a.st("sw", rp, 0x1FC, 30)
                            a.emit(ILLEGAL)
                        else:                                 # not taken: this runs
                            a.addi(10, 10, 1)
                        a.label(tgt)
                        save(rp)
                        save(10)
        # write-after-write priority: the younger producer wins in every stage
        for p1 in ("alu", "load"):
            for p2 in ("alu", "load"):
                for d1 in range(0, 3):
                    for d2 in range(0, 3):
                        for third in (False, True):
                            n += 1
                            rp = pregs[n % 4]
                            for which, dd in ((p1, d1), (p2, d2)) + ((("alu", 0),) if third else ()):
                                if which == "alu":
                                    a.addi(rp, 0, rng.randrange(-2000, 2000))
                                else:
                                    s, v = newval()
                                    a.ld("lw", rp, s, 30)
                                filler(dd)
                            a.alu("add", 10, rp, rp)
                            save(10)
        # x0 as a destination: nothing may be forwarded
        for prod in ("addi", "lw", "lui", "jal", "auipc"):
            for d in range(0, 4):
                n += 1
                a.addi(5, 0, 77)
                if prod == "addi":
                    a.addi(0, 0, 99)
                elif prod == "lw":
                    s, v = newval()
                    a.ld("lw", 0, s, 30)
                elif prod == "lui":
                    a.lui(0, 0x12345)
                elif prod == "auipc":
                    a.auipc(0, 0x12345)
                else:
                    nx = a.newlabel()
                    a.jal(0, nx)
                    a.label(nx)
                filler(d)
                a.alu("add", 10, 0, 5)
                a.alu("add", 11, 0, 0)
                a.st("sw", 0, 0x1F0, 30)
                a.alu("sub", 12, 0, 5)
                save(10)
                save(11)
                save(12)
        # store then load of the same word, sizes mixed, 0..3 instructions between
        for d in range(0, 4):
            for st_op, ld_op, st_off, ld_off in (("sw", "lw", 0, 0), ("sb", "lw", 1, 0), ("sh", "lw", 2, 0),
                                                 ("sw", "lbu", 0, 3), ("sw", "lh", 0, 2), ("sb", "lbu", 2, 2),
                                                 ("sh", "lhu", 0, 0), ("sb", "lb", 3, 3), ("sw", "lb", 0, 1),
                                                 ("sh", "lw", 0, 0), ("sb", "lbu", 1, 2)):
                n += 1
                a.li(5, rng.randrange(1 << 32))
                a.st(st_op, 5, 0x140 + st_off, 30)
                filler(d)
                a.ld(ld_op, 10, 0x140 + ld_off, 30)
                a.alu("add", 11, 10, 10)
                save(11)
        epilogue(a)

    return fn


# --------------------------------------------------------------------------------------------- control flow
def loaduse_branch(a, db):
    """Loads feeding branches, jalr and stores right behind them; taken and not taken; poison on wrong paths."""
    rng = random.Random(2001)
    prologue(a, db)
    for k in range(16):
        a.word_at(4 * (k + 1), rng.choice([0, 1, 5, 0xFFFFFFFF, 0x80000000, 0x7FFFFFFF]))
    res = [0x180]

    def save(r):
        a.st("sw", r, res[0], 30)
        res[0] += 4

    ops = ["beq", "bne", "blt", "bge", "bltu", "bgeu"]
    for i in range(48):
        op = ops[i % 6]
        d = i // 6 % 4
        a.ld("lw", 5, 4 * (1 + i % 16), 30)
        a.ld("lw", 6, 4 * (1 + (i * 3 + 1) % 16), 30)
        for _ in range(d % 3):
            a.addi(20, 20, 1)
        tgt = a.newlabel()
        a.br(op, 5, 6, tgt)
        a.st("sw", 5, 0x1F8, 30)
        a.addi(7, 0, 1)                          # fall-through path
        a.br("beq", 0, 0, tgt)
        a.emit(ILLEGAL)
        a.label(tgt)
        a.addi(8, 7, 2)
        save(8)
        # load, then the branch needs the value of the load and of the instruction before it
        a.ld("lw", 9, 4 * (1 + i % 16), 30)
        a.alu("add", 10, 9, 5)
        tgt2 = a.newlabel()
        a.br(op, 10, 9, tgt2)
        a.addi(7, 7, 3)
        a.label(tgt2)
        save(7)
    # a load of a jump target, then jalr at once, and with one instruction in between
    for d in range(0, 3):
        t = a.newlabel()
        a.word_at(0x80 + 4 * d, t)
        a.ld("lw", 5, 0x80 + 4 * d, 30)
        for _ in range(d):
            a.nop()
        a.jalr(1, 5, 0)
        a.emit(ILLEGAL)
        a.st("sw", 5, 0x1F8, 30)
        a.label(t)
        save(1)
    epilogue(a)


def branch_chain(a, db):
    """Taken branches back to back, branch to branch, jal to branch, tight loops, nested loops."""
    prologue(a, db)
    res = [0x180]

    def save(r):
        a.st("sw", r, res[0], 30)
        res[0] += 4

    # chain of taken branches, each target is a taken branch itself (and a jal)
    for variant in range(6):
        labs = [a.newlabel() for _ in range(6)]
        a.addi(5, 0, 3)
        a.addi(6, 0, 3)
        if variant % 3 == 0:
            a.br("beq", 5, 6, labs[0])
        elif variant % 3 == 1:
            a.jal(0, labs[0])
        else:
            a.br("bne", 5, 0, labs[0])
        a.emit(ILLEGAL)
        a.st("sw", 5, 0x1F8, 30)
        a.label(labs[0])
        a.br("bge", 5, 6, labs[1])
        a.emit(ILLEGAL)
        a.emit(ILLEGAL)
        a.label(labs[1])
        a.jal(1, labs[2])
        a.st("sw", 5, 0x1F8, 30)
        a.emit(ILLEGAL)
        a.label(labs[2])
        a.br("bgeu", 6, 5, labs[3])
        a.emit(ILLEGAL)
        a.label(labs[3])
        a.br("beq", 6, 5, labs[4])
        a.br("beq", 6, 5, labs[4])       # a taken branch right behind a taken branch (its target is a taken branch's wrong path)
        a.label(labs[4])
        save(1)
    # tight loops: the loop counter is both produced and used by the branch in the next cycle
    for n in (1, 2, 3, 7):
        a.addi(5, 0, n)
        a.addi(6, 0, 0)
        top = a.label()
        a.addi(6, 6, 3)
        a.addi(5, 5, -1)
        a.br("bne", 5, 0, top)
        save(6)
    # loops with a load in the body that the branch depends on
    for n in (2, 5):
        for k in range(8):
            a.word_at(4 * (k + 1), 5 - k)
        a.addi(5, 30, 4)
        a.addi(6, 0, 0)
        top = a.label()
        a.ld("lw", 7, 0, 5)
        a.alu("add", 6, 6, 7)
        a.addi(5, 5, 4)
        a.br("bne", 7, 0, top)
        save(6)
    # nested loops with different trip counts
    a.addi(5, 0, 4)
    outer = a.label()
    a.addi(6, 0, 3)
    inner = a.label()
    a.addi(7, 7, 1)
    a.addi(6, 6, -1)
    a.br("bne", 6, 0, inner)
    a.addi(5, 5, -1)
    a.br("bne", 5, 0, outer)
    save(7)
    # a jump into a jump, a branch not taken then taken at once
    for k in range(4):
        l1, l2 = a.newlabel(), a.newlabel()
        a.addi(5, 0, k)
        a.br("beq", 5, 0, l1)            # taken for k = 0
        a.br("bne", 5, 0, l2)            # taken for k != 0
        a.emit(ILLEGAL)
        a.label(l1)
        a.jal(0, l2)
        a.emit(ILLEGAL)
        a.label(l2)
        save(5)
    epilogue(a)


def wrongpath(a, db):
    """After every kind of taken control transfer, the words on the wrong path would do damage if they had an effect."""
    prologue(a, db)
    res = [0x180]

    def save(r):
        a.st("sw", r, res[0], 30)
        res[0] += 4

    def poison(kind, k):
        if kind == 0:
            a.emit(ILLEGAL)
        elif kind == 1:
            a.st("sw", 5, 0x1F8 - 4 * (k % 2), 30)                     # a store to the data area
        elif kind == 2:
            a.lui(29, TOHOST >> 12)
            a.st("sw", 29, 0, 29)                                       # a store to TOHOST
        elif kind == 3:
            a.emit(0x00000073)                                          # ecall
        elif kind == 4:
            a.ld("lw", 29, 0x1FD, 30)                                   # a misaligned load
        elif kind == 5:
            a.addi(5, 5, 0x111)                                         # a register write that must not happen
        elif kind == 6:
            a.addi(31, 0, 0)
            a.jal(0, "wp_far")                                          # a jal on the wrong path: must not redirect
        elif kind == 7:
            a.ld("lw", 5, 0x180, 30)
        else:
            a.emit(0x0000100F)                                          # fence.i is illegal here

    kinds = list(range(9))
    a.addi(5, 0, 5)
    for tk in ("beq", "bne", "blt", "bge", "bltu", "bgeu", "jal", "jalr", "beq_far"):
        for k in kinds:
            for depth in (1, 2, 3, 5):
                tgt = a.newlabel()
                a.addi(6, 0, 1)
                if tk == "jal":
                    a.jal(7, tgt)
                elif tk == "jalr":
                    ap = a.auipc_to(8, tgt)
                    a.jalr_to(7, 8, ap, tgt)
                elif tk == "beq_far":
                    a.br("beq", 6, 6, tgt)
                else:
                    cond = {"beq": ("beq", 6, 6), "bne": ("bne", 6, 0), "blt": ("blt", 0, 6), "bge": ("bge", 6, 0),
                            "bltu": ("bltu", 0, 6), "bgeu": ("bgeu", 6, 0)}[tk]
                    a.br(*cond, tgt)
                for j in range(depth):
                    poison((k + j) % 9, j)
                a.label(tgt)
                a.addi(9, 9, 1)
        save(9)
    a.jal(0, "wp_end")
    a.label("wp_far")
    a.emit(ILLEGAL)
    a.label("wp_end")
    epilogue(a)


def x0_misc(a, db):
    """jalr rd == rs1 and others, written so that the program ends."""
    prologue(a, db)
    res = [0x180]

    def save(r):
        a.st("sw", r, res[0], 30)
        res[0] += 4

    for k in range(6):
        a.auipc(5, 0)
        a.jalr(5, 5, 12 | 1)                    # to auipc + 12 (bit 0 cleared), over the poison; x5 = base and link
        a.emit(ILLEGAL)
        save(5)
        a.addi(6, 6, 1)
    for k in range(4):
        t = a.newlabel()
        a.jal(1, t)
        a.emit(ILLEGAL)
        a.label(t)
        a.alu("add", 2, 1, 1)
        save(2)
        a.lui(3, 0xABCDE)
        a.auipc(4, 0x12)
        a.alu("sub", 7, 3, 4)
        save(7)
    epilogue(a)


# --------------------------------------------------------------------------------------------- traps in context
def trap_programs():
    """Programs that must end in a trap, in many pipeline contexts. (name, builder)."""
    progs = []

    def mk(name, body, pre_store=True):
        def fn(a, db):
            prologue(a, db)
            a.addi(5, 0, 11)
            a.addi(6, 0, 22)
            a.addi(7, 0, 33)
            body(a, db)
            # nothing below may run
            a.st("sw", 5, 0x1F8, 30)
            a.st("sw", 6, 0x1FC, 30)
            epilogue(a)
        progs.append((name, fn))

    illegal = ILLEGAL
    # an older store, load and ALU op complete before the trap, at every distance
    for d in range(0, 5):
        def body(a, db, d=d):
            a.st("sw", 5, 0x100, 30)
            a.ld("lw", 8, 0x100, 30)
            a.alu("add", 9, 8, 6)
            for _ in range(d):
                a.nop()
            a.st("sw", 9, 0x104, 30)
            a.emit(illegal)
            a.st("sw", 9, 0x108, 30)
            a.addi(5, 5, 1)
        mk(f"trap_older_effects_{d}", body)
    # a load-use stall just before the trapping instruction, and a load-use feeding it
    def body(a, db):
        a.ld("lw", 8, 0x100, 30)
        a.alu("add", 9, 8, 8)
        a.emit(illegal)
    mk("trap_after_loaduse", body)

    def body(a, db):
        a.addi(8, 30, 1)
        a.ld("lw", 9, 0, 8)                  # misaligned load whose address comes from the instruction before
        a.st("sw", 5, 0x100, 30)
    mk("trap_misaligned_load_fwd", body)

    def body(a, db):
        a.addi(8, 30, 2)
        a.st("sw", 5, 0, 8)                  # misaligned store: no write
        a.jal(0, "t_far1")
        a.emit(0)
        a.label("t_far1")
        a.st("sw", 5, 0x100, 30)
    mk("trap_misaligned_store_then_jal", body)

    def body(a, db):
        a.ld("lw", 8, 0x101, 30)             # a trap with a jal right behind it (the jal is in D while the trap is in X)
        a.jal(0, "t_far2")
        a.st("sw", 5, 0x100, 30)
        a.label("t_far2")
        a.st("sw", 6, 0x104, 30)
    mk("trap_with_younger_jal", body)

    def body(a, db):
        a.ld("lw", 8, 0x101, 30)
        a.br("beq", 0, 0, "t_far3")          # a taken branch behind the trap
        a.st("sw", 5, 0x100, 30)
        a.label("t_far3")
        a.st("sw", 6, 0x104, 30)
    mk("trap_with_younger_branch", body)

    # a trap on the target of every kind of control transfer
    for kind in ("beq", "bne", "jal", "jalr"):
        def body(a, db, kind=kind):
            t = a.newlabel()
            if kind == "jal":
                a.jal(1, t)
            elif kind == "jalr":
                ap = a.auipc_to(8, t)
                a.jalr_to(1, 8, ap, t)
            elif kind == "beq":
                a.br("beq", 5, 5, t)
            else:
                a.br("bne", 5, 6, t)
            a.st("sw", 5, 0x100, 30)
            a.emit(illegal)
            a.label(t)
            a.st("sw", 6, 0x104, 30)
            a.emit(0x00100073)               # ebreak on the target
            a.st("sw", 5, 0x108, 30)
        mk(f"trap_on_target_{kind}", body)

    # a taken branch with a misaligned target (trap) and one that is not taken (no trap, runs on to a later trap)
    # misaligned targets need a hand-made offset: beq +6, jal +6, jalr to base+2
    def bodyb(a, db):
        a.emit(_b(6, 5, 5, 0))               # beq x5,x5,+6
        a.st("sw", 5, 0x100, 30)
        a.st("sw", 6, 0x104, 30)
    mk("trap_branch_misaligned", bodyb)

    def bodyb(a, db):
        a.emit(_b(6, 6, 5, 0))               # not taken (x5 != x6)
        a.st("sw", 5, 0x100, 30)
        a.emit(_j(6, 1))                     # jal +6: traps
        a.st("sw", 6, 0x104, 30)
    mk("trap_jal_misaligned_after_not_taken", bodyb)

    def bodyb(a, db):
        a.addi(8, 30, 2)
        a.jalr(1, 8, 0)                      # jalr to an address with bit 1 set
        a.st("sw", 6, 0x104, 30)
    mk("trap_jalr_misaligned", bodyb)

    for name, word in (("ecall", 0x00000073), ("ebreak", 0x00100073), ("csr", 0x30571073), ("mul", _r(1, 6, 5, 0, 9)),
                       ("compressed", 0x00004501), ("fencei", 0x0000100F)):
        def body(a, db, word=word):
            a.st("sw", 5, 0x100, 30)
            a.alu("add", 9, 5, 6)
            a.emit(word)
            a.st("sw", 9, 0x104, 30)
        mk(f"trap_{name}", body)
    # trap while the memory side is busy: the store right before is in M, the load before that in W
    def body(a, db):
        a.ld("lw", 8, 0x100, 30)
        a.st("sw", 5, 0x104, 30)
        a.st("sw", 6, 0x108, 30)
        a.emit(0x00000073)
    mk("trap_behind_memory_ops", body)
    return progs


# --------------------------------------------------------------------------------------------- random programs
class RandGen:
    """Random legal RV32I with a dense mix of dependencies.

    x1..x27: random data registers (a hot subset makes the dependencies dense). x28: jalr target. x29: a base register
    that is re-derived from x30 or loaded as a pointer. x30: data base. x31: loop counter. The data area has 64 words:
    words 0..15 hold pointers (never stored to), words 16..63 are scratch and are stored to."""

    HOT = [1, 2, 3, 4, 5, 6]

    def __init__(self, seed, body, iters):
        self.rng = random.Random(seed)
        self.body = body
        self.iters = iters

    def reg(self, hot_p=0.75):
        r = self.rng
        if r.random() < hot_p:
            return r.choice(self.HOT)
        return r.randrange(1, 28)

    def rs(self, hot_p=0.75):
        # sometimes x0 as a source
        if self.rng.random() < 0.06:
            return 0
        return self.reg(hot_p)

    def build(self, a, db):
        r = self.rng
        prologue(a, db)
        for k in range(1, 28):
            a.li(k, r.randrange(1 << 32))
        self.ptr = []
        for k in range(16):
            self.ptr.append(0x40 + 4 * r.randrange(48))
            a.word_at(4 * k, db + self.ptr[k])                       # pointers into the scratch words
        for k in range(16, 64):
            a.word_at(4 * k, r.randrange(1 << 32))
        a.li(31, self.iters)
        top = a.label("loop_top")
        n = 0
        last_store = None
        while n < self.body:
            n += self.one(a, db, last_store)
        a.addi(31, 31, -1)
        a.br("beq", 31, 0, "loop_end")
        a.jal(0, "loop_top")
        a.label("loop_end")
        epilogue(a)

    def mem_addr(self, size):
        """(base register, offset) for an access of `size` bytes inside the scratch words 16..63."""
        r = self.rng
        off = 0x40 + r.randrange(48 * 4 // size) * size
        return off

    def one(self, a, db, last_store):
        r = self.rng
        x = r.random()
        if x < 0.28:                                                # reg-reg ALU
            op = r.choice(list(ALU_R))
            a.alu(op, self.reg(0.6), self.rs(), self.rs())
            return 1
        if x < 0.45:                                                # reg-imm ALU
            if r.random() < 0.3:
                op = r.choice(["slli", "srli", "srai"])
                a.shi(op, self.reg(0.6), self.rs(), r.randrange(32))
            else:
                op = r.choice(list(ALU_I))
                a.alui(op, self.reg(0.6), self.rs(), r.randrange(-2048, 2048))
            return 1
        if x < 0.49:
            if r.random() < 0.5:
                a.lui(self.reg(0.6), r.randrange(1 << 20))
            else:
                a.auipc(self.reg(0.6), r.randrange(1 << 20))
            return 1
        if x < 0.64:                                                # load
            op = r.choice(["lw", "lw", "lb", "lbu", "lh", "lhu"])
            size = {"lw": 4, "lb": 1, "lbu": 1, "lh": 2, "lhu": 2}[op]
            return self.memop(a, op, size)
        if x < 0.76:                                                # store
            op = r.choice(["sw", "sw", "sb", "sh"])
            size = {"sw": 4, "sb": 1, "sh": 2}[op]
            return self.memop(a, op, size)
        if x < 0.79:                                                # pointer load, then use as a base
            slot = r.randrange(16)
            a.ld("lw", 29, 4 * slot, 30)
            m = 0
            for _ in range(r.randrange(0, 3)):
                a.alu("add", self.reg(), self.rs(), self.rs())
                m += 1
            op = r.choice(["lw", "sw", "lbu", "sb", "lh", "sh", "lb", "lhu"])
            size = {"lw": 4, "sw": 4, "lbu": 1, "sb": 1, "lh": 2, "sh": 2, "lb": 1, "lhu": 2}[op]
            tgt = self.ptr[slot]                                    # words 0..15 are never stored to, so this is exact
            lo, hi = 0x40 - tgt, 0x100 - size - tgt
            off = r.randrange(-(-lo // size), hi // size + 1) * size
            if op[0] == "l":
                a.ld(op, self.reg(0.6), off, 29)
            else:
                a.st(op, self.rs(), off, 29)
            return 2 + m
        if x < 0.90:                                                # forward branch over 1..4 legal instructions
            op = r.choice(list(BR))
            skip = r.randrange(1, 5)
            lab = a.newlabel()
            a.br(op, self.rs(), self.rs(), lab)
            m = 0
            for _ in range(skip):
                m += self.simple(a)
            a.label(lab)
            return 1 + m
        if x < 0.93:                                                # always-taken branch with poison behind it
            op = r.choice(["beq", "bge", "bgeu"])
            lab = a.newlabel()
            reg = self.rs()
            a.br(op, reg, reg, lab)
            for _ in range(r.randrange(1, 5)):
                a.emit(r.choice([ILLEGAL, 0x00000073, 0xFFFFFFFF, _s(0, 1, 30, 2), _i(0x101, 30, 2, 5, 3)]))
            a.label(lab)
            return 1
        if x < 0.96:                                                # jal forward with poison
            lab = a.newlabel()
            a.jal(r.choice([0, 0, 1, 7, 8]), lab)
            for _ in range(r.randrange(0, 4)):
                a.emit(r.choice([ILLEGAL, 0x00000073, _s(0, 1, 30, 2)]))
            a.label(lab)
            return 1
        if x < 0.985:                                               # jalr forward through x28 (auipc + jalr [+ filler])
            lab = a.newlabel()
            ap = a.auipc_to(28, lab)
            m = 0
            for _ in range(r.randrange(0, 3)):
                m += self.simple(a, avoid=(28,))
            a.jalr_to(r.choice([0, 1, 9, 10]), 28, ap, lab)
            for _ in range(r.randrange(0, 3)):
                a.emit(r.choice([ILLEGAL, _s(0, 1, 30, 2)]))
            a.label(lab)
            return 2 + m
        a.fence()
        return 1

    def simple(self, a, avoid=()):
        r = self.rng
        for _ in range(8):
            rd = self.reg(0.6)
            if rd not in avoid:
                break
        if r.random() < 0.5:
            a.alu(r.choice(list(ALU_R)), rd, self.rs(), self.rs())
        elif r.random() < 0.5:
            a.alui(r.choice(list(ALU_I)), rd, self.rs(), r.randrange(-2048, 2048))
        else:
            op = r.choice(["lw", "lbu", "lh"])
            size = {"lw": 4, "lbu": 1, "lh": 2}[op]
            a.ld(op, rd, self.mem_addr(size), 30)
        return 1

    def memop(self, a, op, size):
        """A load or store through x30 or through x29, derived right before from x30."""
        r = self.rng
        base_choice = r.random()
        extra = 0
        if base_choice < 0.35:
            k = 0x40 + 4 * r.randrange(24)
            a.addi(29, 30, k)
            for _ in range(r.choice([0, 0, 1, 2])):
                a.alu("add", self.reg(), self.rs(), self.rs())
                extra += 1
            lo = -(k - 0x40)
            hi = 0x100 - k - size
            off = r.randrange(lo // size, hi // size + 1) * size
            base = 29
            extra += 1
        else:
            off = self.mem_addr(size)
            base = 30
        if op[0] == "l":
            a.ld(op, self.reg(0.6), off, base)
        else:
            a.st(op, self.rs(), off, base)
            if r.random() < 0.4:                                    # load straight back from the same place
                lop = r.choice(["lw", "lbu", "lh", "lb", "lhu"])
                lsz = {"lw": 4, "lbu": 1, "lh": 2, "lb": 1, "lhu": 2}[lop]
                lo = off - off % 4 + (lsz * (r.randrange(4 // lsz)))
                a.ld(lop, self.reg(0.6), lo, base)
                extra += 1
        return 1 + extra


# --------------------------------------------------------------------------------------------- main
def write_hex(path, img):
    with open(path, "w") as f:
        for w in img:
            f.write(f"{w & M32:08x}\n")


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(here, "..", "hex")
    os.makedirs(out, exist_ok=True)
    for f in os.listdir(out):
        if f in ("tests_pipe.txt",) or f.startswith(("fwd_", "lu_", "bc_", "wp_", "x0_", "trap_", "rnd_")):
            os.remove(os.path.join(out, f))
    lines = []

    def add(name, fn, kind, sweep=0, min_db=0x100):
        img, _ = build(fn, min_db)
        write_hex(os.path.join(out, f"{name}.hex"), img)
        lines.append(f"{name} {kind} {sweep}")
        return len(img)

    add("fwd_core", fwd_matrix(True), "dir", 1)
    add("fwd_full", fwd_matrix(False), "dir", 0)
    add("lu_branch", loaduse_branch, "dir", 1)
    add("bc_chain", branch_chain, "dir", 1)
    add("wp_poison", wrongpath, "dir", 0)
    add("x0_misc", x0_misc, "dir", 1)
    for name, fn in trap_programs():
        add(name, fn, "trap", 0)
    # random: 12 programs, a body of ~1200 instructions, looped
    for seed in range(12):
        gen = RandGen(7000 + seed, 1200, 16 + seed % 5)
        add(f"rnd_{seed:02d}", gen.build, "rand", 0)
    with open(os.path.join(out, "tests_pipe.txt"), "w") as f:
        f.write("\n".join(lines) + "\n")
    print(f"wrote {len(lines)} programs to {out}")


if __name__ == "__main__":
    main()
