"""Netlist mutants: small, deliberate faults in a gate-level Verilog netlist, to prove that the equivalence check finds
them (docs/chip-flow.md, "Equivalence check"). A check that passes a mutant is not accepted.

Three kinds, all on cells of the data path (never on clock-tree or filler cells):

- `inverted`: the output of a gate is inverted (`assign n = ~n_mut`).
- `stuck`: the output of a gate is tied to 0 or to 1.
- `swapped`: the D inputs of two flip-flops are exchanged.

The parser reads the structural Verilog that Yosys and OpenROAD write (named pin connections, one cell per statement).
It is deterministic: the same netlist and seed give the same mutants.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# Output pins of the cells of both libraries. `S` is an output only on the adders of gf180mcu (`..._add...`).
OUTPUT_PINS = {"X", "Y", "Z", "ZN", "Q", "Q_N", "QN", "SUM", "COUT", "CO", "HI", "LO", "GCLK"}
FLOP_OUT = {"Q", "Q_N", "QN"}
_SKIP_TYPE = re.compile(r"__(?:tap|fill|decap|diode|antenna|clk|conb|tie|endcap|filltie)", re.I)
_INST = re.compile(r"^[ \t]*([A-Za-z_]\w*)[ \t]+(\\\S+|[A-Za-z_]\w*)[ \t]*\(((?:\s*\.[A-Za-z_]\w*\(\s*[^()]*?\s*\)\s*,?)*)\s*\)\s*;",
                   re.M)
_PIN = re.compile(r"\.([A-Za-z_]\w*)\(\s*([^()]*?)\s*\)")
_NOT_CELL = {"module", "input", "output", "inout", "wire", "assign", "reg", "endmodule", "function", "task"}


@dataclass(frozen=True)
class Cell:
    ctype: str
    name: str
    pins: tuple[tuple[str, str], ...]       # (pin, net text) in file order
    start: int
    end: int

    def pin(self, p: str) -> str | None:
        return dict(self.pins).get(p)

    @property
    def is_flop(self) -> bool:
        p = dict(self.pins)
        return "D" in p and bool(FLOP_OUT & set(p)) and ("CLK" in p or "CLK_N" in p)

    def output_pins(self) -> list[str]:
        outs = [p for p, _ in self.pins if p in OUTPUT_PINS]
        if "add" in self.ctype and "S" in dict(self.pins):
            outs.append("S")
        return outs


@dataclass(frozen=True)
class Mutant:
    name: str            # kind plus the cell it touches
    kind: str            # inverted | stuck | swapped
    what: str            # one line for a human
    text: str            # the mutated netlist


def parse_cells(text: str) -> list[Cell]:
    cells = []
    for m in _INST.finditer(text):
        if m.group(1) in _NOT_CELL:
            continue
        pins = tuple((p, n.strip()) for p, n in _PIN.findall(m.group(3)))
        cells.append(Cell(m.group(1), m.group(2).lstrip("\\"), pins, m.start(), m.end()))
    return cells


def _logic_gates(cells: list[Cell]) -> list[Cell]:
    out = []
    for c in cells:
        if c.is_flop or _SKIP_TYPE.search(c.ctype) or not c.output_pins() or not c.pins:
            continue
        nets = [dict(c.pins)[p] for p in c.output_pins()]
        if any(n.lstrip("\\").startswith("clknet") or "clk" in n.lower() for n in nets):
            continue
        out.append(c)
    return sorted(out, key=lambda c: c.name)


def _replace_pin(cell_text: str, pin: str, new: str) -> str:
    return re.sub(rf"(\.{re.escape(pin)}\()\s*[^()]*?\s*(\))", lambda m: f"{m.group(1)}{new}{m.group(2)}", cell_text, count=1)


def _append_before_endmodule(text: str, extra: str) -> str:
    i = text.rindex("endmodule")
    return text[:i] + extra + text[i:]


def _driven(net: str) -> str:
    """The net as the left side of an `assign`: an escaped name needs a space after it."""
    return net + " " if net.startswith("\\") else net


def _pick(items: list, n: int, seed: int, salt: int) -> list:
    """`n` items spread over the list, the start depending on the seed (deterministic)."""
    if not items:
        return []
    step = max(1, len(items) // max(n, 1))
    first = (seed * 7 + salt * 3) % len(items)
    return list(dict.fromkeys(items[(first + i * step) % len(items)] for i in range(n)))


def make_mutants(text: str, per_kind: int = 3, seed: int = 1) -> list[Mutant]:
    cells = parse_cells(text)
    gates = _logic_gates(cells)
    flops = sorted((c for c in cells if c.is_flop), key=lambda c: c.name)
    mutants: list[Mutant] = []
    for k, g in enumerate(_pick(gates, per_kind, seed, 1)):
        pin = g.output_pins()[0]
        net, mut = dict(g.pins)[pin], f"mut_inv_{g.name}"
        body = _replace_pin(text[g.start:g.end], pin, mut)
        new = text[:g.start] + body + text[g.end:]
        new = _append_before_endmodule(new, f"  wire {mut};\n  assign {_driven(net)}= ~{mut};\n")
        mutants.append(Mutant(f"inverted_{g.name}", "inverted", f"output {pin} of {g.ctype} {g.name} inverted", new))
    for k, g in enumerate(_pick(gates, per_kind, seed, 2)):
        pin = g.output_pins()[0]
        net, val, mut = dict(g.pins)[pin], k % 2, f"mut_stuck_{g.name}"
        body = _replace_pin(text[g.start:g.end], pin, mut)
        new = text[:g.start] + body + text[g.end:]
        new = _append_before_endmodule(new, f"  wire {mut};\n  assign {_driven(net)}= 1'b{val};\n")
        mutants.append(Mutant(f"stuck{val}_{g.name}", "stuck", f"output {pin} of {g.ctype} {g.name} stuck at {val}", new))
    pairs = []
    if len(flops) >= 2:
        for i in _pick(list(range(len(flops))), per_kind, seed, 3):
            a, b = flops[i], flops[(i + 1) % len(flops)]
            if dict(a.pins)["D"] != dict(b.pins)["D"]:
                pairs.append((a, b))
    for a, b in pairs:
        da, db = dict(a.pins)["D"], dict(b.pins)["D"]
        # edit the later statement first so the earlier offsets stay valid
        first, second = sorted((a, b), key=lambda c: c.start)
        dfirst, dsecond = (da, db) if first is a else (db, da)
        t = text
        t = t[:second.start] + _replace_pin(t[second.start:second.end], "D", dfirst) + t[second.end:]
        t = t[:first.start] + _replace_pin(t[first.start:first.end], "D", dsecond) + t[first.end:]
        mutants.append(Mutant(f"swapped_{a.name}_{b.name}", "swapped",
                              f"D inputs of flip-flops {a.name} and {b.name} swapped", t))
    return mutants
