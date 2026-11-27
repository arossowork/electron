"""Finite-volume heat conduction on the rectilinear grid of `grid.py`: steady state and implicit transient.

Cell-centred unknowns, the temperature rise `theta` above the ambient. Between two neighbour cells the conductance is the
series of the two half cells (harmonic mean of the conductivities), which is exact for a layered stack. A face to the ambient
adds the half cell in series with the film (1/h). The matrix K is symmetric positive definite (every connected region has a path
to a face that loses heat; `solve` checks that) and is factorized once with SuperLU; the transient is a variable-step BDF2
(first step backward Euler) whose steps double every `per_octave` steps, so a power-on from microseconds to minutes takes tens of
factorizations, not thousands. No randomness anywhere: the same inputs give the same bits on the same platform."""

from __future__ import annotations

import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla

from .grid import Model, ModelError


def _links(m: Model):
    """(rows, cols, g) of the conductances between neighbour cells, one entry per link."""
    nz, ny, nx = m.nz, m.ny, m.nx
    flat = np.arange(nz * ny * nx).reshape(nz, ny, nx)
    dx, dy, dz = m.dx, m.dy, m.dz
    out = []
    if nx > 1:
        a = dy[None, :, None] * dz[:, None, None]
        g = a / (dx[None, None, :-1] / (2 * m.kx[:, :, :-1]) + dx[None, None, 1:] / (2 * m.kx[:, :, 1:]))
        out.append((flat[:, :, :-1].ravel(), flat[:, :, 1:].ravel(), g.ravel()))
    if ny > 1:
        a = dx[None, None, :] * dz[:, None, None]
        g = a / (dy[None, :-1, None] / (2 * m.ky[:, :-1, :]) + dy[None, 1:, None] / (2 * m.ky[:, 1:, :]))
        out.append((flat[:, :-1, :].ravel(), flat[:, 1:, :].ravel(), g.ravel()))
    if nz > 1:
        a = dx[None, None, :] * dy[None, :, None]
        g = a / (dz[:-1, None, None] / (2 * m.kz[:-1]) + dz[1:, None, None] / (2 * m.kz[1:]))
        out.append((flat[:-1].ravel(), flat[1:].ravel(), g.ravel()))
    return out


def assemble(m: Model) -> sp.csc_matrix:
    n = m.n
    rows, cols, vals = [], [], []
    diag = m.gb.ravel().copy()
    for a, b, g in _links(m):
        rows += [a, b, a, b]
        cols += [b, a, a, b]
        vals += [-g, -g, g, g]
    if not vals:          # a single cell has no links
        return sp.diags(diag, format="csc").tocsc()
    k = sp.coo_matrix((np.concatenate(vals), (np.concatenate(rows), np.concatenate(cols))), shape=(n, n)).tocsc()
    return (k + sp.diags(diag, format="csc")).tocsc()


def _lu(a: sp.csc_matrix):
    try:
        return spla.splu(a, permc_spec="MMD_AT_PLUS_A", diag_pivot_thresh=0.0, options={"SymmetricMode": True})
    except RuntimeError as e:
        raise ModelError(f"the conduction matrix is singular ({e}): a region has no path to a face that loses heat") from e


class Solver:
    """K theta = q for a model. Factorizes lazily and keeps the factors."""

    def __init__(self, m: Model):
        self.m = m
        self.K = assemble(m)
        self.C = (m.cv * m.volume()).ravel()
        self._lu_steady = None
        self._q_base = None

    def steady(self, q: np.ndarray | None = None) -> np.ndarray:
        if self._lu_steady is None:
            self._lu_steady = _lu(self.K)
        if q is None:
            q = self.m.power_vector()
        theta = self._lu_steady.solve(q + self.m.gbt.ravel())
        if not np.isfinite(theta).all():
            raise ModelError("the steady solution is not finite: a region has no path to a face that loses heat")
        return theta

    def heat_out(self, theta: np.ndarray) -> float:
        """Power leaving through the boundary faces, W (equals the power in at steady state)."""
        return float((self.m.gb.ravel() * theta - self.m.gbt.ravel()).sum())

    def transient(self, times: np.ndarray, theta0: np.ndarray, observe, source_scale=None) -> np.ndarray:
        """Integrate from theta0 at t = 0 over the increasing `times` (they define the steps). `source_scale(t)` returns a dict
        source name -> factor for the power; `observe(i, t, theta)` is called after each step. Returns the last theta."""
        m = self.m
        if len(times) == 0:
            return theta0
        th_prev, th = None, theta0.copy()
        cache: dict[float, object] = {}
        gbt = m.gbt.ravel()
        steps = np.diff(np.concatenate([[0.0], times]))
        for n, t in enumerate(times):
            dt = float(steps[n])
            scale = source_scale(float(t)) if source_scale else None
            f = m.power_vector(scale) + gbt
            if th_prev is None:
                a0 = 1.0 / dt
                rhs = f + self.C * (th * a0)
            else:
                w = dt / float(steps[n - 1])
                a0 = (1 + 2 * w) / (1 + w) / dt
                a1 = -(1 + w) / dt
                a2 = w * w / (1 + w) / dt
                rhs = f - self.C * (a1 * th + a2 * th_prev)
            key = round(a0, 14 - int(np.floor(np.log10(a0))) if a0 > 0 else 14)
            lu = cache.get(key)
            if lu is None:
                if len(cache) > 6:
                    cache.clear()
                lu = cache[key] = _lu(self.K + sp.diags(self.C * a0, format="csc"))
            nxt = lu.solve(rhs)
            th_prev, th = th, nxt
            observe(n, float(t), th)
        return th


def time_plan(duration: float, t_first: float, per_octave: int = 4) -> np.ndarray:
    """Step end times: the first step is `t_first`; the step doubles every `per_octave` steps; the last one lands on
    `duration`."""
    t, dt, times, count = 0.0, t_first, [], 0
    while t < duration * (1 - 1e-12):
        step = dt
        if duration - (t + dt) < 0.5 * dt:
            step = duration - t
        t += step
        times.append(t)
        count += 1
        if count % per_octave == 0:
            dt *= 2.0
    times[-1] = duration
    return np.array(times)
