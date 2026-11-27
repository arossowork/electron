"""The thermal model as plain data: layers (slabs stacked in z), blocks (rectangles with power), boundary faces, an optional
transient and named cases. Everything in SI units (metres, watts, seconds, kelvin, degrees C for temperatures). The loaders
(`study.py` for a package study, `chipmodel.py` for a chip build) turn a YAML file or a build into a `Study`; `grid.py` and
`solver.py` turn a `Study` into numbers."""

from __future__ import annotations

from dataclasses import dataclass, field

from .materials import Material

FACES = ("top", "bottom", "xmin", "xmax", "ymin", "ymax")
HEAT_AT = ("volume", "top", "bottom")
DEFAULT_AMBIENT_C = 25.0
DEFAULT_LIMIT_C = 105.0      # junction limit of commercial and industrial silicon (JEDEC Tj,max 105 to 125 C); override it


@dataclass(frozen=True)
class StackElement:
    """One slice of a stack of dies inside a layer (bottom to top)."""
    name: str
    thickness: float
    material: Material
    power_w: float = 0.0
    limit_c: float | None = None
    k_note: str = ""


@dataclass(frozen=True)
class Layer:
    name: str
    thickness: float
    material: Material
    rect: tuple[float, float, float, float] | None = None    # None: the layer covers the whole extent
    fill: Material | None = None                              # outside `rect`; default air
    cells: int | None = None                                  # z cells; None: from the thickness


@dataclass(frozen=True)
class Block:
    name: str
    layer: str
    rect: tuple[float, float, float, float]
    power_w: float = 0.0
    heat_at: str = "volume"                  # where the power is released inside the layer: volume, top or bottom face
    material: Material | None = None         # replaces the layer material inside the rectangle
    limit_c: float | None = None
    profile: tuple[tuple[float, float], ...] | None = None    # (time s, factor of power_w), linear in between
    stack: tuple[StackElement, ...] = ()     # dies stacked from the bottom of the layer; then `power_w` must be 0
    dx: float | None = None                  # lateral cell size inside the rectangle
    tag: str = ""                            # where the figures come from (free text, shown in the report notes)


@dataclass(frozen=True)
class PowerMap:
    """A raster of power (W per pixel) on a layer; a chip build gives the power of its instances this way."""
    name: str
    layer: str
    x_edges: tuple[float, ...]               # pixel edges in x, metres, increasing
    y_edges: tuple[float, ...]
    watts: tuple[tuple[float, ...], ...]     # [row (y)][column (x)]
    heat_at: str = "volume"
    limit_c: float | None = None


@dataclass(frozen=True)
class Face:
    """A boundary condition on a face of the domain. kind: `h` W/(m2 K) to the ambient, `r` total K/W of the covered area to
    the ambient, `t` a fixed temperature (C)."""
    kind: str
    value: float
    rect: tuple[float, float, float, float] | None = None   # lateral region of the face it covers; None: the whole face


@dataclass(frozen=True)
class Transient:
    duration_s: float
    t_first_s: float | None = None           # first time step; None: duration / 1e5
    per_octave: int = 4                      # steps per doubling of the time step
    initial_c: float | None = None           # None: ambient


@dataclass(frozen=True)
class Case:
    name: str
    description: str = ""
    transient: bool = True                          # False: no transient in this case
    blocks: dict = field(default_factory=dict)      # block (or stack element "block.element") -> {power_w, limit_c, ...}
    layers: dict = field(default_factory=dict)      # layer -> {k_w_mk, k_xy_w_mk, k_z_w_mk, cv_j_m3k, material}
    faces: dict = field(default_factory=dict)       # "top[0]" -> {h_w_m2k | r_k_w | t_c}
    ambient_c: float | None = None


@dataclass(frozen=True)
class Target:
    """What a resistance search must meet: the blocks matching a pattern (all blocks when empty) at a limit (their own
    limit when None)."""
    title: str = ""
    match: tuple[str, ...] = ()
    limit_c: float | None = None


@dataclass(frozen=True)
class Search:
    """Find the largest value of a boundary resistance that still meets the limits."""
    face: str
    entry: int = 0
    lo: float = 1e-3
    hi: float = 100.0
    tol: float = 0.005                       # K/W
    cases: tuple[str, ...] = ()              # empty: every case
    targets: tuple[Target, ...] = ()         # empty: every block at its own limit
    max_cells: int = 30_000


@dataclass(frozen=True)
class Group:
    """Blocks reported together in the generated tables: the hottest of those whose name matches a pattern."""
    title: str
    match: tuple[str, ...]
    limits_c: tuple[float, ...] = ()


@dataclass(frozen=True)
class Report:
    groups: tuple[Group, ...] = ()
    times_s: tuple[float, ...] = ()          # times of the transient table; empty: decades of the duration


@dataclass
class Study:
    name: str
    kind: str                                # "package" or "chip"
    extent: tuple[float, float]              # metres (x, y)
    layers: tuple[Layer, ...]
    blocks: tuple[Block, ...] = ()
    power_maps: tuple[PowerMap, ...] = ()
    faces: dict = field(default_factory=dict)        # face name -> tuple[Face, ...]
    ambient_c: float = DEFAULT_AMBIENT_C
    limit_c: float = DEFAULT_LIMIT_C
    transient: Transient | None = None
    cases: tuple[Case, ...] = ()
    search: Search | None = None
    description: str = ""
    dx: float | None = None                  # lateral cell size; None: chosen from max_cells
    z_cell: float = 200e-6
    max_cells: int = 100_000
    crosscheck_max_cells: int = 12_000
    transient_max_cells: int = 20_000
    notes: list[str] = field(default_factory=list)
    source: str = ""
    report: Report | None = None
    crosscheck_transient_max_cells: int = 2_000     # ngspice spends milliseconds per node and step: the transient check runs on a small grid
