"""Test-vector generator of the moe_unit example: writes the tape files that tb/moe_unit_bench.vh runs.

    uv run python chip/examples/moe_unit/model/gen_vectors.py gen   [--out DIR]    # write data/tape_*.hex
    uv run python chip/examples/moe_unit/model/gen_vectors.py check [--out DIR]    # fail if the files differ
    uv run python chip/examples/moe_unit/model/gen_vectors.py stats                # lines, estimated cycles
    uv run python chip/examples/moe_unit/model/gen_vectors.py explain NAME LINE    # what a tape line belongs to

Every expected value comes from the golden operations of chip/examples/moe_tile/model/moe_ops.py (docs/moe-tile.md 3.3
and 3.4); the generator keeps a model of the vector registers, the accumulator and the weight memory, so an expected
result is always "what the golden operation gives on the state the unit has at that point". The generator is
deterministic: the numbers come from the splitmix64 streams of moe_rng, one per tape.

Tape format (one tape = one file, one entry per line, 40 hex digits = 160 bits, read with $readmemh):

    [159:152] kind   [151:128] header   [127:0] data

    kind 0 END      end of the tape
         1 WMEM     weight memory: header[9:0] word address, header[13:10] count-1 (1..16 bytes); data byte i is the
                    word at address + i (mod 1024)
         2 VWR      write a whole vector register through the vector port: header[2:0] register, data byte i = element i
         3 CMD      issue a command (fields below), then go on with the next entry; a following CMD is presented at
                    once, so it is taken in the first cycle the unit is not busy (back to back)
         4 CHKV     wait until not busy, read header[7:4]+1 bytes of register header[2:0] and compare with data
         5 CHKACC   wait until not busy, compare acc with the signed 24-bit data[23:0]
         6 IDLE     header[15:0] cycles with no command
         7 QEND     end of the quick subset (+quick=1 stops here)
    CMD data: [2:0] op, [5:3] a, [8:6] b, [11:9] d, [15:12] n, [20:16] sh, [30:21] imm, [32:31] prec, [33] g, [34] keep,
         [43:35] busy cycles to check (0: none), [44] hostile (while busy the bench drives random commands and vector
         writes), [45] reject (present the command for one cycle only; busy must stay low), [46] wr_same (a vector
         write in the cycle the command is taken: [49:47] register, [53:50] element, [61:54] byte), [70:62] reset
         after that many busy cycles (0: none)
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
TILE_MODEL = HERE.parents[1] / "moe_tile" / "model"
if str(TILE_MODEL) not in sys.path:
    sys.path.insert(0, str(TILE_MODEL))

import moe_ops as ops  # noqa: E402
from moe_rng import Rng  # noqa: E402

DATA = HERE.parent / "data"
SEED = 7
NREG = 4                               # registers the tapes use (the NV = 4 default; the NV = 8 bench shifts them up)
WM = 1024

END, WMEM, VWR, CMD, CHKV, CHKACC, IDLE, QEND = range(8)
OP_MATVEC, OP_DOT, OP_SCALE, OP_VADD, OP_LUT = range(5)
PREC = {2: 0, 4: 1, 8: 2}
TAPES = ("matvec", "dot", "scale", "vadd", "lut", "seq")


def s8(v):
    return v - 256 if v > 127 else v


def u8(v):
    return v & 255


class WrapMem:
    """The weight memory as the unit addresses it: 10-bit word addresses, so an address past 1023 wraps."""

    def __init__(self, words):
        self.words = words

    def __getitem__(self, i):
        return self.words[i % WM]


class Gen:
    """One tape and the model of the unit state behind it."""

    def __init__(self, name):
        self.name = name
        self.rng = Rng(SEED, "moe_unit", name)
        self.lines = []
        self.desc = []
        self.label = ""
        self.regs = [[None] * 16 for _ in range(NREG)]     # unsigned bytes, None = unknown
        self.acc = 0                       # None = unknown
        self.wmem = [0] * WM
        self.cycles = 0                    # estimated total cycles of the commands and the vector transfers
        self.cases = 0

    # ---- entry encoding
    def emit(self, kind, header=0, data=0, text=""):
        assert 0 <= kind < 256 and 0 <= header < (1 << 24) and 0 <= data < (1 << 128)
        self.lines.append(f"{(kind << 152) | (header << 128) | data:040x}")
        self.desc.append(f"{self.label}: {text}" if text else self.label)

    def case(self, label):
        self.label = label
        self.cases += 1

    @staticmethod
    def pack_bytes(vals):
        return sum(u8(v) << (8 * i) for i, v in enumerate(vals))

    # ---- weight memory
    def load_words(self, base, words):
        for k, w in enumerate(words):
            self.wmem[(base + k) % WM] = w
        for i in range(0, len(words), 16):
            chunk = words[i:i + 16]
            self.emit(WMEM, ((len(chunk) - 1) << 10) | ((base + i) % WM), self.pack_bytes(chunk), f"weights @{base + i}")

    # ---- vector registers
    def vwr(self, r, vec):
        assert len(vec) == 16
        self.regs[r] = [u8(v) for v in vec]
        self.emit(VWR, r, self.pack_bytes(vec), f"load r{r}")
        self.cycles += 17

    def chk(self, r, n=16):
        assert self.regs[r] is not None and None not in self.regs[r][:n], f"r{r} is unknown"
        self.emit(CHKV, r | ((n - 1) << 4), self.pack_bytes(self.regs[r][:n]), f"check r{r}[0:{n}]")
        self.cycles += n

    def chkacc(self):
        assert self.acc is not None
        self.emit(CHKACC, 0, self.acc & 0xFFFFFF, f"check acc = {self.acc}")

    def idle(self, n):
        self.emit(IDLE, n, 0, f"idle {n}")
        self.cycles += n

    def quick_end(self):
        self.emit(QEND, 0, 0, "quick subset ends")

    def sentinel(self, r, tag):
        """Fill register r with bytes the operation must not touch (or must overwrite)."""
        self.vwr(r, [(self.rng.below(256) - 128) for _ in range(16)])

    def vals(self, r, n=16):
        """Register r as signed values; an unknown byte stays None (the golden function then fails if it uses it)."""
        return [None if v is None else s8(v) for v in self.regs[r][:n]]

    # ---- commands
    def cmd(self, op, cycles, a=0, b=0, d=0, n=0, sh=0, imm=0, prec=0, g=0, keep=0, hostile=0, reject=0,
            wr=None, rst_after=0, text=""):
        data = (op | a << 3 | b << 6 | d << 9 | n << 12 | sh << 16 | (imm & 0x3FF) << 21 | prec << 31 | g << 33
                | keep << 34 | cycles << 35 | hostile << 44 | reject << 45)
        if wr is not None:
            r, i, v = wr
            data |= 1 << 46 | r << 47 | i << 50 | u8(v) << 54
        data |= rst_after << 62
        assert 0 <= rst_after < 512
        self.emit(CMD, 0, data, text)
        self.cycles += cycles + 1

    def matvec(self, R, G, b, base, sh, a, d, **kw):
        """MATVEC R rows, G groups, b bits from the weight memory (already loaded), register a to d (d != a)."""
        assert a != d and 1 <= R <= 16 and G in (1, 2) and b in PREC
        res = ops.matvec_planes(WrapMem(self.wmem), base, R, G, b, sh, self.vals(a))
        cycles = R * G * b + 1
        self.cmd(OP_MATVEC, cycles, a=a, d=d, n=R - 1, sh=sh, imm=base, prec=PREC[b], g=G - 1,
                 text=f"MATVEC R={R} G={G} b={b} base={base} sh={sh} r{a}->r{d}", **kw)
        self.after(d, res, kw, clobbers_acc=True)

    def dot(self, a, b, length, keep, **kw):
        res = ops.dot(self.vals(a), self.vals(b), length, self.acc if keep else 0, bool(keep))
        self.cmd(OP_DOT, length, a=a, b=b, n=length - 1, keep=keep, text=f"DOT len={length} keep={keep} r{a}.r{b}", **kw)
        self.acc = 0 if kw.get("rst_after") else res

    def scale(self, a, d, length, s, sh, **kw):
        res = ops.scale(self.vals(a), s, sh, length)
        self.cmd(OP_SCALE, length + 1, a=a, d=d, n=length - 1, sh=sh, imm=s,
                 text=f"SCALE len={length} s={s} sh={sh} r{a}->r{d}", **kw)
        self.after(d, res, kw, clobbers_acc=True)

    def vadd(self, a, b, d, length, **kw):
        res = ops.vadd(self.vals(a), self.vals(b), length)
        self.cmd(OP_VADD, length, a=a, b=b, d=d, n=length - 1, text=f"VADD len={length} r{a}+r{b}->r{d}", **kw)
        self.after(d, res, kw)

    def lut(self, sel, a, d, length, hw_sel=None, **kw):
        """`hw_sel` sends another sel code than the golden one (sel 3 is reserved and reads the RSQ table)."""
        res = ops.lut(sel, self.vals(a), length)
        code = sel if hw_sel is None else hw_sel
        self.cmd(OP_LUT, length, a=a, d=d, n=length - 1, imm=code, text=f"LUT sel={code} len={length} r{a}->r{d}", **kw)
        self.after(d, res, kw)

    def after(self, d, res, kw, clobbers_acc=False):
        """State after an operation: the first len bytes of the destination are the results, the rest as it was. A
        reset in the middle leaves the destination unknown and ACC at 0; MATVEC and SCALE otherwise leave ACC unknown."""
        if kw.get("rst_after"):
            self.regs[d] = [None] * 16
            self.acc = 0
            return
        self.regs[d] = [u8(v) for v in res] + self.regs[d][len(res):]
        if clobbers_acc:
            self.acc = None


# ---- value helpers -------------------------------------------------------------------------------------------------
def wmat(rng, R, C, b, kind):
    lo, hi = ops.wrange(b)
    out = []
    for r in range(R):
        row = []
        for c in range(C):
            if kind == "rand":
                v = lo + rng.below(hi - lo + 1)
            elif kind == "gauss":
                v = min(hi, max(lo, rng.normal(19 - b)))
            elif kind == "min":
                v = lo
            elif kind == "max":
                v = hi
            elif kind == "zero":
                v = 0
            elif kind == "alt":
                v = lo if (r + c) % 2 == 0 else hi
            elif kind == "m1":
                v = -1
            else:
                raise ValueError(kind)
            row.append(v)
        out.append(row)
    return out


def xvec(rng, kind, n=16):
    if kind == "rand":
        return [rng.below(256) - 128 for _ in range(n)]
    if kind == "gauss":
        return [min(127, max(-128, 24 + rng.normal(11))) for _ in range(n)]
    if kind == "min":
        return [-128] * n
    if kind == "max":
        return [127] * n
    if kind == "zero":
        return [0] * n
    if kind == "alt":
        return [-128 if i % 2 == 0 else 127 for i in range(n)]
    if kind == "m1":
        return [-1] * n
    raise ValueError(kind)


def fit_shift(W, x):
    """Smallest shift with no saturated output (what the golden calibration does for an expert)."""
    accs = [sum(w * a for w, a in zip(row, x)) for row in W]
    for sh in range(32):
        if all(-128 <= ops.rs(v, sh) <= 127 for v in accs):
            return sh
    return 31


# ---- tape: MATVEC --------------------------------------------------------------------------------------------------
def matvec_case(g, R, G, b, W, x, sh, base, a=0, d=1, label="", **kw):
    g.case(label or f"matvec R={R} G={G} b={b}")
    words = ops.pack_matrix(W, R, G, b)
    assert ops.unpack_matrix(words, R, G, b) == W
    g.load_words(base, words)
    xs = list(x) + [g.rng.below(256) - 128 for _ in range(16 - len(x))]    # the unused half is noise
    g.vwr(a, xs)
    g.sentinel(d, "dst")
    g.matvec(R, G, b, base, sh, a, d, **kw)
    g.chk(d)


def target_row(T, b, a0):
    """Eight weights whose dot product with x = [a0] * 7 + [1] is exactly T, or None: a0 * S + w7 = T with S spread
    over seven weights."""
    lo, hi = ops.wrange(b)
    w7 = T % a0
    if w7 > hi:
        w7 -= a0
    if not lo <= w7 <= hi:
        return None
    S = (T - w7) // a0
    if not 7 * lo <= S <= 7 * hi:
        return None
    q, rem = divmod(S, 7)
    return [q + 1 if i < rem else q for i in range(7)] + [w7]


def tape_matvec():
    g = Gen("matvec")
    rng = g.rng
    # quick subset: the real shapes of the tile and a few extremes
    bases = (0, 1, 130, 258, 517, 700)
    for b in (2, 4, 8):
        for R, G in ((8, 2), (16, 1)):
            W = wmat(rng, R, 8 * G, b, "gauss")
            x = xvec(rng, "gauss")
            matvec_case(g, R, G, b, W, x, fit_shift(W, x), bases[(b + R) % len(bases)], a=0, d=1, label=f"real shape b={b}")
    for b in (2, 8):
        W = wmat(rng, 16, 16, b, "min")
        for sh in (0, 11, 12):
            matvec_case(g, 16, 2, b, W, xvec(rng, "min"), sh, 0, a=2, d=3, label=f"all min b={b}")
    g.quick_end()

    # exact halves and saturation edges: x = [a0] * 7 + [1] and each row's weights make the accumulator an exact target
    for b in (8, 4, 2):
        for sh in range(0, 14):
            h = (1 << (sh - 1)) if sh else 0
            cands = []
            for v in (-130, -129, -128, -127, -3, -2, -1, 0, 1, 2, 3, 126, 127, 128, 129):
                for e in (h - 1, h, h + 1, -h - 1, -h, 0, 1, -1):
                    cands.append(v * (1 << sh) + e)
            for a0 in (127, 100, 64, 37, 16, 8, 3):
                rows = []
                for T in cands:
                    w = target_row(T, b, a0)
                    if w and w not in rows and not any(target_row(T, b, a1) for a1 in (127, 100, 64, 37, 16, 8, 3)[:(127, 100, 64, 37, 16, 8, 3).index(a0)]):
                        rows.append(w)
                for k in range(0, len(rows), 16):
                    chunk = rows[k:k + 16]
                    matvec_case(g, len(chunk), 1, b, chunk, [a0] * 7 + [1], sh, (13 * sh + 7 * k + a0) % WM, a=1, d=2,
                                label=f"rounding/saturation edges b={b} sh={sh} a0={a0}")

    # shapes x weight kinds x activation kinds x shifts
    shapes = [(8, 2), (16, 1), (1, 1), (1, 2), (2, 2), (3, 1), (5, 2), (7, 1), (16, 2), (9, 2), (12, 1), (4, 2), (2, 1)]
    kinds = [("rand", "rand"), ("min", "min"), ("max", "max"), ("min", "max"), ("zero", "rand"), ("alt", "alt"),
             ("rand", "zero"), ("m1", "min")]
    shifts = [0, 1, 2, 5, 8, 9, 11, 12, 15, 18, 23, 24, 31]
    n = 0
    for b in (2, 4, 8):
        for R, G in shapes:
            for wk, xk in kinds:
                W = wmat(rng, R, 8 * G, b, wk)
                x = xvec(rng, xk)
                if wk == xk == "rand" or wk == "zero" or xk == "zero":
                    sh = fit_shift(W, x) if n % 2 == 0 else shifts[n % len(shifts)]
                else:
                    sh = shifts[n % len(shifts)]
                base = (rng.below(WM) if n % 5 == 0 else (n * 37) % 700)
                a, d = n % 4, (n + 1 + n // 4) % 4
                if a == d:
                    d = (d + 1) % 4
                matvec_case(g, R, G, b, W, x, sh, base, a=a, d=d, label=f"shape {R}x{G} b={b} W={wk} x={xk}")
                n += 1
    # the 10-bit word address wraps
    for b in (8, 4):
        W = wmat(rng, 8, 16, b, "rand")
        x = xvec(rng, "rand")
        matvec_case(g, 8, 2, b, W, x, fit_shift(W, x), 1000, a=0, d=3, label=f"address wraps b={b}")
    # extreme sweeps: every shift 0..31 on the largest accumulators
    for b in (8, 4, 2):
        Wm = wmat(rng, 4, 16, b, "min")
        for xk in ("min", "max"):
            for sh in (3, 6, 10, 13, 14, 16, 17, 19, 20, 21, 22, 23, 25, 26, 27, 28, 29, 30):
                matvec_case(g, 4, 2, b, Wm, xvec(rng, xk), sh, 100, a=3, d=0, label=f"extreme sweep b={b} x={xk} sh={sh}")
    return g


# ---- tape: DOT -----------------------------------------------------------------------------------------------------
def tape_dot():
    g = Gen("dot")
    rng = g.rng
    # quick subset
    g.case("dot basics")
    g.vwr(0, xvec(rng, "rand"))
    g.vwr(1, xvec(rng, "rand"))
    for length in (1, 16):
        g.dot(0, 1, length, 0)
        g.chkacc()
    g.dot(0, 0, 16, 0)
    g.chkacc()
    g.case("extremes")
    g.vwr(2, xvec(rng, "min"))
    g.vwr(3, xvec(rng, "max"))
    g.dot(2, 2, 16, 0)
    g.chkacc()
    g.dot(2, 3, 16, 0)
    g.chkacc()
    g.quick_end()

    pairs = [("min", "min"), ("min", "max"), ("max", "max"), ("rand", "rand"), ("alt", "alt"), ("m1", "min"),
             ("zero", "rand"), ("rand", "rand")]
    for xa, xb in pairs:
        g.case(f"dot {xa} . {xb}")
        g.vwr(0, xvec(rng, xa))
        g.vwr(1, xvec(rng, xb))
        for length in range(1, 17):
            g.dot(0, 1, length, 0)
            g.chkacc()
    # registers keep their values, any pair of registers
    g.case("dot register pairs")
    for r in range(NREG):
        g.vwr(r, xvec(rng, "rand"))
    for a in range(NREG):
        for b in range(NREG):
            g.dot(a, b, 1 + (a * 5 + b * 3) % 16, 0)
            g.chkacc()
    for r in range(NREG):
        g.chk(r)
    # keep chains up to 256 elements
    for kind in ("min", "rand", "alt", "max"):
        g.case(f"keep chain {kind}")
        g.vwr(0, xvec(rng, kind))
        g.vwr(1, xvec(rng, kind))
        for i in range(16):
            g.dot(0, 1, 16, 0 if i == 0 else 1)
            g.chkacc()
    g.case("keep chains of random lengths")
    for chain in range(12):
        g.vwr(2, xvec(rng, "rand"))
        g.vwr(3, xvec(rng, "rand"))
        k = 1 + rng.below(8)
        for i in range(k):
            g.dot(2, 3, 1 + rng.below(16), 0 if i == 0 else 1)
        g.chkacc()
    # a keep that follows a plain DOT of another case, and keep = 0 clears
    g.case("keep after plain DOT, then clear")
    g.vwr(0, xvec(rng, "rand"))
    g.vwr(1, xvec(rng, "rand"))
    g.dot(0, 1, 16, 0)
    g.dot(0, 0, 3, 1)
    g.chkacc()
    g.dot(1, 1, 16, 0)
    g.chkacc()
    # VADD and LUT leave the accumulator alone
    g.case("acc survives VADD and LUT")
    g.vwr(0, xvec(rng, "rand"))
    g.vwr(1, xvec(rng, "rand"))
    g.dot(0, 1, 16, 0)
    g.vadd(0, 1, 2, 16)
    g.lut(0, 0, 3, 16)
    g.dot(0, 1, 5, 1)
    g.chkacc()
    g.chk(2)
    g.chk(3)
    # the accumulator is cleared by reset
    g.case("acc after reset")
    g.dot(0, 1, 16, 0)
    g.dot(0, 1, 16, 1, rst_after=3)
    g.chkacc()
    return g


# ---- tape: SCALE ---------------------------------------------------------------------------------------------------
def tape_scale():
    g = Gen("scale")
    rng = g.rng
    ss = (-512, -1, 0, 1, 255, 256, 511, -256, 3, -3, 100, -100)
    shs = (0, 1, 3, 8, 9, 10, 12, 17, 18, 23, 24, 31)
    g.case("scale basics")
    g.vwr(0, xvec(rng, "rand"))
    g.sentinel(1, "dst")
    g.scale(0, 1, 16, 255, 8)
    g.chk(1)
    g.scale(0, 0, 7, 256, 8)
    g.chk(0)
    g.quick_end()
    n = 0
    for kind in ("rand", "min", "max", "alt"):
        g.case(f"scale s x sh, x={kind}")
        g.vwr(0, xvec(rng, kind))
        for s in ss:
            for sh in shs:
                length = 16 if (n % 3 == 0) else 1 + rng.below(16)
                d = 1 + n % 3
                if n % 7 == 0:
                    d = 0
                if d != 0:
                    g.sentinel(d, "dst")
                g.scale(0, d, length, s, sh)
                g.chk(d)
                if d == 0:
                    g.vwr(0, xvec(rng, kind))
                n += 1
    g.case("scale sweep of s at the rounding edge")
    g.vwr(2, [-128, -127, -65, -64, -3, -2, -1, 0, 1, 2, 3, 63, 64, 126, 127, -128])
    for s in range(-512, 512, 37):
        for sh in (1, 2, 7):
            g.scale(2, 3, 16, s, sh)
            g.chk(3)
    for s in (-512, 511):
        for sh in range(0, 20):
            g.scale(2, 3, 16, s, sh)
            g.chk(3)
    return g


# ---- tape: VADD ----------------------------------------------------------------------------------------------------
def tape_vadd():
    g = Gen("vadd")
    rng = g.rng
    edge = [-128, -127, -65, -64, -1, 0, 1, 63, 64, 126, 127]
    g.case("vadd saturation")
    g.vwr(0, [127, 127, -128, -128, 127, -128, 100, -100, 64, 64, -65, -65, 0, 1, -1, 126])
    g.vwr(1, [127, 1, -128, -1, -128, 127, 28, -29, 64, 63, -64, -63, 0, 1, -1, 2])
    g.sentinel(2, "dst")
    g.vadd(0, 1, 2, 16)
    g.chk(2)
    g.quick_end()
    pairs = [(x, y) for x in edge for y in edge]
    for k in range(0, len(pairs), 16):
        chunk = pairs[k:k + 16]
        chunk += [chunk[0]] * (16 - len(chunk))
        g.case(f"vadd edge grid {k}")
        g.vwr(0, [p[0] for p in chunk])
        g.vwr(1, [p[1] for p in chunk])
        g.sentinel(2, "dst")
        g.vadd(0, 1, 2, 16)
        g.chk(2)
    for length in range(1, 17):
        g.case(f"vadd len {length}")
        g.vwr(0, xvec(rng, "rand"))
        g.vwr(1, xvec(rng, "rand"))
        g.sentinel(3, "dst")
        g.vadd(0, 1, 3, length)
        g.chk(3)
    for a, b, d in ((0, 1, 0), (0, 1, 1), (2, 2, 2), (3, 3, 0), (1, 0, 3), (2, 3, 1), (0, 0, 1), (3, 2, 2)):
        for length in (16, 5):
            g.case(f"vadd r{a}+r{b}->r{d}")
            g.vwr(a, xvec(rng, "rand"))
            g.vwr(b, xvec(rng, "rand"))
            if d not in (a, b):
                g.sentinel(d, "dst")
            g.vadd(a, b, d, length)
            g.chk(d)
    for _ in range(12):
        g.case("vadd random large")
        g.vwr(0, xvec(rng, "gauss"))
        g.vwr(1, xvec(rng, "gauss"))
        g.vadd(0, 1, 2, 16)
        g.chk(2)
    return g


# ---- tape: LUT -----------------------------------------------------------------------------------------------------
def tape_lut():
    g = Gen("lut")
    rng = g.rng
    g.case("lut quick")
    g.vwr(0, list(range(-128, -112)))
    g.sentinel(1, "dst")
    g.lut(0, 0, 1, 16)
    g.chk(1)
    g.quick_end()
    for sel in (0, 1):
        for k in range(16):
            g.case(f"lut sel={sel} inputs {16 * k - 128}..")
            g.vwr(0, [16 * k - 128 + i for i in range(16)])
            g.sentinel(1, "dst")
            g.lut(sel, 0, 1, 16)
            g.chk(1)
    for k in range(4):
        g.case(f"lut rsq inputs {16 * k}..")
        g.vwr(0, [16 * k + i for i in range(16)])
        g.sentinel(1, "dst")
        g.lut(2, 0, 1, 16)
        g.chk(1)
    g.case("lut sel 3 is the RSQ table")
    g.vwr(0, [rng.below(64) for _ in range(16)])
    g.sentinel(1, "dst")
    g.lut(2, 0, 1, 16, hw_sel=3)
    g.chk(1)
    for sel in (0, 1, 2):
        for length in (1, 2, 7, 15):
            g.case(f"lut sel={sel} len={length}")
            vec = [rng.below(64) for _ in range(16)] if sel == 2 else xvec(rng, "rand")
            g.vwr(2, vec)
            g.sentinel(3, "dst")
            g.lut(sel, 2, 3, length)
            g.chk(3)
        g.case(f"lut sel={sel} in place")
        g.vwr(1, [rng.below(64) for _ in range(16)] if sel == 2 else xvec(rng, "rand"))
        g.lut(sel, 1, 1, 16)
        g.chk(1)
    return g


# ---- tape: sequences -----------------------------------------------------------------------------------------------
def tape_seq():
    g = Gen("seq")
    rng = g.rng

    # an expert forward pass as the tile runs it: MATVEC W1, LUT silu in place, MATVEC W2; commands back to back
    for b, rec in ((8, 0), (4, 300), (2, 900), (4, 0), (8, 600), (2, 0)):
        g.case(f"expert forward b={b} record @{rec}")
        W1 = wmat(rng, 8, 16, b, "gauss")
        W2 = wmat(rng, 16, 8, b, "gauss")
        x = xvec(rng, "gauss")
        sh1 = fit_shift(W1, x)
        h = ops.matvec_direct(W1, sh1, x)
        s = ops.lut(0, h)
        sh2 = fit_shift(W2, s)
        words = ops.pack_expert(W1, W2, sh1, sh2, b)
        g.load_words(rec, words)
        g.vwr(0, x)
        g.sentinel(1, "h")
        g.sentinel(2, "y")
        g.matvec(8, 2, b, rec + 2, sh1, 0, 1)
        g.lut(0, 1, 1, 8)
        g.matvec(16, 1, b, rec + 2 + 16 * b, sh2, 1, 2)
        g.chk(1, 8)
        g.chk(2)
        _, _, y = ops.expert_forward(words, b, x)
        assert [s8(v) for v in g.regs[2]] == y

    # the normalization of 4.2 and the gate of 4.2 step 10, with the outside reading ACC in between
    for _ in range(4):
        g.case("rmsnorm and gate")
        x = xvec(rng, "gauss")
        g.vwr(0, x)
        g.dot(0, 0, 16, 0)
        g.chkacc()
        _, ss, p = ops.rmsnorm(x)
        g.vwr(1, [p["m6"]] + [0] * 15)
        g.lut(2, 1, 2, 1)
        g.chk(2, 1)
        g.scale(0, 3, 16, p["r"], 3 + p["q"])
        g.chk(3)
        ga, gb = ops.gate(rng.below(40))
        g.vwr(0, xvec(rng, "gauss"))
        g.vwr(1, xvec(rng, "gauss"))
        g.scale(0, 2, 16, ga, 8)
        g.scale(1, 3, 16, gb, 8)
        g.vadd(2, 3, 2, 16)
        g.vadd(3, 2, 3, 16)
        g.chk(2)
        g.chk(3)
    g.quick_end()

    # random programs of back-to-back commands over four registers and four weight images
    for prog in range(8):
        g.case(f"random program {prog}")
        images = []
        for i, base in enumerate((0, 260, 520, 780)):
            b = (2, 4, 8)[rng.below(3)]
            R, G = ((8, 2), (16, 1), (4, 2), (5, 1), (16, 2))[rng.below(5)]
            if R * G * b > 256:
                R = 8
            W = wmat(rng, R, 8 * G, b, "gauss" if i % 2 else "rand")
            g.load_words(base, ops.pack_matrix(W, R, G, b))
            images.append((R, G, b, base))
        for r in range(NREG):
            g.vwr(r, xvec(rng, "gauss"))
        for _ in range(60):
            k = rng.below(5)
            a, d, bb = rng.below(NREG), rng.below(NREG), rng.below(NREG)
            length = 1 + rng.below(16)
            if k == 0:
                R, G, b, base = images[rng.below(4)]
                if a == d:
                    d = (d + 1) % NREG
                g.matvec(R, G, b, base, rng.below(24), a, d)
            elif k == 1:
                keep = 1 if (g.acc is not None and rng.below(2)) else 0
                g.dot(a, bb, length, keep)
            elif k == 2:
                g.scale(a, d, length, rng.below(1024) - 512, rng.below(14))
            elif k == 3:
                g.vadd(a, bb, d, length)
            else:
                g.lut(rng.below(2), a, d, length)
        for r in range(NREG):
            g.chk(r)

    # idle cycles between commands
    g.case("commands with idle gaps")
    for r in range(NREG):
        g.vwr(r, xvec(rng, "rand"))
    for i in range(10):
        g.vadd(i % 4, (i + 1) % 4, (i + 2) % 4, 16)
        g.idle(i % 4)
        g.scale((i + 2) % 4, i % 4, 16, 77 - 20 * i, 6)
    for r in range(NREG):
        g.chk(r)

    # a vector write in the very cycle a command is taken
    g.case("write in the accept cycle")
    for r in range(NREG):
        g.vwr(r, xvec(rng, "rand"))
    for i in range(6):
        v = rng.below(256) - 128
        # the byte written in that cycle is operand data of the command
        g.regs[0][15] = u8(v)
        g.vadd(0, 1, 2, 16, wr=(0, 15, v))
        g.chk(2)
        g.regs[1][15] = u8(-v)
        g.dot(0, 1, 16, 0, wr=(1, 15, -v))
        g.chkacc()

    # commands the unit must not take while busy: random commands and vector writes during the operation
    g.case("hostile bus while busy")
    for op in range(5):
        for r in range(NREG):
            g.vwr(r, xvec(rng, "gauss"))
        if op == 0:
            g.load_words(0, ops.pack_matrix(wmat(rng, 8, 16, 4, "rand"), 8, 2, 4))
            g.matvec(8, 2, 4, 0, 7, 0, 3, hostile=1)
        elif op == 1:
            g.dot(0, 1, 16, 0, hostile=1)
            g.chkacc()
            g.dot(1, 2, 16, 1, hostile=1)
            g.chkacc()
        elif op == 2:
            g.scale(0, 3, 16, 200, 7, hostile=1)
        elif op == 3:
            g.vadd(0, 1, 3, 16, hostile=1)
        else:
            g.lut(0, 0, 3, 16, hostile=1)
        for r in range(NREG):
            g.chk(r)

    # reserved op codes are never taken
    g.case("reserved op codes")
    for r in range(NREG):
        g.vwr(r, xvec(rng, "rand"))
    for op in (5, 6, 7):
        g.emit(CMD, 0, op | 1 << 3 | 2 << 6 | 3 << 9 | 15 << 12 | 1 << 45, f"reserved op {op}, rejected")
        g.cycles += 6
        g.vadd(0, 1, 2, 4)
    for r in range(NREG):
        g.chk(r)

    # reset in the middle of an operation, then the unit works again
    g.case("reset in the middle of an operation")
    g.load_words(0, ops.pack_matrix(wmat(rng, 16, 16, 8, "rand"), 16, 2, 8))
    for k, op in enumerate(("mv", "mv", "mv", "scale", "dot", "vadd", "lut", "mv", "scale", "vadd")):
        for r in range(NREG):
            g.vwr(r, xvec(rng, "gauss"))
        after = (1, 5, 100, 7, 9, 2, 1, 256, 17, 16)[k]
        if op == "mv":
            g.matvec(16, 2, 8, 0, 11, 0, 3, rst_after=after)
        elif op == "scale":
            g.scale(0, 3, 16, 99, 5, rst_after=after)
        elif op == "dot":
            g.dot(0, 1, 16, 0, rst_after=after)
        elif op == "vadd":
            g.vadd(0, 1, 3, 16, rst_after=after)
        else:
            g.lut(0, 0, 3, 16, rst_after=after)
        g.chkacc()
        g.vwr(3, xvec(rng, "rand"))
        g.vadd(0, 1, 3, 16)
        g.chk(3)
        g.matvec(16, 2, 8, 0, 11, 0, 2)
        g.chk(2)
        g.dot(2, 1, 16, 0)
    return g


BUILDERS = {"matvec": tape_matvec, "dot": tape_dot, "scale": tape_scale, "vadd": tape_vadd, "lut": tape_lut,
            "seq": tape_seq}


def build(name):
    g = BUILDERS[name]()
    g.emit(END, 0, 0, "end")
    return g


def generate():
    """{file name: text} of every committed file."""
    return {f"tape_{name}.hex": "\n".join(build(name).lines) + "\n" for name in TAPES}


def write(out):
    out.mkdir(parents=True, exist_ok=True)
    for name, text in generate().items():
        (out / name).write_text(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("cmd", choices=["gen", "check", "stats", "explain"])
    ap.add_argument("args", nargs="*")
    ap.add_argument("--out", type=Path, default=DATA)
    ns = ap.parse_args(argv)
    if ns.cmd == "gen":
        write(ns.out)
        return 0
    if ns.cmd == "check":
        bad = [n for n, t in generate().items() if not (ns.out / n).is_file() or (ns.out / n).read_text() != t]
        print("tape files differ: " + " ".join(bad) if bad else "tape files are up to date")
        return 1 if bad else 0
    if ns.cmd == "stats":
        total_lines = total_cycles = total_bytes = 0
        for name in TAPES:
            g = build(name)
            size = sum(len(x) + 1 for x in g.lines)
            print(f"{name:8s} lines {len(g.lines):6d}  bytes {size:7d}  cases {g.cases:5d}  cycles ~{g.cycles}")
            total_lines += len(g.lines)
            total_bytes += size
            total_cycles += g.cycles
        print(f"total    lines {total_lines:6d}  bytes {total_bytes:7d}  cycles ~{total_cycles}")
        return 0
    g = build(ns.args[0])
    i = int(ns.args[1])
    for k in range(max(0, i - 2), min(len(g.lines), i + 3)):
        print(("> " if k == i else "  ") + f"{k}: {g.desc[k]}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
