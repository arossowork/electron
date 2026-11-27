"""The result of a thermal run: the maps, the numbers per block, the verdict. `thermal.json` is the contract with the UI
(schema 1); see docs/chip-flow.md, "Optional stage: thermal analysis", for every field. Pure functions of their inputs."""

from __future__ import annotations

import numpy as np

from .grid import Box, Model
from .model import Study

SCHEMA = 1
DEFAULT_OUT_PX = 128
MAX_OUT_PX = 256


def _pixels(m: Model, out_px: int) -> tuple[np.ndarray, np.ndarray]:
    lx, ly = float(m.xl[-1]), float(m.yl[-1])
    out_px = max(1, min(out_px, MAX_OUT_PX, 2 * max(m.nx, m.ny)))       # no finer than twice the grid: more pixels carry no news
    nxo = out_px if lx >= ly else max(1, round(out_px * lx / ly))
    nyo = out_px if ly >= lx else max(1, round(out_px * ly / lx))
    return np.linspace(0.0, lx, nxo + 1), np.linspace(0.0, ly, nyo + 1)


def _span(lines: np.ndarray, px: np.ndarray) -> list[tuple[int, int]]:
    """For every pixel the first and last cell that overlap it."""
    tol = 1e-9 * float(lines[-1])          # a pixel edge on a cell edge must not pull in the neighbour cell (round-off)
    lo = np.searchsorted(lines, px[:-1] + tol, side="right") - 1
    hi = np.searchsorted(lines, px[1:] - tol, side="left") - 1
    lo = np.clip(lo, 0, len(lines) - 2)
    hi = np.clip(hi, lo, len(lines) - 2)
    return list(zip(lo.tolist(), hi.tolist(), strict=True))


def raster_max(a: np.ndarray, xl: np.ndarray, yl: np.ndarray, px: np.ndarray, py: np.ndarray) -> np.ndarray:
    """a[ny, nx] on the grid to a regular raster; each pixel takes the maximum of the cells under it (the hottest spot of a
    pixel is never lost by the down-sampling)."""
    cols = np.stack([a[:, lo:hi + 1].max(axis=1) for lo, hi in _span(xl, px)], axis=1)       # (ny, nxo)
    return np.stack([cols[lo:hi + 1].max(axis=0) for lo, hi in _span(yl, py)], axis=0)       # (nyo, nxo)


def _overlap(lines: np.ndarray, px: np.ndarray) -> np.ndarray:
    lo = np.maximum(px[:-1, None], lines[None, :-1])
    hi = np.minimum(px[1:, None], lines[None, 1:])
    return np.clip(hi - lo, 0.0, None)


def raster_density(p: np.ndarray, xl: np.ndarray, yl: np.ndarray, px: np.ndarray, py: np.ndarray) -> np.ndarray:
    """Power per cell p[ny, nx] (W) to a W/m2 raster: the power inside a pixel over its area (a cell's power is spread
    uniformly over the cell)."""
    dens = p / (np.diff(yl)[:, None] * np.diff(xl)[None, :])
    wx, wy = _overlap(xl, px), _overlap(yl, py)
    pix = np.diff(py)[:, None] * np.diff(px)[None, :]
    return (wy @ dens @ wx.T) / pix


def _round_list(a: np.ndarray, nd: int) -> list:
    return np.round(a, nd).tolist()


def _sig(a: np.ndarray, digits: int = 4) -> list:
    out = np.zeros_like(a)
    nz = a != 0
    mag = np.floor(np.log10(np.abs(a[nz])))
    scale = 10.0 ** (digits - 1 - mag)
    out[nz] = np.round(a[nz] * scale) / scale
    return out.tolist()


def layer_entries(study: Study, m: Model, theta: np.ndarray, out_px: int) -> list[dict]:
    px, py = _pixels(m, out_px)
    t3 = theta.reshape(m.nz, m.ny, m.nx)
    q = m.power_vector().reshape(m.nz, m.ny, m.nx)
    z_of = {}
    z = 0.0
    for la in study.layers:
        z_of[la.name] = (z, z + la.thickness)
        z += la.thickness
    low_contrast = float(theta.max()) < 1.0
    out = []
    for name in m.layer_order:
        k0, k1 = m.layer_k[name]
        rise = raster_max(t3[k0:k1].max(axis=0), m.xl, m.yl, px, py)
        dens = raster_density(q[k0:k1].sum(axis=0), m.xl, m.yl, px, py) * 1e-6
        entry = {"name": name, "z_um": [round(z_of[name][0] * 1e6, 3), round(z_of[name][1] * 1e6, 3)],
                 "material": m.layer_mat[name], "nx": len(px) - 1, "ny": len(py) - 1,
                 "t_c": _round_list(rise + study.ambient_c, 2), "power_w_mm2": _sig(dens)}
        if low_contrast:
            entry["t_rise_c"] = _sig(rise, 4)       # extension: the maps in K above the ambient, for results under 1 K
        out.append(entry)
    return out


def _box_stats(m: Model, theta: np.ndarray, vol: np.ndarray, box: Box) -> tuple[float, float]:
    t3 = theta.reshape(m.nz, m.ny, m.nx)[box.sl]
    v = vol[box.sl]
    return float(t3.max()), float((t3 * v).sum() / v.sum())


def block_entries(study: Study, m: Model, theta: np.ndarray, peaks: dict[str, float] | None = None) -> list[dict]:
    vol = m.volume()
    out = []
    for b in m.boxes:
        t_max, t_avg = _box_stats(m, theta, vol, b)
        limit = b.limit_c if b.limit_c is not None else study.limit_c
        peak = (peaks or {}).get(b.name)
        t_hi = max(t_max + study.ambient_c, peak) if peak is not None else t_max + study.ambient_c
        e = {"name": b.name, "layer": b.layer, "rect_um": [round(v * 1e6, 3) for v in b.rect], "power_w": float(f"{b.power_w:.6g}"),
             "t_max_c": round(t_max + study.ambient_c, 4), "t_avg_c": round(t_avg + study.ambient_c, 4),
             "limit_c": limit, "ok": bool(t_hi <= limit)}
        if peak is not None:
            e["t_peak_c"] = round(peak, 4)           # extension: highest temperature over the transient
        out.append(e)
    return out


def hotspot(study: Study, m: Model, theta: np.ndarray) -> dict:
    flat = int(theta.argmax())
    k, rem = divmod(flat, m.ny * m.nx)
    j, i = divmod(rem, m.nx)
    layer = next((n for n in m.layer_order if m.layer_k[n][0] <= k < m.layer_k[n][1]), "")
    inside = [b for b in m.boxes if b.sl[0].start <= k < b.sl[0].stop and b.sl[1].start <= j < b.sl[1].stop
              and b.sl[2].start <= i < b.sl[2].stop]
    best = min(inside, key=lambda b: (b.sl[0].stop - b.sl[0].start) * (b.sl[1].stop - b.sl[1].start) * (b.sl[2].stop - b.sl[2].start),
               default=None)
    return {"x_um": round(float((m.xl[i] + m.xl[i + 1]) / 2) * 1e6, 3), "y_um": round(float((m.yl[j] + m.yl[j + 1]) / 2) * 1e6, 3),
            "layer": layer, "block": best.name if best else ""}


def verdict_of(blocks: list[dict], crosscheck: dict, extra_fail: list[str]) -> tuple[str, list[str]]:
    """PASS, FAIL, UNVERIFIED or ERROR and the reasons. A temperature over a limit is a FAIL whatever the cross-check says; two
    methods that disagree are a FAIL; a cross-check that did not run leaves the result UNVERIFIED (the flow's rule for a
    second method that is missing: inconclusive, never a pass); a cross-check that broke is an ERROR."""
    def hi(b: dict) -> float:
        return max(b["t_max_c"], b.get("t_peak_c", b["t_max_c"]))
    bad = [b for b in blocks if not b["ok"]]
    reasons = list(extra_fail)
    if bad:
        w = max(bad, key=lambda b: hi(b) - b["limit_c"])
        head = f"{w['name']}: {hi(w):.4g} C above the limit of {w['limit_c']:g} C"
        reasons.insert(0, head if len(bad) == 1 else f"{len(bad)} of {len(blocks)} blocks are above their limit; the worst is {head}")
    if reasons:
        return "FAIL", reasons
    st = crosscheck.get("status")
    if st == "disagree":
        return "FAIL", [f"the two methods disagree by {crosscheck['max_abs_diff_c']:.3g} C (tolerance {crosscheck['tolerance_c']:.3g} C)"]
    if st == "error":
        return "ERROR", [crosscheck.get("message", "the cross-check failed")]
    if st == "not_run":
        return "UNVERIFIED", [crosscheck.get("message", "the cross-check did not run")]
    return "PASS", []


def assemble(study: Study, m: Model, theta: np.ndarray, *, kind: str, crosscheck: dict, transient: dict | None, inputs: dict,
             energy_err: float, out_px: int = DEFAULT_OUT_PX, extra_fail: list[str] | None = None,
             extra: dict | None = None, peaks: dict[str, float] | None = None) -> dict:
    blocks = block_entries(study, m, theta, peaks)
    t_max = float(theta.max()) + study.ambient_c
    vol = m.volume()
    t_avg = float((theta.reshape(m.nz, m.ny, m.nx) * vol).sum() / vol.sum()) + study.ambient_c
    verdict, reasons = verdict_of(blocks, crosscheck, extra_fail or [])
    res = {"schema": SCHEMA, "kind": kind, "name": study.name, "ambient_c": study.ambient_c, "limit_c": study.limit_c,
           "verdict": verdict,
           "solver": {"method": "fv3d", "cells": [m.nx, m.ny, m.nz], "crosscheck": crosscheck, "energy_balance_rel_err": energy_err},
           "total_power_w": float(f"{m.total_power():.6g}"), "t_max_c": round(t_max, 4), "t_avg_c": round(t_avg, 4),
           "rise_max_c": float(f"{float(theta.max()):.6g}"),
           "hotspot": hotspot(study, m, theta), "extent_um": [round(float(m.xl[-1]) * 1e6, 3), round(float(m.yl[-1]) * 1e6, 3)],
           "layers": layer_entries(study, m, theta, out_px), "blocks": blocks, "transient": transient, "inputs": inputs,
           "reasons": reasons}
    if extra:
        res.update(extra)
    return res
