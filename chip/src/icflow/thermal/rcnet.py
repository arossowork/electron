"""The second method: the same model as a thermal RC network that ngspice solves.

Analogy: temperature rise above the ambient is a voltage (V = K), heat flow a current (A = W), a thermal resistance an
ohm (K/W) and a heat capacity a farad (J/K). Every cell is a node; two neighbour cells are joined by the sum of their two
half-cell resistances; a boundary face is a resistor to ground (node 0, the ambient), with a current source of g * theta_ref for
a fixed-temperature face (the Norton form); a power is a current source into the node of its cell. `.op` gives the steady
state, `.tran` the transient (a heat capacity is a capacitor with a zero initial voltage).

This file does not use `solver.py`: the resistors are written from the geometry (`Model` lines, conductivities, heat
capacities) with their own loops, and ngspice solves them with its own sparse solver. Two assemblies and two solvers that
agree are the check; what both share is the grid and the material arrays (`grid.py`), which the analytic tests cover."""

from __future__ import annotations

import numpy as np

from .grid import Model

OPTIONS = ".options klu reltol=1e-9 abstol=1e-18 vntol=1e-12 gmin=1e-18 method=gear"


def _fmt(x: float) -> str:
    return f"{x:.12g}"


def node(m: Model, k: int, j: int, i: int) -> str:
    return f"n{(k * m.ny + j) * m.nx + i}"


def elements(m: Model) -> list[str]:
    """Resistors, boundary resistors and capacitors of the network (no sources)."""
    out: list[str] = []
    dx, dy, dz = m.dx, m.dy, m.dz
    nx, ny, nz = m.nx, m.ny, m.nz
    for k in range(nz):
        for j in range(ny):
            for i in range(nx):
                a = node(m, k, j, i)
                if i < nx - 1:
                    area = dy[j] * dz[k]
                    r = dx[i] / (2 * m.kx[k, j, i] * area) + dx[i + 1] / (2 * m.kx[k, j, i + 1] * area)
                    out.append(f"Rx{len(out)} {a} {node(m, k, j, i + 1)} {_fmt(r)}")
                if j < ny - 1:
                    area = dx[i] * dz[k]
                    r = dy[j] / (2 * m.ky[k, j, i] * area) + dy[j + 1] / (2 * m.ky[k, j + 1, i] * area)
                    out.append(f"Ry{len(out)} {a} {node(m, k, j + 1, i)} {_fmt(r)}")
                if k < nz - 1:
                    area = dx[i] * dy[j]
                    r = dz[k] / (2 * m.kz[k, j, i] * area) + dz[k + 1] / (2 * m.kz[k + 1, j, i] * area)
                    out.append(f"Rz{len(out)} {a} {node(m, k + 1, j, i)} {_fmt(r)}")
    gb = m.gb
    for k, j, i in zip(*np.nonzero(gb), strict=True):
        out.append(f"Rb{len(out)} {node(m, k, j, i)} 0 {_fmt(1.0 / gb[k, j, i])}")
    return out


def capacitors(m: Model) -> list[str]:
    cap = m.cv * m.volume()
    out = []
    for k in range(m.nz):
        for j in range(m.ny):
            for i in range(m.nx):
                out.append(f"C{len(out)} {node(m, k, j, i)} 0 {_fmt(cap[k, j, i])} ic=0")
    return out


def _flat_node(idx: int) -> str:
    return f"n{idx}"


def steady_deck(m: Model, q: np.ndarray, raw: str = "steady.raw") -> str:
    lines = ["* icflow thermal RC network, steady state (V = K above the ambient, A = W)", *elements(m)]
    gbt = m.gbt.ravel()
    for idx in np.nonzero(q)[0]:
        lines.append(f"Ip{idx} 0 {_flat_node(int(idx))} {_fmt(float(q[idx]))}")
    for idx in np.nonzero(gbt)[0]:
        lines.append(f"Id{idx} 0 {_flat_node(int(idx))} {_fmt(float(gbt[idx]))}")
    lines += [OPTIONS, ".control", "op", "set filetype=ascii", f"write {raw} all", ".endc", ".end"]
    return "\n".join(lines) + "\n"


def transient_deck(m: Model, sources, duration: float, probes: list[int], theta0: float = 0.0, raw: str = "tran.raw") -> str:
    """`sources`: the Source objects of the model. A source with a profile gets a voltage node driven by the PWL profile and a
    behavioural current source per cell; the others are plain DC sources. `theta0`: initial rise of every node, K."""
    lines = ["* icflow thermal RC network, transient (V = K above the ambient, A = W)", *elements(m)]
    for c in capacitors(m):
        lines.append(c.replace("ic=0", f"ic={_fmt(theta0)}"))
    gbt = m.gbt.ravel()
    for idx in np.nonzero(gbt)[0]:
        lines.append(f"Id{idx} 0 {_flat_node(int(idx))} {_fmt(float(gbt[idx]))}")
    for s_n, s in enumerate(sources):
        if not s.power_w:
            continue
        if s.profile:
            pts = " ".join(f"{_fmt(t)} {_fmt(f)}" for t, f in _pwl(s.profile))
            lines.append(f"Vs{s_n} sig{s_n} 0 PWL({pts})")
            for idx, w in zip(s.idx, s.weights, strict=True):
                lines.append(f"Bp{s_n}_{idx} 0 {_flat_node(int(idx))} I={_fmt(float(s.power_w * w))}*v(sig{s_n})")
        else:
            for idx, w in zip(s.idx, s.weights, strict=True):
                lines.append(f"Ip{s_n}_{idx} 0 {_flat_node(int(idx))} {_fmt(float(s.power_w * w))}")
    lines.append(OPTIONS + " reltol=1e-5")
    save = " ".join(f"v({_flat_node(p)})" for p in probes)
    lines += [f".save {save}", f".tran {_fmt(duration / 1000)} {_fmt(duration)} 0 {_fmt(duration / 300)} uic",
              ".control", "run", "set filetype=ascii", f"write {raw} all", ".endc", ".end"]
    return "\n".join(lines) + "\n"


def _pwl(profile) -> list[tuple[float, float]]:
    """The profile as a SPICE PWL list that starts at t = 0 (the first factor holds before the first point)."""
    pts = list(profile)
    if pts[0][0] > 0:
        pts.insert(0, (0.0, pts[0][1]))
    return pts


def parse_raw(text: str) -> dict[str, np.ndarray]:
    """Variables of an ASCII ngspice raw file as {name: values over the points}."""
    lines = text.splitlines()
    names: list[str] = []
    npoints = 0
    it = iter(range(len(lines)))
    start = None
    for n in it:
        ln = lines[n]
        if ln.startswith("No. Points:"):
            npoints = int(ln.split(":")[1])
        elif ln.startswith("Variables:"):
            m = n + 1
            while not lines[m].startswith("Values:"):
                parts = lines[m].split()
                names.append(parts[1])
                m += 1
            start = m + 1
            break
    if start is None or not names or npoints < 1:
        raise ValueError("no data in the ngspice output")
    nv = len(names)
    vals = np.empty((npoints, nv))
    row = 0
    n = start
    while row < npoints and n < len(lines):
        first = lines[n].split()
        if not first:                       # a blank line between two points
            n += 1
            continue
        vals[row, 0] = float(first[1])
        for v in range(1, nv):
            n += 1
            while not lines[n].split():
                n += 1
            vals[row, v] = float(lines[n].split()[0])
        n += 1
        row += 1
    if row != npoints:
        raise ValueError("the ngspice output is incomplete")
    return {name: vals[:, i] for i, name in enumerate(names)}
