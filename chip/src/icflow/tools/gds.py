"""A small GDSII stream reader: cell names, the (layer, datatype) pairs each cell uses, and the polygons of chosen
layers. Plain Python, no tool. The format is the GDSII stream format release 6: records of a 2 byte length (header
included), a record type, a data type and the payload, big endian.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from pathlib import Path

# record types (GDSII release 6)
BGNSTR, STRNAME, ENDSTR = 0x05, 0x06, 0x07
BOUNDARY, PATH, SREF, AREF, TEXT, BOX, NODE = 0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x2D, 0x15
LAYER, DATATYPE, TEXTTYPE, BOXTYPE, NODETYPE, XY, ENDEL, SNAME, UNITS = 0x0D, 0x0E, 0x16, 0x2E, 0x2A, 0x10, 0x11, 0x12, 0x03
_SHAPE_TYPE_RECORD = {BOUNDARY: DATATYPE, PATH: DATATYPE, TEXT: TEXTTYPE, BOX: BOXTYPE, NODE: NODETYPE}


class GdsError(ValueError):
    pass


@dataclass
class GdsCell:
    name: str
    layers: set[tuple[int, int]] = field(default_factory=set)               # every layer/datatype of any element
    polygons: dict[tuple[int, int], list[list[tuple[int, int]]]] = field(default_factory=dict)   # kept layers only
    refs: set[str] = field(default_factory=set)                              # cells it places


@dataclass
class Gds:
    cells: dict[str, GdsCell]
    dbu_nm: float                      # size of one database unit in nanometers

    def top_cells(self) -> list[str]:
        """Cells no other cell places, in file order."""
        placed = {r for c in self.cells.values() for r in c.refs}
        return [n for n in self.cells if n not in placed]


def _real8(b: bytes) -> float:
    """GDSII 8 byte real: sign bit, 7 bit excess-64 exponent, 56 bit mantissa (base 16)."""
    sign = -1.0 if b[0] & 0x80 else 1.0
    exp = (b[0] & 0x7F) - 64
    mant = int.from_bytes(b[1:8], "big") / float(1 << 56)
    return sign * mant * 16.0 ** exp


def _str(b: bytes) -> str:
    return b.rstrip(b"\x00").decode("ascii", errors="replace")


def read_gds(path: str | Path, keep_polygons: set[tuple[int, int]] | frozenset = frozenset()) -> Gds:
    """Read a GDSII file. Polygons (BOUNDARY and BOX elements, database units) are kept only for the layer and
    datatype pairs in `keep_polygons`."""
    data = Path(path).read_bytes()
    cells: dict[str, GdsCell] = {}
    cur: GdsCell | None = None
    dbu_nm = 1.0
    elem: int | None = None
    layer = dtype = None
    xy: list[tuple[int, int]] = []
    pos, n = 0, len(data)
    while pos + 4 <= n:
        length, rtype = struct.unpack_from(">HB", data, pos)
        if length < 4 or pos + length > n:
            raise GdsError(f"{path}: broken record at byte {pos}")
        body = data[pos + 4:pos + length]
        pos += length
        if rtype == UNITS and len(body) == 16:
            dbu_nm = _real8(body[8:16]) * 1e9              # database unit in meters -> nanometers
        elif rtype == BGNSTR:
            cur = None
        elif rtype == STRNAME:
            cur = GdsCell(_str(body))
            cells[cur.name] = cur
        elif rtype == ENDSTR:
            cur = None
        elif rtype in _SHAPE_TYPE_RECORD:
            elem, layer, dtype, xy = rtype, None, None, []
        elif rtype in (SREF, AREF):
            elem = rtype
        elif rtype == LAYER and elem is not None:
            layer = struct.unpack(">h", body[:2])[0]
        elif elem in _SHAPE_TYPE_RECORD and rtype == _SHAPE_TYPE_RECORD[elem]:
            dtype = struct.unpack(">h", body[:2])[0]
        elif rtype == SNAME and cur is not None:
            cur.refs.add(_str(body))
        elif rtype == XY and elem in (BOUNDARY, BOX):
            xy = [struct.unpack_from(">ii", body, i) for i in range(0, len(body) - 7, 8)]
        elif rtype == ENDEL:
            if cur is not None and elem in _SHAPE_TYPE_RECORD and layer is not None and dtype is not None:
                cur.layers.add((layer, dtype))
                if elem in (BOUNDARY, BOX) and (layer, dtype) in keep_polygons and xy:
                    cur.polygons.setdefault((layer, dtype), []).append(list(xy))
            elem = None
    if not cells:
        raise GdsError(f"{path}: no cell in the stream")
    return Gds(cells, dbu_nm)


def point_in_polygon(x: float, y: float, poly: list[tuple[int, int]]) -> bool:
    """Even-odd rule; points on an edge count as inside."""
    inside = False
    m = len(poly)
    for i in range(m):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % m]
        if (x2 - x1) * (y - y1) == (y2 - y1) * (x - x1) and min(x1, x2) <= x <= max(x1, x2) and min(y1, y2) <= y <= max(y1, y2):
            return True
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside
