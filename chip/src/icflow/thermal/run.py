"""Run a thermal study: grid, steady state, optional transient, the ngspice cross-check, the verdict, the files.

`solve(study, opts)` is one case; `run_study(study, opts, out_dir)` runs the cases and the resistance search of a study file and
writes `thermal.json` (the first case), `cases/<name>/thermal.json`, and `REPORT.md`. A chip build calls `solve` with the study
that `chipmodel.py` makes and adds its own checks through `extra_fail`."""

from __future__ import annotations

import json
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np

from .. import settings
from ..tools.runner import Mount, ToolRunner, ToolUnavailable
from . import grid, output, rcnet
from . import tables as tables_mod
from .grid import Model, ModelError
from .model import Face, Study
from .solver import Solver, time_plan
from .study import apply_case

STEADY_TOL_PCT = 0.5          # the two methods agree within this share of the maximum temperature rise (steady state)
TRANSIENT_TOL_PCT = 1.0       # same, over the transient (ngspice picks its own time steps)
TOL_FLOOR_C = 1e-7            # K: below this the comparison is rounding noise
MAX_PROBES = 8


@dataclass
class Options:
    runner: ToolRunner | None = None
    crosscheck: bool = True
    work_dir: Path | None = None             # host folder for the ngspice decks (mounted as /work)
    out_px: int = output.DEFAULT_OUT_PX
    timeout_s: float | None = None
    keep_raw: bool = False
    transient_crosscheck: bool = True        # False: only the steady state is checked (ngspice needs about a minute per transient)


# ---- transient --------------------------------------------------------------------------------------------------

def _scale_fn(model: Model):
    profs = {s.name: (np.array([p[0] for p in s.profile]), np.array([p[1] for p in s.profile])) for s in model.sources if s.profile}
    if not profs:
        return None
    return lambda t: {n: float(np.interp(t, ts, fs)) for n, (ts, fs) in profs.items()}


def _box_index(model: Model, names: list[str]) -> dict[str, np.ndarray]:
    flat = np.arange(model.n).reshape(model.nz, model.ny, model.nx)
    return {b.name: flat[b.sl].ravel() for b in model.boxes if b.name in names}


def fv_transient(study: Study, model: Model, probes: list[int]) -> dict:
    tr = study.transient
    assert tr is not None
    s = Solver(model)
    times = time_plan(tr.duration_s, tr.t_first_s or tr.duration_s / 1e5, tr.per_octave)
    ref = (tr.initial_c if tr.initial_c is not None else study.ambient_c) - study.ambient_c
    th0 = np.full(model.n, ref)
    boxes = _box_index(model, [b.name for b in model.boxes if b.power_w or b.limit_c is not None])
    gmax = np.empty(len(times))
    per = {n: np.empty(len(times)) for n in boxes}
    pv = np.empty((len(times), len(probes)))

    def observe(i, t, th):
        gmax[i] = th.max()
        for n, idx in boxes.items():
            per[n][i] = th[idx].max()
        pv[i] = th[probes]

    s.transient(times, th0, observe, _scale_fn(model))
    return {"times": times, "gmax": gmax + study.ambient_c, "per_block": {n: v + study.ambient_c for n, v in per.items()},
            "probes": pv + study.ambient_c}


def transient_dict(res: dict) -> dict:
    return {"time_s": [float(f"{t:.6g}") for t in res["times"]], "t_max_c": np.round(res["gmax"], 4).tolist(),
            "per_block_t_max_c": {n: np.round(v, 4).tolist() for n, v in res["per_block"].items()}}


# ---- cross-check ------------------------------------------------------------------------------------------------

def _run_ngspice(opts: Options, sub: str, deck_name: str, deck: str, raw_name: str) -> dict[str, np.ndarray]:
    assert opts.work_dir is not None and opts.runner is not None
    folder = opts.work_dir / sub
    folder.mkdir(parents=True, exist_ok=True)
    (folder / raw_name).unlink(missing_ok=True)
    (folder / deck_name).write_text(deck)
    res = opts.runner.run(["ngspice", "-b", "-o", f"{deck_name}.log", deck_name], f"{settings.BUILD_MOUNT}/{sub}",
                          [Mount(opts.work_dir, settings.BUILD_MOUNT)], timeout=opts.timeout_s or settings.DEFAULT_TIMEOUT_S)
    if res.timed_out:
        raise RuntimeError("ngspice did not finish in time")
    if not (folder / raw_name).is_file():
        log = folder / f"{deck_name}.log"
        tail = (log.read_text(errors="replace") if log.is_file() else res.stdout + res.stderr).strip().splitlines()[-3:]
        raise RuntimeError(f"ngspice wrote no result (exit {res.returncode}): {' | '.join(tail)}")
    data = rcnet.parse_raw((folder / raw_name).read_text())
    if not opts.keep_raw:
        (folder / raw_name).unlink(missing_ok=True)
    return data


def _node_vector(data: dict[str, np.ndarray], n: int) -> np.ndarray:
    out = np.zeros(n)
    for name, vals in data.items():
        if name.startswith("v(n") and name.endswith(")"):
            out[int(name[3:-1])] = vals[-1]
    return out


def _probes(model: Model, theta: np.ndarray) -> list[int]:
    """The hottest cell of the model and the hottest cell of each box, hottest boxes first (at most MAX_PROBES in all)."""
    picks = [int(theta.argmax())]
    flat = np.arange(model.n).reshape(model.nz, model.ny, model.nx)
    scored = []
    for b in model.boxes:
        idx = flat[b.sl].ravel()
        scored.append((float(theta[idx].max()), int(idx[theta[idx].argmax()])))
    for _, i in sorted(scored, reverse=True):
        if i not in picks:
            picks.append(i)
        if len(picks) >= MAX_PROBES:
            break
    return picks


def _small_grid(study: Study, upper: int, want: int) -> Model:
    """The smallest grid the study allows near `want` cells: the layers and the edges of the blocks fix a minimum, so the cap is
    doubled until a grid exists (at most `upper`)."""
    cap = want
    while True:
        try:
            return grid.build(study, min(cap, upper))
        except ModelError:
            if cap >= upper:
                raise
            cap *= 2


def crosscheck(study: Study, model: Model, theta: np.ndarray, tr_main: dict | None, opts: Options) -> dict:
    """Solve the same model as an RC network in ngspice and compare. Returns the `crosscheck` record of the result."""
    rec: dict = {"method": "ngspice", "status": "skipped", "max_abs_diff_c": None, "tolerance_c": None}
    if not opts.crosscheck:
        rec["message"] = "the cross-check was switched off (crosscheck: false)"
        return rec
    if opts.runner is None or opts.work_dir is None:
        rec.update(status="not_run", message="no tool runner: the second method (ngspice) did not run")
        return rec
    try:
        xm = model if model.n <= study.crosscheck_max_cells else grid.build(study, study.crosscheck_max_cells)
        xs = Solver(xm)
        xt = theta if xm is model else xs.steady()
        data = _run_ngspice(opts, "crosscheck", "steady.cir", rcnet.steady_deck(xm, xm.power_vector()), "steady.raw")
        v = _node_vector(data, xm.n)
        rise = float(xt.max())
        tol = max(TOL_FLOOR_C, STEADY_TOL_PCT / 100.0 * rise)
        diff = float(np.abs(xt - v).max())
        rec.update(status="ok" if diff <= tol else "disagree", max_abs_diff_c=float(f"{diff:.3g}"), tolerance_c=float(f"{tol:.3g}"),
                   t_max_diff_c=float(f"{abs(float(xt.max()) - float(v.max())):.3g}"), cells=[xm.nx, xm.ny, xm.nz],
                   probes=len(_probes(xm, xt)))
        if xm is not model:
            rec["grid_difference_c"] = float(f"{abs(float(xt.max()) - float(theta.max())):.3g}")    # coarse against main grid
        if study.transient is not None and opts.transient_crosscheck and rec["status"] == "ok":
            try:
                tm = _small_grid(study, min(study.transient_max_cells, study.crosscheck_max_cells, study.crosscheck_transient_max_cells), 800)
            except ModelError:
                # the layers and block edges need more cells than ngspice can step through in reasonable time (about a minute for
                # 1500 cells): the steady state was checked, the transient is checked by the closed-form tests only
                rec["transient_status"] = "not_run"
                rec["message"] = (f"the transient was not checked in ngspice: the model needs more than "
                                  f"{study.crosscheck_transient_max_cells} cells (grid.crosscheck_transient_max_cells)")
                return rec
            probes = _probes(tm, Solver(tm).steady())
            fv = fv_transient(study, tm, probes) if tr_main is None or tr_main["model"] is not tm else tr_main["res"]
            tr = study.transient
            ref = (tr.initial_c if tr.initial_c is not None else study.ambient_c) - study.ambient_c
            d2 = _run_ngspice(opts, "crosscheck", "tran.cir", rcnet.transient_deck(tm, tm.sources, tr.duration_s, probes, ref), "tran.raw")
            t_ng = d2["time"]
            worst = 0.0
            for col, p in enumerate(probes):
                ng = np.interp(fv["times"], t_ng, d2[f"v(n{p})"]) + study.ambient_c
                worst = max(worst, float(np.abs(ng - fv["probes"][:, col]).max()))
            span = float(fv["probes"].max() - study.ambient_c)
            ttol = max(TOL_FLOOR_C, TRANSIENT_TOL_PCT / 100.0 * span)
            rec.update(transient_max_abs_diff_c=float(f"{worst:.3g}"), transient_tolerance_c=float(f"{ttol:.3g}"))
            if worst > ttol:
                rec["status"] = "disagree"
                rec["max_abs_diff_c"], rec["tolerance_c"] = rec["transient_max_abs_diff_c"], rec["transient_tolerance_c"]
    except ToolUnavailable as e:
        rec.update(status="not_run", message=f"the second method (ngspice) did not run: {e}")
    except (RuntimeError, ValueError, OSError, KeyError) as e:
        rec.update(status="error", message=f"the ngspice cross-check broke: {e}")
    return rec


# ---- one case ---------------------------------------------------------------------------------------------------

def solve(study: Study, opts: Options, *, kind: str, inputs: dict | None = None, extra_fail=None, extra: dict | None = None) -> dict:
    """The result dict (thermal.json) of one study. Raises ModelError for a model that cannot be solved."""
    m = grid.build(study)
    s = Solver(m)
    q = m.power_vector()
    theta = s.steady(q)
    p_in = float(q.sum())
    out = s.heat_out(theta)
    err = abs(out - p_in) / p_in if p_in > 0 else 0.0
    if err > 1e-6:
        raise ModelError(f"energy balance broken: {p_in:.6g} W in, {out:.6g} W out")
    transient, peaks, tr_main = None, None, None
    if study.transient is not None:
        mt = m if m.n <= study.transient_max_cells else grid.build(study, study.transient_max_cells)
        probes = _probes(mt, Solver(mt).steady() if mt is not m else theta)
        res = fv_transient(study, mt, probes)
        transient = transient_dict(res)
        peaks = {n: float(v.max()) for n, v in res["per_block"].items()}
        if not any(b.profile for b in study.blocks) and study.transient.initial_c in (None, study.ambient_c):
            # constant power from the ambient: the response rises monotonically to the steady state, so the transient peak of
            # a block cannot exceed its steady maximum; the coarser transient grid would overstate it (hot spots are smeared)
            steady = {b["name"]: b["t_max_c"] for b in output.block_entries(study, m, theta)}
            peaks = {n: min(v, steady.get(n, v)) for n, v in peaks.items()}
            for n, ser in transient["per_block_t_max_c"].items():
                transient["per_block_t_max_c"][n] = [min(v, steady.get(n, v)) for v in ser]
            top = max(steady.values(), default=None)
            if top is not None:
                transient["t_max_c"] = [min(v, top) for v in transient["t_max_c"]]
        tr_main = {"model": mt, "res": res}
        if mt is not m:
            transient["cells"] = [mt.nx, mt.ny, mt.nz]
    cc = crosscheck(study, m, theta, tr_main, opts)
    inputs = dict(inputs or {})
    notes = list(inputs.get("notes", [])) + list(study.notes) + list(m.notes)
    notes += [f"{b.name}: {b.tag}" for b in study.blocks if b.tag]
    inputs = {"source": inputs.get("source", study.source), "notes": notes}
    return output.assemble(study, m, theta, kind=kind, crosscheck=cc, transient=transient, inputs=inputs, energy_err=float(f"{err:.3g}"),
                           out_px=opts.out_px, extra_fail=extra_fail, extra=extra, peaks=peaks)


# ---- the resistance search --------------------------------------------------------------------------------------

def _with_resistance(study: Study, face: str, entry: int, r: float) -> Study:
    specs = list(study.faces[face])
    specs[entry] = Face("r", r, specs[entry].rect)
    return replace(study, faces={**study.faces, face: tuple(specs)}, transient=None, cases=(), search=None)


def find_resistance(study: Study, search, target=None) -> dict:
    """The largest resistance of one boundary entry (K/W) at which the blocks of `target` (every block at its own limit when
    None) stay at or below their limit (steady state; the transient is left out). Illinois (regula falsi) on the margin, which
    is nearly linear in the resistance; the bracket [lo, hi] must hold the answer, else the result says so."""
    import fnmatch
    face, entry, lo, hi, tol = search.face, search.entry, search.lo, search.hi, search.tol

    def margin(r: float) -> tuple[float, str]:
        st = _with_resistance(study, face, entry, r)
        m = grid.build(st, search.max_cells)
        theta = Solver(m).steady()
        rows = []
        for b in output.block_entries(st, m, theta):
            if target and target.match and not any(fnmatch.fnmatchcase(b["name"], p) for p in target.match):
                continue
            limit = target.limit_c if target and target.limit_c is not None else b["limit_c"]
            rows.append((limit - b["t_max_c"], b["name"]))
        return min(rows) if rows else (st.limit_c - float(theta.max()) - st.ambient_c, "")

    (fa, na), (fb, nb) = margin(lo), margin(hi)
    base = {"face": face, "entry": entry, "tol_k_per_w": tol, "target": target.title if target else ""}
    if fa < 0:
        return {**base, "status": "unreachable", "message": f"the limit is exceeded even at {lo:g} K/W (block {na})", "r_k_w": None}
    if fb >= 0:
        return {**base, "status": "unbounded", "message": f"the limits hold up to {hi:g} K/W", "r_k_w": hi, "limiting_block": nb}
    a, b, side = lo, hi, 0
    for _ in range(60):
        if fa < 1e-3 or b - a < tol:
            break
        c = b - fb * (b - a) / (fb - fa)
        c = min(max(c, a + 0.01 * (b - a)), b - 0.01 * (b - a))
        fc, nc = margin(c)
        if fc >= 0:
            a, fa, na = c, fc, nc
            if side == 1:
                fb /= 2
            side = 1
        else:
            b, fb = c, fc
            if side == -1:
                fa /= 2
            side = -1
    status = "found" if a > lo else "at_lower_bound"      # the answer is within `tol` of the lowest resistance asked for
    return {**base, "status": status, "r_k_w": float(f"{a:.4g}"), "limiting_block": na, "margin_c": float(f"{fa:.3g}")}


# ---- the study ------------------------------------------------------------------------------------------------

def _summary(res: dict, name: str, description: str) -> dict:
    return {"name": name, "description": description, "verdict": res["verdict"], "total_power_w": res["total_power_w"],
            "t_max_c": res["t_max_c"], "hotspot": res["hotspot"], "reasons": res["reasons"],
            "blocks": {b["name"]: {"t_max_c": b["t_max_c"], "limit_c": b["limit_c"], "ok": b["ok"],
                                   **({"t_peak_c": b["t_peak_c"]} if "t_peak_c" in b else {})} for b in res["blocks"]},
            "transient_peak_c": max(res["transient"]["t_max_c"]) if res.get("transient") else None}


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, separators=(",", ":")) + "\n")


def run_study(study: Study, opts: Options, out_dir: Path, only_case: str | None = None) -> dict:
    """Run every case of the study (or the study itself when it has none), write the files under `out_dir`, return the
    result of the first case with the table of all cases (`cases`) and the search (`search`) added."""
    cases = list(study.cases) or [None]
    if only_case:
        cases = [c for c in cases if c is not None and c.name == only_case]
        if not cases:
            raise ModelError(f"no case named '{only_case}'")
    results: list[tuple[str, str, dict]] = []
    transient_done = False
    for c in cases:
        st = apply_case(study, c)
        # the transient of one case (the first that has one) is checked in ngspice; the others only their steady state
        o = replace(opts, transient_crosscheck=opts.transient_crosscheck and not transient_done, work_dir=(out_dir / "crosscheck" / (c.name if c else "base")) if opts.work_dir is None else opts.work_dir)
        res = solve(st, o, kind="package", inputs={"source": study.source, "notes": ([f"case {c.name}: {c.description}"] if c and c.description else [])})
        results.append((c.name if c else "", c.description if c else "", res))
        transient_done = transient_done or (st.transient is not None and res["solver"]["crosscheck"].get("transient_max_abs_diff_c") is not None)
        if c is not None:
            write_json(out_dir / "cases" / c.name / "thermal.json", res)
    primary = results[0][2]
    primary["description"] = study.description
    if study.cases:
        primary["cases"] = [_summary(r, n, d) for n, d, r in results]
    found: list[dict] | None = None
    if study.search is not None:
        sr = study.search
        targets = [(c.name, c) for c in study.cases if not sr.cases or c.name in sr.cases] or [("", None)]
        found = [{"case": n, **find_resistance(apply_case(study, c), sr, t)} for n, c in targets for t in (sr.targets or (None,))]
        primary["search"] = found
    tables = tables_mod.render(study, results, found)
    if tables:
        primary["tables"] = tables
    write_json(out_dir / "thermal.json", primary)
    (out_dir / "REPORT.md").write_text(report_md(primary))
    return primary


def report_md(res: dict) -> str:
    L = [f"# thermal: {res['name']} ({res['kind']})", f"Verdict: {res['verdict']}" + (f": {'; '.join(res['reasons'])}" if res["reasons"] else ""),
         "", f"- ambient {res['ambient_c']:g} C, limit {res['limit_c']:g} C, total power {res['total_power_w']:.4g} W",
         f"- hottest cell {res['t_max_c']:.4g} C (rise {res['rise_max_c']:.4g} K), mean {res['t_avg_c']:.4g} C; at "
         f"({res['hotspot']['x_um']:.5g}, {res['hotspot']['y_um']:.5g}) um in layer {res['hotspot']['layer']}"
         + (f", block {res['hotspot']['block']}" if res["hotspot"]["block"] else ""),
         f"- solver fv3d, cells {res['solver']['cells']}, energy balance error {res['solver']['energy_balance_rel_err']:.2g}"]
    cc = res["solver"]["crosscheck"]
    if cc["status"] in ("ok", "disagree"):
        L.append(f"- cross-check ngspice: {cc['status']}, largest difference {cc['max_abs_diff_c']:.3g} C, tolerance {cc['tolerance_c']:.3g} C"
                 + (f" (transient {cc['transient_max_abs_diff_c']:.3g} C, tolerance {cc['transient_tolerance_c']:.3g} C)" if "transient_max_abs_diff_c" in cc else ""))
    else:
        L.append(f"- cross-check ngspice: {cc['status']}: {cc.get('message', '')}")
    L += ["", "| block | layer | power W | max C | mean C | limit C | ok |", "|---|---|---|---|---|---|---|"]
    for b in res["blocks"][:60]:
        L.append(f"| {b['name']} | {b['layer']} | {b['power_w']:.4g} | {b['t_max_c']:.4g} | {b['t_avg_c']:.4g} | {b['limit_c']:g} | {'yes' if b['ok'] else 'NO'} |")
    if len(res["blocks"]) > 60:
        L.append(f"| ... {len(res['blocks']) - 60} more in thermal.json | | | | | | |")
    if res.get("cases"):
        L += ["", "| case | verdict | total W | max C | hotspot block |", "|---|---|---|---|---|"]
        for c in res["cases"]:
            L.append(f"| {c['name']} | {c['verdict']} | {c['total_power_w']:.4g} | {c['t_max_c']:.4g} | {c['hotspot']['block']} |")
    for s in res.get("search", []):
        L.append("")
        what = f"Largest {s['face']} resistance that meets {s['target'] or 'every limit'}" + (f" (case {s['case']})" if s["case"] else "")
        L.append(what + (f": {s['r_k_w']} K/W ({s['status']})" if s["r_k_w"] is not None else f": {s['message']}"))
    if res["inputs"]["notes"]:
        L += ["", "Inputs and assumptions:", *[f"- {n}" for n in res["inputs"]["notes"]]]
    return "\n".join(L) + "\n"
