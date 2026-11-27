"""From a `Study` to a rectilinear grid with material properties, heat sources and boundary conductances.

The grid is a tensor product of three lists of lines: the lines of x and y hold every edge of a block, a layer rectangle, a
power map pixel and a boundary rectangle, so every region is a whole number of cells; the lines of z hold every layer
interface and every interface inside a die stack. The cell size follows from the YAML (`grid:`) and from `max_cells`, never from
the machine, so the same file gives the same grid and the same numbers. Arrays are indexed [k (z), j (y), i (x)] and flattened
in that order (C order)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .materials import MATERIALS, Material
from .model import PowerMap, Study

EPS = 1e-9                    # metres: edges closer than this are one edge
MAX_Z_PER_INTERVAL = 6


class ModelError(ValueError):
    """The study cannot be turned into a grid (a message for the user)."""


@dataclass
class Source:
    """Heat released in a set of cells: `weights` sum to 1; the power of a cell is power_w * weight."""
    name: str
    idx: np.ndarray
    weights: np.ndarray
    power_w: float
    profile: tuple | None = None


@dataclass
class Box:
    """A region that the result reports: temperature maximum and mean, power, limit."""
    name: str
    layer: str
    rect: tuple[float, float, float, float]
    sl: tuple[slice, slice, slice]
    power_w: float
    limit_c: float | None
    z: tuple[float, float]


@dataclass
class Model:
    xl: np.ndarray
    yl: np.ndarray
    zl: np.ndarray
    kx: np.ndarray
    ky: np.ndarray
    kz: np.ndarray
    cv: np.ndarray
    gb: np.ndarray                 # conductance of each cell to its boundary reference, W/K
    gbt: np.ndarray                # gb * reference rise above the ambient (the right side of the Dirichlet faces)
    sources: list[Source]
    boxes: list[Box]
    layer_k: dict[str, tuple[int, int]]
    layer_mat: dict[str, str]
    layer_order: list[str]
    notes: list[str] = field(default_factory=list)

    @property
    def nx(self) -> int:
        return len(self.xl) - 1

    @property
    def ny(self) -> int:
        return len(self.yl) - 1

    @property
    def nz(self) -> int:
        return len(self.zl) - 1

    @property
    def n(self) -> int:
        return self.nx * self.ny * self.nz

    @property
    def dx(self) -> np.ndarray:
        return np.diff(self.xl)

    @property
    def dy(self) -> np.ndarray:
        return np.diff(self.yl)

    @property
    def dz(self) -> np.ndarray:
        return np.diff(self.zl)

    def volume(self) -> np.ndarray:
        return self.dz[:, None, None] * self.dy[None, :, None] * self.dx[None, None, :]

    def power_vector(self, scale: dict[str, float] | None = None) -> np.ndarray:
        """Power of every cell, W, flattened. `scale` maps a source name to a factor (default 1)."""
        q = np.zeros(self.n)
        for s in self.sources:
            f = 1.0 if scale is None else scale.get(s.name, 1.0)
            if f and s.power_w:
                np.add.at(q, s.idx, s.power_w * f * s.weights)
        return q

    def total_power(self) -> float:
        return float(sum(s.power_w for s in self.sources))


def _snap(v: float) -> float:
    return round(v / EPS) * EPS


GRADE = 0.4      # cell size grows by this much per unit of distance from a region with a fine cell size (ratio about 1.4)


def axis_lines(edges: list[float], length: float, dx_default: float, fines: list[tuple[float, float, float]]) -> np.ndarray:
    """Lines of one lateral axis. Every given edge is a line. Between them the cells are as large as `dx_default`, but next to a
    region that asks for a finer size `h` (`fines`: lo, hi, h) they are `h` inside it and grow with the distance from it
    (h + GRADE * distance), so a small hot block has small cells around it and the cells grow smoothly away from it."""
    pts = sorted({_snap(e) for e in [0.0, length, *edges] if -EPS <= e <= length + EPS})

    def size(x: float) -> float:
        h = dx_default
        for lo, hi, fh in fines:
            d = max(lo - x, x - hi, 0.0)
            h = min(h, fh + GRADE * d)
        return h

    lines = [pts[0]]
    x = pts[0]
    while x < pts[-1] - EPS:
        h = size(x)
        nxt = next(p for p in pts if p > x + EPS)
        cand = x + h
        x = nxt if cand >= nxt - 0.3 * h else cand
        lines.append(x)
    return np.array(lines)


def _layer_z(study: Study) -> tuple[np.ndarray, dict[str, tuple[int, int]], dict[str, tuple[float, float]]]:
    zl = [0.0]
    layer_k: dict[str, tuple[int, int]] = {}
    z_of: dict[str, tuple[float, float]] = {}
    z0 = 0.0
    for layer in study.layers:
        z1 = z0 + layer.thickness
        inner = {_snap(z0), _snap(z1)}
        for b in study.blocks:
            if b.layer == layer.name and b.stack:
                acc = z0
                for el in b.stack:
                    acc += el.thickness
                    if acc > z1 + EPS:
                        raise ModelError(f"block {b.name}: the stack is {acc - z0 + 0:.6g} m thick but layer {layer.name} is "
                                         f"{layer.thickness:.6g} m thick")
                    inner.add(_snap(acc))
        pts = sorted(inner)
        k0 = len(zl) - 1
        for a, c in zip(pts, pts[1:], strict=False):
            if c - a < EPS:
                continue
            multi = len(pts) > 2
            n = layer.cells if (layer.cells and not multi) else max(1, min(MAX_Z_PER_INTERVAL, math.ceil((c - a) / study.z_cell - 1e-9)))
            zl += [a + (c - a) * m / n for m in range(1, n)] + [c]
        layer_k[layer.name] = (k0, len(zl) - 1)
        z_of[layer.name] = (z0, z1)
        z0 = z1
    return np.array(zl), layer_k, z_of


def _idx(lines: np.ndarray, v: float) -> int:
    i = int(np.abs(lines - v).argmin())
    if abs(lines[i] - v) > 1e-7:
        raise ModelError(f"internal: {v} is not a grid line")
    return i


def _region(xl, yl, rect) -> tuple[slice, slice]:
    x0, y0, x1, y1 = rect
    return slice(_idx(yl, y0), _idx(yl, y1)), slice(_idx(xl, x0), _idx(xl, x1))


def _paint(arrs, sl, m: Material) -> None:
    kx, ky, kz, cv = arrs
    kx[sl] = m.k_xy
    ky[sl] = m.k_xy
    kz[sl] = m.k_z
    cv[sl] = m.cv


def decimate(pm: PowerMap, f: int) -> PowerMap:
    """The power map with every f x f pixels merged (their power added); the grid of a coarse model cannot keep every pixel."""
    if f <= 1:
        return pm
    w = np.array(pm.watts)
    ny, nx = w.shape
    gy, gx = -(-ny // f), -(-nx // f)
    padded = np.zeros((gy * f, gx * f))
    padded[:ny, :nx] = w
    merged = padded.reshape(gy, f, gx, f).sum(axis=(1, 3))
    xe = tuple(pm.x_edges[i] for i in range(0, nx, f)) + (pm.x_edges[-1],)
    ye = tuple(pm.y_edges[i] for i in range(0, ny, f)) + (pm.y_edges[-1],)
    return PowerMap(pm.name, pm.layer, xe, ye, tuple(tuple(float(v) for v in row) for row in merged), pm.heat_at, pm.limit_c)


def build(study: Study, max_cells: int | None = None) -> Model:
    """Grid, properties, sources and boundary of a study. Cells beyond `max_cells` make the lateral cell size grow (by 25 %
    per try) until the grid fits; the note says so."""
    lx, ly = study.extent
    if not (lx > 0 and ly > 0) or not study.layers:
        raise ModelError("the study needs an extent and at least one layer")
    limit = max_cells or study.max_cells
    zl, layer_k, z_of = _layer_z(study)
    nz = len(zl) - 1
    xe: list[float] = []
    ye: list[float] = []

    def add(rect):
        xe.extend([rect[0], rect[2]])
        ye.extend([rect[1], rect[3]])

    fines: list[tuple[tuple[float, float, float, float], float | None]] = []
    for layer in study.layers:
        if layer.rect:
            add(layer.rect)
    for b in study.blocks:
        add(b.rect)
        fines.append((b.rect, b.dx))
    for specs in study.faces.values():
        for f in specs:
            if f.rect:
                add(f.rect)
    base = study.dx if study.dx else max(lx, ly) / 50.0
    notes: list[str] = []
    for attempt in range(40):
        dxd = base * 1.25 ** attempt

        def fine_for(axis: int):
            out = []
            for rect, bdx in fines:
                lo, hi = (rect[0], rect[2]) if axis == 0 else (rect[1], rect[3])
                size = min(rect[2] - rect[0], rect[3] - rect[1])
                out.append((lo, hi, max(bdx if bdx else size / 4.0, 1e-9) * 1.25 ** attempt))
            return out
        f = max(1, int(1.25 ** attempt))
        maps = [decimate(pm, f) for pm in study.power_maps]
        xl = axis_lines(xe + [v for pm in maps for v in pm.x_edges], lx, dxd, fine_for(0))
        yl = axis_lines(ye + [v for pm in maps for v in pm.y_edges], ly, dxd, fine_for(1))
        if (len(xl) - 1) * (len(yl) - 1) * nz <= limit:
            break
    else:
        raise ModelError(f"no grid with at most {limit} cells for this study")
    if attempt:
        notes.append(f"the grid was coarsened {attempt} times (cell size x{1.25 ** attempt:.2f}) to stay within max_cells = {limit}")
    nx, ny = len(xl) - 1, len(yl) - 1

    kx = np.empty((nz, ny, nx))
    ky = np.empty((nz, ny, nx))
    kz = np.empty((nz, ny, nx))
    cv = np.empty((nz, ny, nx))
    arrs = (kx, ky, kz, cv)
    air = MATERIALS["air"]
    for layer in study.layers:
        k0, k1 = layer_k[layer.name]
        if layer.rect is None:
            _paint(arrs, (slice(k0, k1), slice(None), slice(None)), layer.material)
        else:
            _paint(arrs, (slice(k0, k1), slice(None), slice(None)), layer.fill or air)
            sj, si = _region(xl, yl, layer.rect)
            _paint(arrs, (slice(k0, k1), sj, si), layer.material)
    for b in study.blocks:
        k0, k1 = layer_k[b.layer]
        sj, si = _region(xl, yl, b.rect)
        if b.stack:
            z = z_of[b.layer][0]
            for el in b.stack:
                ka, kb = _idx(zl, z), _idx(zl, z + el.thickness)
                _paint(arrs, (slice(ka, kb), sj, si), el.material)
                z += el.thickness
        elif b.material is not None:
            _paint(arrs, (slice(k0, k1), sj, si), b.material)

    vol = np.diff(zl)[:, None, None] * np.diff(yl)[None, :, None] * np.diff(xl)[None, None, :]
    area_xy = np.diff(yl)[:, None] * np.diff(xl)[None, :]
    sources: list[Source] = []
    boxes: list[Box] = []
    flat = np.arange(nz * ny * nx).reshape(nz, ny, nx)

    def weights_for(sl, heat_at: str) -> tuple[np.ndarray, np.ndarray]:
        ks, js, is_ = sl
        if heat_at == "top":
            ks = slice(ks.stop - 1, ks.stop)
        elif heat_at == "bottom":
            ks = slice(ks.start, ks.start + 1)
        idx = flat[ks, js, is_].ravel()
        w = vol[ks, js, is_].ravel()
        return idx, w / w.sum()

    for b in study.blocks:
        k0, k1 = layer_k[b.layer]
        sj, si = _region(xl, yl, b.rect)
        if b.stack:
            z = z_of[b.layer][0]
            for el in b.stack:
                ka, kb = _idx(zl, z), _idx(zl, z + el.thickness)
                sl = (slice(ka, kb), sj, si)
                name = f"{b.name}.{el.name}"
                boxes.append(Box(name, b.layer, b.rect, sl, el.power_w, el.limit_c if el.limit_c is not None else b.limit_c, (z, z + el.thickness)))
                if el.power_w:
                    idx, w = weights_for(sl, "volume")
                    sources.append(Source(name, idx, w, el.power_w, b.profile))
                z += el.thickness
        else:
            sl = (slice(k0, k1), sj, si)
            if b.power_w or b.limit_c is not None:
                boxes.append(Box(b.name, b.layer, b.rect, sl, b.power_w, b.limit_c, z_of[b.layer]))
            if b.power_w:
                idx, w = weights_for(sl, b.heat_at)
                sources.append(Source(b.name, idx, w, b.power_w, b.profile))
    for pm in maps:
        k0, k1 = layer_k[pm.layer]
        watts = np.array(pm.watts, dtype=float)
        px, py = np.array(pm.x_edges), np.array(pm.y_edges)
        cx = (xl[:-1] + xl[1:]) / 2
        cy = (yl[:-1] + yl[1:]) / 2
        ix = np.clip(np.searchsorted(px, cx) - 1, 0, len(px) - 2)
        iy = np.clip(np.searchsorted(py, cy) - 1, 0, len(py) - 2)
        inside = ((cx >= px[0]) & (cx <= px[-1]))[None, :] & ((cy >= py[0]) & (cy <= py[-1]))[:, None]
        # power of a thermal cell: its share of the pixel it lies in (cells never straddle a pixel edge: the edges are grid lines)
        pix_area = (np.diff(py)[:, None] * np.diff(px)[None, :])[np.ix_(iy, ix)]
        lateral = np.where(inside, watts[np.ix_(iy, ix)] * area_xy / pix_area, 0.0)
        ks = slice(k0, k1)
        if pm.heat_at == "top":
            ks = slice(k1 - 1, k1)
        elif pm.heat_at == "bottom":
            ks = slice(k0, k0 + 1)
        w3 = lateral[None, :, :] * (np.diff(zl)[ks, None, None] / np.diff(zl)[ks].sum())
        idx = flat[ks].ravel()
        total = float(w3.sum())
        if total > 0:
            sources.append(Source(pm.name, idx, (w3 / total).ravel(), total))
        rect = (pm.x_edges[0], pm.y_edges[0], pm.x_edges[-1], pm.y_edges[-1])
        sj, si = _region(xl, yl, rect)
        boxes.append(Box(pm.name, pm.layer, rect, (slice(k0, k1), sj, si), total, pm.limit_c, z_of[pm.layer]))

    gb = np.zeros((nz, ny, nx))
    gbt = np.zeros((nz, ny, nx))
    dzs, dys, dxs = np.diff(zl), np.diff(yl), np.diff(xl)
    cxs, cys = (xl[:-1] + xl[1:]) / 2, (yl[:-1] + yl[1:]) / 2
    for face, specs in study.faces.items():
        if face in ("top", "bottom"):
            k = nz - 1 if face == "top" else 0
            area = area_xy
            half = dzs[k] / 2.0 / kz[k]
            gview, tview = gb[k], gbt[k]
            cxx, cyy = cxs[None, :], cys[:, None]
        else:
            if any(f.rect for f in specs):
                raise ModelError(f"face {face}: a rectangle is only for top and bottom")
            if face in ("xmin", "xmax"):
                i = 0 if face == "xmin" else nx - 1
                area = dzs[:, None] * dys[None, :]
                half = dxs[i] / 2.0 / kx[:, :, i]
                gview, tview = gb[:, :, i], gbt[:, :, i]
            else:
                j = 0 if face == "ymin" else ny - 1
                area = dzs[:, None] * dxs[None, :]
                half = dys[j] / 2.0 / ky[:, j, :]
                gview, tview = gb[:, j, :], gbt[:, j, :]
            cxx = cyy = None
        for f in specs:
            if f.rect is None or cxx is None:
                mask = np.ones_like(area, dtype=bool)
            else:
                mask = (cxx > f.rect[0]) & (cxx < f.rect[2]) & (cyy > f.rect[1]) & (cyy < f.rect[3])
            if not mask.any():
                raise ModelError(f"face {face}: the rectangle covers no cell")
            if f.kind == "t":
                g = area / half
                th = f.value - study.ambient_c
            else:
                h = f.value if f.kind == "h" else 1.0 / (f.value * float(area[mask].sum()))
                g = area / (half + 1.0 / h)
                th = 0.0
            gview[mask] = g[mask]
            tview[mask] = (g * th)[mask]
    if not (gb > 0).any():
        raise ModelError("no boundary condition: give at least one face a way to lose heat (top, bottom or sides)")
    return Model(xl, yl, zl, kx, ky, kz, cv, gb, gbt, sources, boxes, layer_k, {la.name: la.material.name for la in study.layers},
                 [la.name for la in study.layers], notes)
