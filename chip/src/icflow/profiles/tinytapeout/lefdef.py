"""The slices of LEF and DEF the Tiny Tapeout checks read: the macro's origin, size and pin ports (LEF, as Magic
writes it), and the die and pin template (DEF, as the vendored `tt_block_*.def` files are written). Lengths are
returned in nanometers (integers)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal


class ParseError(ValueError):
    pass


Rect = tuple[str, int, int, int, int]       # layer, left, bottom, right, top (nm)


@dataclass
class LefPin:
    name: str
    use: str | None = None
    ports: list[Rect] = field(default_factory=list)
    unsupported: list[str] = field(default_factory=list)       # port statements this reader does not understand


@dataclass
class LefMacro:
    name: str
    origin: tuple[int, int] | None = None
    size: tuple[int, int] | None = None
    pins: dict[str, LefPin] = field(default_factory=dict)


def _nm(um: str) -> int:
    return int((Decimal(um) * 1000).to_integral_value())


def parse_lef(text: str, macro: str) -> LefMacro:
    """The MACRO block named `macro` of a LEF file."""
    found = LefMacro(macro)
    active = seen = False
    pin: LefPin | None = None
    in_port = False
    layer: str | None = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("MACRO "):
            active = line == f"MACRO {macro}"
            seen = seen or active
            continue
        if not active:
            continue
        tok = line.split()
        if line == f"END {macro}":
            break
        if pin is None:
            if tok[:1] == ["ORIGIN"] and len(tok) >= 3:
                found.origin = (_nm(tok[1]), _nm(tok[2]))
            elif tok[:1] == ["SIZE"] and len(tok) >= 4:
                found.size = (_nm(tok[1]), _nm(tok[3]))
            elif tok[:1] == ["PIN"] and len(tok) >= 2:
                pin = found.pins.setdefault(tok[1], LefPin(tok[1]))
            continue
        if in_port:
            if tok[:1] == ["LAYER"]:
                layer = tok[1]
            elif tok[:1] == ["RECT"] and layer is not None and len(tok) >= 5:
                a, b, c, d = (_nm(v) for v in tok[1:5])
                pin.ports.append((layer, min(a, c), min(b, d), max(a, c), max(b, d)))
            elif tok[:1] in (["POLYGON"], ["VIA"]):
                pin.unsupported.append(tok[0])
            elif line == "END":
                in_port, layer = False, None
        elif line == "PORT":
            in_port = True
        elif tok[:1] == ["USE"] and len(tok) >= 2:
            pin.use = tok[1]
        elif line == f"END {pin.name}":
            pin = None
    if not seen:
        raise ParseError(f"no MACRO {macro} in the LEF")
    return found


@dataclass
class DefTemplate:
    die: tuple[int, int, int, int]                    # nm
    pins: dict[str, Rect]                             # name -> layer and rectangle on the die (nm)
    directions: dict[str, str] = field(default_factory=dict)


_UNITS = re.compile(r"UNITS\s+DISTANCE\s+MICRONS\s+(\d+)\s*;")
_DIE = re.compile(r"DIEAREA\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*;")
_PINS_BLOCK = re.compile(r"\bPINS\s+(\d+)\s*;(.*?)\bEND\s+PINS\b", re.S)
_PIN = re.compile(r"-\s+(\S+)\s+\+\s+NET\s+(\S+)\s+\+\s+DIRECTION\s+(\S+)\s+\+\s+USE\s+(\S+)\s+\+\s+PORT\s+"
                  r"\+\s+LAYER\s+(\S+)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+"
                  r"\+\s+PLACED\s+\(\s*(-?\d+)\s+(-?\d+)\s*\)\s+(\S+)\s*;")


def parse_def(text: str) -> DefTemplate:
    units = _UNITS.search(text)
    die = _DIE.search(text)
    block = _PINS_BLOCK.search(text)
    if not (units and die and block):
        raise ParseError("DEF without UNITS, DIEAREA or a PINS section")
    dbu = int(units.group(1))

    def nm(v: str) -> int:
        n, rem = divmod(int(v) * 1000, dbu)
        if rem:
            raise ParseError(f"{v} database units is not a whole number of nanometers")
        return n

    x0, y0, x1, y1 = (nm(v) for v in die.groups())
    if (x0, y0) != (0, 0):
        raise ParseError("wrong die origin in the template DEF, expecting (0, 0)")
    pins: dict[str, Rect] = {}
    dirs: dict[str, str] = {}
    for m in _PIN.finditer(block.group(2)):
        name, net, direction, _use, layer, lx, by, rx, ty, ox, oy, orient = m.groups()
        if name != net:
            raise ParseError(f"pin {name} is on net {net}")
        if orient != "N":
            raise ParseError(f"pin {name} has orientation {orient}, only N is handled")
        ox, oy = nm(ox), nm(oy)
        pins[name] = (layer, ox + nm(lx), oy + nm(by), ox + nm(rx), oy + nm(ty))
        dirs[name] = direction
    if len(pins) != int(block.group(1)):
        raise ParseError(f"PINS declares {block.group(1)} pins, {len(pins)} were read")
    return DefTemplate((x0, y0, x1, y1), pins, dirs)
