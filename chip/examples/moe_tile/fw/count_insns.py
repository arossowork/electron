"""Instructions the tile firmware executes per message, counted with a small RV32I interpreter (no hardware involved).

    uv run python chip/examples/moe_tile/fw/count_insns.py                      # the firmware of this checkout
    uv run python chip/examples/moe_tile/fw/count_insns.py --old old_fw.hex     # a firmware before decision A

It runs the committed `hex/moe_tile_fw.hex` (or the file given) against a model of the MMIO block that only knows what the
firmware reads: messages, the header words of the loaded slots (PEEK), busy flags that are never busy. It counts the
instructions executed from the read of RX_HDR of a message to the read of RX_HDR of the next one (the whole handling:
header read, dispatch, lookup, load command, compute commands, reply, POP, jump back). The count does not depend on the
timing of the real tile (waits are only cycles, not instructions); the cycles are measured by measure.py.

The scenario is the same for both firmwares: CONFIG, then ACT (miss), ACT (hit), PREFETCH (load), PREFETCH (resident),
EMBED, for each precision of the record (the old firmware has the precision from CONFIG, the new one from the record).
"""

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MMIO = 0x40000000
RX_HDR, RX_B1, RX_B2, POP, TX_GO, CMD, SM_GO, SM_WAIT, EVT = 0x00, 0x04, 0x08, 0x10, 0x14, 0x18, 0x1C, 0x20, 0x24


def sext(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


class Stop(Exception):
    pass


class Tile:
    """Registers, ROM and the MMIO the firmware sees. `new`: the firmware of decision A (precision per record)."""

    def __init__(self, words, new, image):
        self.rom, self.new, self.image = words, new, image
        self.x = [0] * 32
        self.pc = 0
        self.queue = []                 # messages: (type, b1, b2)
        self.cur = None
        self.slot = [[0, 0, 0, 0], [0, 0, 0, 0]]
        self.mark = []                  # instruction counter at every RX_HDR read
        self.insns = 0
        self.log = []

    # ---- bus
    def load(self, a):
        assert a & 0xF0000000 == MMIO, hex(a)
        off = a - MMIO
        if off == RX_HDR:
            self.mark.append(self.insns)
            if not self.queue:
                raise Stop
            self.cur = self.queue.pop(0)
            return self.cur[0] << 4 | 1
        if off == RX_B1:
            return self.cur[1]
        if off == RX_B2:
            return self.cur[2]
        if off == SM_WAIT:
            return 0
        if 0x40 <= off < 0x60:
            if self.new:
                return self.slot[(off >> 4) & 1][(off >> 2) & 3]
            return self.slot[(off >> 3) & 1][(off >> 2) & 1]
        raise AssertionError(f"read of {off:#x}")

    def store(self, a, v):
        off = a - MMIO
        if off == SM_GO:
            addr, n, dest = v & 0xFFFF, (v >> 16) & 0x1FF, (v >> 25) & 3
            if dest < 2:
                self.slot[dest] = [self.image.get(addr + i, 0) for i in range(4)]
        elif off not in (POP, TX_GO, CMD, EVT):
            raise AssertionError(f"write of {off:#x}")

    # ---- core
    def step(self):
        ins = self.rom[self.pc >> 2]
        op, rd, f3, rs1, rs2, f7 = ins & 0x7F, (ins >> 7) & 31, (ins >> 12) & 7, (ins >> 15) & 31, (ins >> 20) & 31, ins >> 25
        x, nxt = self.x, self.pc + 4
        a, b = x[rs1] & 0xFFFFFFFF, x[rs2] & 0xFFFFFFFF
        imm_i = sext(ins >> 20, 12)
        w = None
        if op == 0x37:
            w = ins & 0xFFFFF000
        elif op == 0x6F:
            imm = sext(((ins >> 31) << 20) | (((ins >> 12) & 0xFF) << 12) | (((ins >> 20) & 1) << 11) | (((ins >> 21) & 0x3FF) << 1), 21)
            w, nxt = nxt, self.pc + imm
        elif op == 0x67:
            w, nxt = nxt, (a + imm_i) & ~1
        elif op == 0x63:
            imm = sext(((ins >> 31) << 12) | (((ins >> 7) & 1) << 11) | (((ins >> 25) & 0x3F) << 5) | (((ins >> 8) & 0xF) << 1), 13)
            sa, sb = sext(a, 32), sext(b, 32)
            t = {0: a == b, 1: a != b, 4: sa < sb, 5: sa >= sb, 6: a < b, 7: a >= b}[f3]
            if t:
                nxt = self.pc + imm
        elif op == 0x03:
            w = self.load((a + imm_i) & 0xFFFFFFFF)
        elif op == 0x23:
            self.store((a + sext((f7 << 5) | rd, 12)) & 0xFFFFFFFF, b)
        elif op in (0x13, 0x33):
            y = imm_i & 0xFFFFFFFF if op == 0x13 else b
            sh = y & 31
            if f3 == 0:
                w = (a - b) if (op == 0x33 and f7 == 0x20) else a + y
            elif f3 == 1:
                w = a << sh
            elif f3 == 2:
                w = int(sext(a, 32) < sext(y, 32))
            elif f3 == 3:
                w = int(a < y)
            elif f3 == 4:
                w = a ^ y
            elif f3 == 5:
                w = (sext(a, 32) >> sh) if f7 == 0x20 else (a >> sh)
            elif f3 == 6:
                w = a | y
            else:
                w = a & y
        else:
            raise AssertionError(f"opcode {op:#x} at {self.pc:#x}")
        if w is not None and rd:
            x[rd] = w & 0xFFFFFFFF
        self.pc = nxt
        self.insns += 1

    def run(self):
        try:
            while True:
                self.step()
        except Stop:
            pass


def image_new(bits):
    """Slow-memory image of the records at the packed offsets, with the index table (only the words the firmware reads:
    the index words and the first four words of every record)."""
    img, off = {}, 0
    for n, b in enumerate(bits):
        pc = {2: 0, 4: 1, 8: 2}[b]
        img[0x0FFC + n] = pc
        img[off] = 3 | pc << 5          # sh1 = 3
        img[off + 1] = 4                # sh2
        off += 2 + 32 * b
    return img


def read_hex(path):
    return [int(ln, 16) for ln in Path(path).read_text().split()]


def measure(path, new, bits_list):
    """Instructions per message class; returns {(class, b): count}."""
    out = {}
    for b in bits_list:
        bits = [b] * 4 if new else None
        image = image_new(bits) if new else {}
        t = Tile(read_hex(path), new, image)
        cfg = (3, 0 if new else b, 0)
        # n = layer*2 + (expert >> 2): n=0 is (0, 0), n=1 is (0, 4), n=2 is (1, 0)
        msgs = [("CONFIG", cfg), ("ACT miss", (1, 0, 0)), ("ACT hit", (1, 0, 0)), ("PREFETCH load", (2, 0, 4)),
                ("PREFETCH resident", (2, 0, 4)), ("ACT miss, evicts", (1, 1, 0)), ("EMBED", (5, 7, 0))]
        t.queue = [m for _, m in msgs]
        t.run()
        counts = [t.mark[i + 1] - t.mark[i] for i in range(len(msgs))]
        for (name, _), c in zip(msgs, counts):
            out[(name, b)] = c
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("hex", nargs="?", default=str(HERE / "hex" / "moe_tile_fw.hex"))
    ap.add_argument("--old", action="store_true", help="the firmware before decision A (precision from CONFIG)")
    ns = ap.parse_args(argv)
    res = measure(ns.hex, not ns.old, (2, 4, 8))
    names = []
    for (name, _b) in res:
        if name not in names:
            names.append(name)
    print(f"{'message':20} {'b=2':>5} {'b=4':>5} {'b=8':>5}   ({ns.hex})")
    for n in names:
        print(f"{n:20} {res[(n, 2)]:5d} {res[(n, 4)]:5d} {res[(n, 8)]:5d}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
