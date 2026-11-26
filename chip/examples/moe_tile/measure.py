"""Cycles per message type of the tile, measured in RTL simulation with the tile bench (docs/moe-tile.md section 6).

    uv run python chip/examples/moe_tile/measure.py            # runs the bench through dc.sh (tool container), prints a table

It runs tb/tb_moe_tile.v with +stat=1 (no gaps, no backpressure: the link is never the bottleneck) on the real-model
tapes of tile 0 and tile 1 of the allocations b2, b4, b8 (every record at that precision) and mixed (records of 2, 4, 8 and
4 bits: only the messages that load are sorted, by the record length, 2 + 32 b words) and sorts the STAT lines by the kind
of message and the cache outcome.
reply = cycles from the cycle in which the first byte of the message is accepted to the cycle in which the last byte of
its reply is accepted, both counted (PREFETCH has no reply: the occupancy is used, see `occupancy` below);
occupancy = cycles from the first byte of this message to the first byte of the next one (receiver busy time).
"""

import re
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DC = HERE / "dc.sh"
REL = HERE.relative_to(ROOT).as_posix()
BUILD = ROOT / "build" / "dev"
UNIT = {2: 74, 4: 138, 8: 266}             # busy cycles of MATVEC W1 + LUT + MATVEC W2 (note 3.6)
NAMES = {1: "ACT", 2: "PREFETCH", 3: "CONFIG", 5: "EMBED"}
RX = {1: 19, 2: 3, 3: 2, 5: 2}
TX = {1: 19, 2: 0, 3: 1, 5: 18}


def run(tape, slow, extra=(), first=True):
    argv = [str(DC), "vvp", "-n", f"{REL}/../../../build/dev/tile_measure.vvp".replace(f"{REL}/../../../", ""),
            f"+datadir={REL}/data", f"+tapedir={REL}/tiledata", f"+tape={tape}", f"+slow={slow}", "+stat=1", *extra]
    out = subprocess.run(argv, capture_output=True, text=True, cwd=ROOT).stdout
    if "\nPASS" not in "\n" + out:
        raise SystemExit(f"{tape}: no PASS\n{out[-500:]}")
    return [tuple(int(x) for x in m.groups()[1:]) for m in re.finditer(
        r"STAT (\d+) type (\d+) hit (\d+) miss (\d+) pf (\d+) words (\d+) reply_cycles (-?\d+) occupancy (-?\d+)", out)
            if first or m.group(1) != "0"]


def main():
    BUILD.mkdir(parents=True, exist_ok=True)
    comp = subprocess.run([str(DC), "iverilog", "-g2012", "-o", "build/dev/tile_measure.vvp", f"{REL}/tb/tb_moe_tile.v",
                           *[f"{REL}/rtl/{n}" for n in sorted(p.name for p in (HERE / "rtl").glob("*.v"))],
                           "chip/examples/rv32i_core/rtl/rv32i_alu.v", "chip/examples/rv32i_core/rtl/rv32i_core.v",
                           "chip/examples/rv32i_core/rtl/rv32i_regfile.v", "chip/examples/moe_unit/rtl/moe_tables.v",
                           "chip/examples/moe_unit/rtl/moe_unit.v"], capture_output=True, text=True, cwd=ROOT)
    if comp.returncode:
        raise SystemExit(comp.stderr)
    rows = {}
    for alloc in ("b2", "b4", "b8", "mixed"):
        for t in (0, 1):
            for pattern in ("uniform", "skewed"):
                for pf in (1, 0):
                    tape = f"tape_real_{alloc}_{pattern}_pf{pf}_t{t}.hex"
                    for typ, hit, miss, pf_load, words, reply, occ in run(tape, f"slow_{alloc}_t{t}.hex", first=False):
                        if typ == 1:
                            kind = "ACT hit" if hit else "ACT miss"
                        elif typ == 2:
                            kind = "PREFETCH load" if pf_load else "PREFETCH resident"
                        else:
                            kind = NAMES[typ]
                        if occ < 0 or typ == 3:
                            continue
                        if alloc == "mixed":
                            if not words or typ == 5:
                                continue                   # the precision of a resident record is not on the tape line
                            b = (words - 2) // 32
                        else:
                            b = int(alloc[1:])
                        rows.setdefault((kind, b), []).append((reply, occ, words, typ))
        tape = f"tape_dir_{alloc}_t0.hex"            # CONFIG in the middle of a run, not behind the reset
        if alloc != "mixed":
            for typ, hit, miss, pf_load, words, reply, occ in run(tape, f"slow_dir_{alloc}_t0.hex", ["+imgdir=" + f"{REL}/tiledata"],
                                                                  first=False):
                if typ == 3:
                    rows.setdefault(("CONFIG", int(alloc[1:])), []).append((reply, occ, words, typ))
    print("| message | bits | n | reply cycles (min..max) | occupancy | load 25+8n | unit busy | rx+tx bytes | firmware etc |")
    print("|---|---|---|---|---|---|---|---|---|")
    for (kind, b), v in sorted(rows.items(), key=lambda kv: (["CONFIG", "EMBED", "ACT hit", "ACT miss", "PREFETCH resident",
                                                               "PREFETCH load"].index(kv[0][0]), kv[0][1])):
        typ = v[0][3]
        replies = [x[0] for x in v if x[0] >= 0]
        occs = [x[1] for x in v]
        words = v[0][2]
        load = 25 + 8 * words if words else 0
        unit = UNIT[b] if kind.startswith("ACT") else 0
        base = RX[typ] + TX[typ]
        main_ = statistics.median(replies) if replies else statistics.median(occs)
        over = main_ - base - load - unit if replies else main_ - RX[typ] - load
        r = f"{min(replies)}..{max(replies)}" if replies else "-"
        print(f"| {kind} | {b} | {len(v)} | {r} | {min(occs)}..{max(occs)} | {load} | {unit} | {base} | {over:.0f} |")


if __name__ == "__main__":
    sys.exit(main())
