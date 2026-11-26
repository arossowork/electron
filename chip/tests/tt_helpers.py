"""Test helpers of the Tiny Tapeout profile: a minimal GDSII writer and a fabricated LibreLane run directory built from
the fixtures cut from real runs (tests/fixtures/tt/<pdk>/)."""

from __future__ import annotations

import json
import math
import shutil
import struct
from pathlib import Path

from icflow.profiles.tinytapeout import tech as tt
from icflow.profiles.tinytapeout.lefdef import parse_lef

FIX = Path(__file__).parent / "fixtures" / "tt"
TOP = "tt_um_icflow_counter"


def _real8(x: float) -> bytes:
    if x == 0:
        return bytes(8)
    sign = 0x80 if x < 0 else 0
    x = abs(x)
    exp = max(-64, min(63, math.ceil(math.log(x, 16)))) if x >= 1 or True else 0
    mant = x / 16.0 ** exp
    while mant >= 1:
        mant /= 16
        exp += 1
    while mant < 1 / 16:
        mant *= 16
        exp -= 1
    return bytes([sign | (exp + 64)]) + int(round(mant * (1 << 56))).to_bytes(7, "big")


def _rec(rtype: int, dtype: int, payload: bytes = b"") -> bytes:
    return struct.pack(">HBB", 4 + len(payload), rtype, dtype) + payload


def _str(s: str) -> bytes:
    b = s.encode("ascii")
    return b + (b"\x00" if len(b) % 2 else b"")


def write_gds(path: Path, cells: dict[str, dict], dbu_m: float = 1e-9) -> None:
    """cells: name -> {"rects": {(layer, datatype): [(x0, y0, x1, y1), ...]}, "refs": [cell names]}; coordinates in
    database units (1 nm by default)."""
    out = [_rec(0x00, 2, struct.pack(">h", 600)), _rec(0x01, 2, struct.pack(">12h", *([2026, 1, 1, 0, 0, 0] * 2))),
           _rec(0x02, 6, _str("lib")), _rec(0x03, 5, _real8(dbu_m / 1e-6) + _real8(dbu_m))]
    for name, c in cells.items():
        out += [_rec(0x05, 2, struct.pack(">12h", *([2026, 1, 1, 0, 0, 0] * 2))), _rec(0x06, 6, _str(name))]
        for (layer, dt), rects in c.get("rects", {}).items():
            for x0, y0, x1, y1 in rects:
                xy = [x0, y0, x1, y0, x1, y1, x0, y1, x0, y0]
                out += [_rec(0x08, 0), _rec(0x0D, 2, struct.pack(">h", layer)), _rec(0x0E, 2, struct.pack(">h", dt)),
                        _rec(0x10, 3, struct.pack(f">{len(xy)}i", *xy)), _rec(0x11, 0)]
        for ref in c.get("refs", []):
            out += [_rec(0x0A, 0), _rec(0x12, 6, _str(ref)), _rec(0x10, 3, struct.pack(">2i", 0, 0)), _rec(0x11, 0)]
        out.append(_rec(0x07, 0))
    out.append(_rec(0x04, 0))
    path.write_bytes(b"".join(out))


def good_gds(path: Path, pdk: str, lef_text: str, top: str = TOP, extra_layers=(), top_name: str | None = None,
             skip_pins=(), child: str = "std_cell") -> None:
    """A GDS the profile checks accept: pin shapes of every LEF port on the pin layer of the top cell, one placed child."""
    tech = tt.TECHS[pdk]
    lef = parse_lef(lef_text, top)
    rects: dict[tuple[int, int], list] = {}
    for name, pin in lef.pins.items():
        if name in skip_pins:
            continue
        for layer, lx, by, rx, ty in pin.ports:
            rects.setdefault(tech.pin_gds_layer[layer], []).append((lx, by, rx, ty))
    for gl in extra_layers:
        rects.setdefault(gl, []).append((0, 0, 100, 100))
    write_gds(path, {child: {"rects": {(1, 0): [(0, 0, 10, 10)]}},
                     top_name or top: {"rects": rects, "refs": [child]}})


def fake_run(build: Path, pdk: str, *, gds: bool = True) -> Path:
    """build/runs/icflow with the final views the profile reads, from the fixtures (real LEF and powered netlist
    of the counter example, the Yosys header ports)."""
    run = build / "runs" / "icflow"
    for sub in ("final/lef", "final/pnl", "final/gds", "05-yosys-jsonheader"):
        (run / sub).mkdir(parents=True, exist_ok=True)
    src = FIX / pdk
    shutil.copyfile(src / f"{TOP}.lef", run / "final/lef" / f"{TOP}.lef")
    shutil.copyfile(src / f"{TOP}.pnl.v", run / "final/pnl" / f"{TOP}.pnl.v")
    shutil.copyfile(src / "ports.json", run / "05-yosys-jsonheader" / f"{TOP}.h.json")
    if gds:
        good_gds(run / "final/gds" / f"{TOP}.gds", pdk, (src / f"{TOP}.lef").read_text())
    return run


def ports_json(**changes) -> dict:
    """The fixture ports; a change maps a port name to a replacement dict or None (remove)."""
    data = json.loads((FIX / "sky130A" / "ports.json").read_text())
    ports = data["modules"][TOP]["ports"]
    for k, v in changes.items():
        if v is None:
            ports.pop(k)
        else:
            ports[k] = v
    return data
