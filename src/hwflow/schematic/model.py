"""Parts, pins and orientations of the schematic writer (integer grid, see geom.py)."""

from __future__ import annotations

from dataclasses import dataclass, field

from .geom import DOWN, G, LEFT, RIGHT, UP, PinShape, Shape, box_at, out_dir, xf

Node = tuple[int, int]
HALF = G // 2


def nodes_in(x0: int, y0: int, x1: int, y1: int) -> set[Node]:
    """Grid nodes inside the closed box (geometry units)."""
    return {(i, j) for i in range(-((-x0) // G), x1 // G + 1) for j in range(-((-y0) // G), y1 // G + 1)}


@dataclass(eq=False)
class Pin:
    part: Part
    shape: PinShape
    net: str | None  # None: no net (a no-connect marker is drawn)
    role: str = ""  # wire | power | label | nc | single

    @property
    def num(self) -> str:
        return self.shape.number

    def __repr__(self) -> str:
        return f"{self.part.ref}.{self.num}"


@dataclass(frozen=True)
class Orient:
    rot: int
    mir: str | None
    pins: dict  # number -> (tip offset in geometry units, outward direction, on the grid)
    rect: tuple[int, int, int, int]  # body graphics, pin lines and tips, screen offsets in geometry units
    blocked: frozenset  # node offsets that wires and other parts keep out of (own tips and escapes excluded)


def _orient(shape: Shape, rot: int, mir: str | None) -> Orient:
    pins = {}
    blocked: set[Node] = set()
    free: set[Node] = set()
    for p in shape.pins:
        tx, ty = xf(p.x, p.y, rot, mir)
        d = out_dir(p.angle, rot, mir)
        on_grid = tx % G == 0 and ty % G == 0
        pins[p.number] = ((tx, ty), d, on_grid)
        ix, iy = xf(p.x + {0: 1, 90: 0, 180: -1, 270: 0}[p.angle] * p.length,
                    p.y + {0: 0, 90: 1, 180: 0, 270: -1}[p.angle] * p.length, rot, mir)
        x0, x1, y0, y1 = min(tx, ix), max(tx, ix), min(ty, iy), max(ty, iy)
        # a pin line keeps one grid step of clearance on both sides (the node between two pins 2 steps apart is out)
        if d[0]:
            blocked |= nodes_in(x0, y0 - G, x1, y1 + G)
        else:
            blocked |= nodes_in(x0 - G, y0, x1 + G, y1)
        if on_grid:
            free.add((tx // G, ty // G))
            free.add((tx // G + d[0], ty // G + d[1]))
    bx0 = by0 = bx1 = by1 = 0
    if shape.body:
        bx0, by0, bx1, by1 = box_at(shape.body, rot, mir)
        blocked |= nodes_in(bx0 - HALF, by0 - HALF, bx1 + HALF, by1 + HALF)
    fx0, fy0, fx1, fy1 = box_at(shape.box, rot, mir)
    # a tip may be shared with another pin of the same net at the same spot; keep own tips free
    blocked -= free
    return Orient(rot, mir, pins, (fx0, fy0, fx1, fy1), frozenset(blocked))


_CACHE: dict = {}


def orient_of(shape: Shape, rot: int, mir: str | None) -> Orient:
    key = (shape, rot, mir)
    o = _CACHE.get(key)
    if o is None:
        o = _CACHE[key] = _orient(shape, rot, mir)
    return o


SIDE = {RIGHT: "R", LEFT: "L", UP: "T", DOWN: "B"}


@dataclass(eq=False)
class Part:
    ref: str
    unit: int
    comp: object
    sym: dict
    shape: Shape
    group: str
    pins: list[Pin] = field(default_factory=list)
    sat: bool = False  # two-terminal part that hangs off a pin of another part
    rot: int = 0
    mir: str | None = None
    gx: int = 0  # origin in grid nodes
    gy: int = 0
    placed: bool = False

    @property
    def small(self) -> bool:
        """One or two visible pins on opposite sides, whatever the part is used for: its texts go beside it."""
        vis = [p for p in self.pins if not p.shape.hidden]
        if not 1 <= len(vis) <= 2 or len(vis) != len(self.pins):
            return False
        return len(vis) == 1 or self.out(vis[0]) == (-self.out(vis[1])[0], -self.out(vis[1])[1])

    @property
    def key(self) -> tuple[str, int]:
        return (self.ref, self.unit)

    @property
    def orient(self) -> Orient:
        return orient_of(self.shape, self.rot, self.mir)

    def set(self, rot: int, mir: str | None, gx: int, gy: int) -> None:
        self.rot, self.mir, self.gx, self.gy, self.placed = rot, mir, gx, gy, True

    def tip(self, pin: Pin) -> Node | None:
        """The pin tip as a grid node, None when the tip is off the 1.27 mm grid."""
        (tx, ty), _, ok = self.orient.pins[pin.num]
        return (self.gx + tx // G, self.gy + ty // G) if ok else None

    def tip_u(self, pin: Pin) -> tuple[int, int]:
        (tx, ty), _, _ = self.orient.pins[pin.num]
        return self.gx * G + tx, self.gy * G + ty

    def out(self, pin: Pin) -> tuple[int, int]:
        return self.orient.pins[pin.num][1]

    def escape(self, pin: Pin) -> Node | None:
        t = self.tip(pin)
        if t is None:
            return None
        d = self.out(pin)
        return (t[0] + d[0], t[1] + d[1])

    def rect_abs(self) -> tuple[int, int, int, int]:
        x0, y0, x1, y1 = self.orient.rect
        return (x0 + self.gx * G, y0 + self.gy * G, x1 + self.gx * G, y1 + self.gy * G)

    def blocked_abs(self) -> set[Node]:
        return {(self.gx + i, self.gy + j) for i, j in self.orient.blocked}

    def side(self, pin: Pin) -> str:
        return SIDE[self.out(pin)]
