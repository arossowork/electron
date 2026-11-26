"""Golden operations of the moe-tile compute unit (docs/moe-tile.md sections 3.2 to 3.4).

Pure Python 3, standard library only. Every function here is exact integer arithmetic; the only floating point is in
the table generators (`silu_table`, `exp_table`, `rsq_table`, `sig_table`), which use math.exp / math.sqrt and
R(x) = floor(x + 0.5) exactly as the note defines the tables. Nothing else in the model uses a float.
"""

import math

# ---- the tiny model (note section 2) ------------------------------------------------------------------------------
L, D, F, N, K, T, S, P, V = 2, 16, 8, 8, 2, 4, 2, 8, 16
BITS = (2, 4, 8)
SLOT_WORDS = 258                    # a fast-memory slot always has the 8-bit record size (note 3.2)


def record_words(b):
    """Words (of 8 bits) of one expert record at b bits: 2 header words + W1 (16 b) + W2 (16 b)."""
    return 2 + 32 * b


# ---- number formats (note 3.3) ------------------------------------------------------------------------------------
def rs(v, s):
    """Round half up, then arithmetic shift: RS(v, 0) = v, RS(v, s) = (v + 2^(s-1)) >> s (floor shift)."""
    if s == 0:
        return v
    return (v + (1 << (s - 1))) >> s


def sat8(v):
    return min(127, max(-128, v))


def requant(acc, sh):
    """Requantization of an accumulator: SAT8(RS(acc, sh))."""
    return sat8(rs(acc, sh))


def check_i8(vec, name="vector"):
    for i, v in enumerate(vec):
        if not -128 <= v <= 127:
            raise ValueError(f"{name}[{i}] = {v} is not an int8")


def check_acc(acc, acc_bits=24):
    """The accumulator is 24 bits signed (note 3.3); the largest magnitude of the model is 2^22. A wider compute unit
    (vector length VL above 128) has `acc_width(VL)` bits."""
    if not -(1 << (acc_bits - 1)) <= acc < (1 << (acc_bits - 1)):
        raise OverflowError(f"accumulator overflow: {acc}")
    return acc


def clog2(n):
    """Ceiling of log2 for n >= 1 (the same function as the RTL's)."""
    return (n - 1).bit_length()


def acc_width(vl=D):
    """Accumulator width of a compute unit with vector length `vl` (note 3.3): 15 + clog2(max(2*VL, 256) + 1), which is
    24 for every VL up to 128. One product is at most 2^14 (-128 * -128); a sum of C of them needs 15 + clog2(C + 1)
    bits signed; C = 256 is the longest DOT chain of the model, and 2*VL leaves room for the rounding constant
    2^(sh-1) of a MATVEC row of VL products."""
    return 15 + clog2(max(2 * vl, 256) + 1)


# ---- weight layout (note 3.2) -------------------------------------------------------------------------------------
def word_addr(base, r, g, j, G, b):
    """Word address of (row r, group g, plane j): base + (r*G + g)*b + j. Plane 0 is the least significant bit."""
    return base + (r * G + g) * b + j


def wrange(b):
    return -(1 << (b - 1)), (1 << (b - 1)) - 1


def pack_matrix(W, R, G, b, lanes=P):
    """Bit-plane words of a matrix W[r][c], c = g*lanes + lane, R rows, G groups of `lanes` lanes (8 in the tile).

    Word (r*G+g)*b + j has bit `lane` = bit j of the b-bit two's complement weight W[r][g*lanes+lane]. A column
    past the end of a row (the last group of a vector that is not a multiple of `lanes` long) counts as 0."""
    lo, hi = wrange(b)
    words = [0] * (R * G * b)
    for r in range(R):
        for g in range(G):
            for j in range(b):
                w = 0
                for lane in range(lanes):
                    c = g * lanes + lane
                    v = W[r][c] if c < len(W[r]) else 0
                    if not lo <= v <= hi:
                        raise ValueError(f"weight {v} does not fit {b} bits")
                    w |= (((v & ((1 << b) - 1)) >> j) & 1) << lane
                words[(r * G + g) * b + j] = w
    return words


def unpack_matrix(words, R, G, b, base=0, lanes=P):
    """Inverse of pack_matrix: W[r][c] as signed integers (-2^(b-1) w_(b-1) + sum 2^j w_j)."""
    W = [[0] * (G * lanes) for _ in range(R)]
    for r in range(R):
        for g in range(G):
            for lane in range(lanes):
                v = 0
                for j in range(b):
                    bit = (words[word_addr(base, r, g, j, G, b)] >> lane) & 1
                    v += -(bit << j) if j == b - 1 else bit << j
                W[r][g * lanes + lane] = v
    return W


# ---- operations (note 3.3) ----------------------------------------------------------------------------------------
def matvec_planes(words, base, R, G, b, sh, A, lanes=P, acc_bits=24):
    """MATVEC exactly as the hardware does it: one weight word per cycle; a cycle adds the activations of the lanes
    whose bit is set, shifts the sum by j and adds it to the accumulator (subtracts it for j = b-1). `lanes` is the
    width of a weight word (8 in the tile); an element past the end of A (the last group of a vector that is not a
    multiple of `lanes` long, or lanes beyond the vector length) counts as 0."""
    check_i8(A, "A")
    out = []
    for r in range(R):
        acc = 0
        for g in range(G):
            for j in range(b):
                w = words[word_addr(base, r, g, j, G, b)]
                s = sum(A[g * lanes + lane] for lane in range(lanes) if (w >> lane) & 1 and g * lanes + lane < len(A))
                acc += -(s << j) if j == b - 1 else s << j
        out.append(requant(check_acc(acc, acc_bits), sh))
    return out


def matvec_direct(W, sh, A):
    """The same operation on integer weights W[r][c] (no planes): acc = sum_c W[r][c] * A[c]."""
    check_i8(A, "A")
    return [requant(check_acc(sum(w * a for w, a in zip(row, A))), sh) for row in W]


def dot(A, B, length, acc=0, keep=False, acc_bits=24):
    """DOT(A, B, len, keep): ACC = (keep ? ACC : 0) + sum_i A[i]*B[i]; returns the new ACC (24 bits signed)."""
    check_i8(A[:length], "A")
    check_i8(B[:length], "B")
    return check_acc((acc if keep else 0) + sum(A[i] * B[i] for i in range(length)), acc_bits)


def scale(A, s, sh, length=None):
    """SCALE(A, s, sh, len): Dst[i] = SAT8(RS(A[i]*s, sh)); s is a signed 10-bit scalar [-512, 511]."""
    if not -512 <= s <= 511:
        raise ValueError(f"scalar operand {s} is not a signed 10-bit value")
    if not 0 <= sh <= 31:
        raise ValueError(f"shift {sh} outside 0..31")
    n = len(A) if length is None else length
    check_i8(A[:n], "A")
    return [requant(A[i] * s, sh) for i in range(n)]


def vadd(A, B, length=None):
    """VADD(A, B, len): Dst[i] = SAT8(A[i] + B[i])."""
    n = len(A) if length is None else length
    check_i8(A[:n], "A")
    check_i8(B[:n], "B")
    return [sat8(A[i] + B[i]) for i in range(n)]


# ---- tables (note 3.4 and 4.2 step 6) -----------------------------------------------------------------------------
def R_(x):
    """R(x) = floor(x + 0.5)."""
    return math.floor(x + 0.5)


def clamp8(v):
    return min(127, max(-128, v))


def silu_table():
    out = []
    for i in range(64):
        v = (i - 32) / 4
        out.append(clamp8(R_(16 * (v / (1 + math.exp(-v))))))
    return out


def exp_table():
    out = []
    for i in range(64):
        v = (i - 32) / 4
        out.append(R_(127 * math.exp(min(0.0, v))))
    return out


def rsq_table():
    return [min(255, R_(256 / math.sqrt(max(i, 1)))) for i in range(64)]


def sig_table():
    return [R_(256 / (1 + math.exp(-i / 4))) for i in range(32)]


SILU, EXP, RSQ = 0, 1, 2
_TABLES = {}


def tables():
    """The three 64-entry LUT tables (index = sel) and the SIG table, built once."""
    if not _TABLES:
        _TABLES["lut"] = (silu_table(), exp_table(), rsq_table())
        _TABLES["sig"] = sig_table()
    return _TABLES["lut"], _TABLES["sig"]


def lut_idx(sel, a):
    """idx(a): (a >> 2) + 32 for SILU and EXP (arithmetic shift), a & 63 for RSQ."""
    return (a & 63) if sel == RSQ else (a >> 2) + 32


def lut(sel, A, length=None):
    """LUT(sel, A, len): Dst[i] = T_sel[idx(A[i])]. The RSQ table holds unsigned bytes 0..255 (the consumer reads
    them as unsigned); the SILU and EXP entries are int8."""
    n = len(A) if length is None else length
    table = tables()[0][sel]
    if sel == RSQ:
        if any(not 0 <= a <= 63 for a in A[:n]):
            raise ValueError("RSQ input must be a value 0..63")
    else:
        check_i8(A[:n], "A")
    return [table[lut_idx(sel, A[i])] for i in range(n)]


# ---- expert record and router layout (note 3.2, 4.3, 4.6) ---------------------------------------------------------
PC = {2: 0, 4: 1, 8: 2}              # precision code of header word 0 bits [6:5] (note 3.2)
BITS_OF_PC = {v: k for k, v in PC.items()}


def pack_expert(W1, W2, sh1, sh2, b):
    """Expert record of 2 + 32b words: word 0 = sh1 | pc << 5 (pc: 0, 1, 2 for 2, 4, 8 bits), word 1 = sh2, W1
    (R=8, G=2), W2 (R=16, G=1)."""
    if not (0 <= sh1 <= 31 and 0 <= sh2 <= 31):
        raise ValueError("shifts are 5-bit values")
    return [sh1 | PC[b] << 5, sh2] + pack_matrix(W1, F, 2, b) + pack_matrix(W2, D, 1, b)


def record_bits(words):
    """The precision b of a record, from the precision code in header word 0 (a reserved code 3 is an error)."""
    pc = (words[0] >> 5) & 3
    if pc not in BITS_OF_PC or words[0] >> 7:
        raise ValueError(f"header word 0 = {words[0]:#04x}: reserved precision code or bit 7 set")
    return BITS_OF_PC[pc]


def unpack_expert(words, b=None):
    """Inverse of pack_expert: (W1, W2, sh1, sh2); b is taken from the header when not given."""
    rb = record_bits(words)
    if b is not None and b != rb:
        raise ValueError(f"record header says {rb} bits, expected {b}")
    b = rb
    if len(words) != record_words(b):
        raise ValueError(f"a {b}-bit record has {record_words(b)} words, got {len(words)}")
    if words[1] >> 5:
        raise ValueError("header word 1 uses only the low 5 bits")
    W1 = unpack_matrix(words, F, 2, b, base=2)
    W2 = unpack_matrix(words, D, 1, b, base=2 + 16 * b)
    return W1, W2, words[0] & 31, words[1]


def expert_forward(words, b, xn):
    """One expert on a packed record, plane by plane as the tile does: MATVEC W1 (sh1), LUT silu, MATVEC W2 (sh2).
    `b` is the precision of the record (None: read it from the header). Returns (h, s, y): the W1 output, the silu
    output and the expert output (int8 x 16)."""
    if b is None:
        b = record_bits(words)
    sh1, sh2 = words[0] & 31, words[1]
    h = matvec_planes(words, 2, F, 2, b, sh1, xn)
    s = lut(SILU, h)
    y = matvec_planes(words, 2 + 16 * b, D, 1, b, sh2, s)
    return h, s, y


def pack_router(rows):
    """Router weights of one layer, b = 8 layout, R = 8, G = 2: 128 words."""
    return pack_matrix(rows, N, 2, 8)


def unpack_router(words):
    return unpack_matrix(words, N, 2, 8)


ROUTER_WORDS = N * 2 * 8            # 128 words per layer


# ---- normalization and routing (note 4.2 steps 1 to 6) ------------------------------------------------------------
def norm_params(ss):
    """Step 1 and 2: ms = max(ss >> 4, 1); n = bitlength(ms); q = max(0, (n-5) >> 1); m6 = ms >> 2q; r = RSQ[m6]."""
    ms = max(ss >> 4, 1)
    n = ms.bit_length()
    q = max(0, (n - 5) >> 1)
    m6 = ms >> (2 * q)
    r = lut(RSQ, [m6])[0]
    return {"ms": ms, "n": n, "q": q, "m6": m6, "r": r}


def rmsnorm(x):
    """Steps 1 to 3: returns (xn, ss, params) with xn = SCALE(x, r, 3 + q)."""
    ss = dot(x, x, D)
    p = norm_params(ss)
    return scale(x, p["r"], 3 + p["q"], D), ss, p


def top2(logits):
    """Step 5: a = index of the largest logit (lowest index wins a tie), bb = largest of the other seven (same tie
    rule), dlt = logit[a] - logit[bb]."""
    a = max(range(len(logits)), key=lambda i: (logits[i], -i))
    rest = [i for i in range(len(logits)) if i != a]
    bb = max(rest, key=lambda i: (logits[i], -i))
    return a, bb, logits[a] - logits[bb]


def gate(dlt):
    """Step 6: i = min(dlt, 31), ga = SIG[i], gb = 256 - ga."""
    ga = tables()[1][min(dlt, 31)]
    return ga, 256 - ga


# ---- fast-memory tags (note 4.3) ----------------------------------------------------------------------------------
def tile_of(e, tiles=T):
    return e % tiles


def tag_of(layer, e, experts=N, tiles=T):
    """Local record index n = l*2 + (e >> 2), generalized to l*(N/T) + e // T."""
    return layer * (experts // tiles) + e // tiles


def expert_of(tile, n, experts=N, tiles=T):
    """Inverse of tag_of on a tile: the (layer, expert) of local record n."""
    per = experts // tiles
    return n // per, tile + tiles * (n % per)


# ---- slow-memory layout of a tile (note 4.3, decision A) ----------------------------------------------------------
INDEX_BASE = 0x0FFC                 # word address of index word n = precision code of local record n
EMBED_BASE = 0x1000                 # embedding table of tile 0, row v at EMBED_BASE + 16 v
INDEX_WORDS = 4


def record_offsets(bits_list):
    """Word address of every record of a tile: packed back to back from word 0, record n at the sum of the lengths of
    the records before it."""
    offs, a = [], 0
    for b in bits_list:
        offs.append(a)
        a += record_words(b)
    return offs
