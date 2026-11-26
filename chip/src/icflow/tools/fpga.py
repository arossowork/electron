"""FPGA build helpers: the LPF file, the Yosys and nextpnr output parsers, the port list of a synthesized design.
Pure functions; the stage (`pipeline/stages/fpga.py`) runs the tools. Lattice ECP5 only: `synth_ecp5`, `nextpnr-ecp5`,
`ecppack`, all in the pinned image."""

from __future__ import annotations

import json
import re

from ..core.specs import FpgaPin

# nextpnr resource names behind the metrics. TRELLIS_COMB is a LUT4 slice: the logic LUTs and the carry LUTs both count.
LUT_KEY, FF_KEY, BRAM_KEY, IO_KEY = "TRELLIS_COMB", "TRELLIS_FF", "DP16KD", "TRELLIS_IO"
DSP_KEYS = ("MULT18X18D", "ALU54B")


def lpf_text(pins: dict[str, FpgaPin]) -> str:
    """The LPF file for nextpnr-ecp5, one LOCATE and one IOBUF line per port bit, in sorted order."""
    lines = []
    for name in sorted(pins):
        p = pins[name]
        lines.append(f'LOCATE COMP "{name}" SITE "{p.loc}";')
        extra = (f" DRIVE={p.drive}" if p.drive else "") + (f" PULLMODE={p.pullmode}" if p.pullmode else "")
        lines.append(f'IOBUF PORT "{name}" IO_TYPE={p.io_type}{extra};')
    return "\n".join(lines) + "\n"


def top_port_bits(design_json: str, top: str) -> dict[str, str]:
    """{port bit name: direction} of module `top` in a Yosys JSON netlist; a vector bit is `name[i]`."""
    mod = json.loads(design_json)["modules"][top]
    out: dict[str, str] = {}
    for name, port in mod["ports"].items():
        bits = port["bits"]
        offset = port.get("offset", 0)
        for i in range(len(bits)):
            out[name if len(bits) == 1 and offset == 0 else f"{name}[{i + offset}]"] = port["direction"]
    return out


_CELL_LINE = re.compile(r"^\s+(\d+)\s+([A-Za-z_][A-Za-z0-9_$]*)\s*$")


def yosys_cells(log: str) -> dict[str, int]:
    """Cell counts of the last `stat` block of a Yosys log, for example {'LUT4': 1, 'TRELLIS_FF': 8}. Lines with a count and
    one word only (the summary lines such as '4 ports' have two words and are skipped)."""
    block: dict[str, int] = {}
    for line in log.splitlines():
        if line.lstrip().startswith(("===", "Printing statistics")):
            block = {}
            continue
        m = _CELL_LINE.match(line)
        if m and m.group(2) not in ("wires", "ports", "memories", "processes", "submodules", "cells"):
            block[m.group(2)] = int(m.group(1))
    return block


def synth_luts(cells: dict[str, int]) -> int:
    """LUT4 slices needed by the synthesized design: a CCU2C holds two carry LUTs."""
    return cells.get("LUT4", 0) + 2 * cells.get("CCU2C", 0) + cells.get("TRELLIS_DPR16X4", 0) * 4


def report_metrics(report: dict) -> dict:
    """luts, ffs, bram, dsp, io and the clock numbers from the nextpnr `--report` JSON. `fmax_mhz` is the lowest
    achieved clock frequency of all clock domains; `timing_met` is 1 when every clock reaches its constraint."""
    used = {k: v.get("used", 0) for k, v in (report.get("utilization") or {}).items()}
    avail = {k: v.get("available", 0) for k, v in (report.get("utilization") or {}).items()}
    m = {"luts": used.get(LUT_KEY, 0), "ffs": used.get(FF_KEY, 0), "bram": used.get(BRAM_KEY, 0),
         "dsp": sum(used.get(k, 0) for k in DSP_KEYS), "io": used.get(IO_KEY, 0),
         "luts_available": avail.get(LUT_KEY, 0), "bram_available": avail.get(BRAM_KEY, 0)}
    over = sorted(k for k in used if used[k] > avail.get(k, 0))
    m["fits"] = 0 if over else 1
    fmax = report.get("fmax") or {}
    if fmax:
        m["fmax_mhz"] = round(min(c["achieved"] for c in fmax.values()), 2)
        m["target_mhz"] = round(max(c["constraint"] for c in fmax.values()), 2)
        m["timing_met"] = int(all(c["achieved"] >= c["constraint"] for c in fmax.values()))
    else:
        m["timing_met"] = 1            # no clock domain: nothing to time
    return m


def error_lines(log: str, limit: int = 6) -> list[str]:
    errs = list(dict.fromkeys(ln.strip() for ln in log.splitlines() if ln.startswith("ERROR")))
    return errs[:limit]
