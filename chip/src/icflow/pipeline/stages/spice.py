"""spice (optional stage, key `spice`): the delay of the worst timing paths in SPICE against the delay OpenSTA reports.

It runs after `sta` and reads only what the flow leaves in `build/<pdk>/runs/icflow`: `resolved.json` (the PDK files and
pins), `final/nl/<top>.nl.v`, `final/sdc/<top>.sdc` and `final/spef/<corner>/<top>.<corner>.spef` (the routed design),
and the `*-openroad-stapostpnr` directory as proof that `sta` ran. Everything it writes is in `build/<pdk>/spice/`.

For the `setup_paths` worst setup paths (one per endpoint) and the `hold_paths` worst hold paths, in the typical corner of
the flow (`DEFAULT_CORNER`, which must be a `tt` corner: the PDK device models used are the typical ones), OpenSTA writes a
netlist of the path with its parasitics and ngspice simulates it. Metrics: paths_simulated, paths_failed, worst_error_pct
(largest |SPICE - STA| / STA), mean_abs_error_pct, error_spread_pct (largest minus smallest signed error), and `paths` (kind, endpoint, sta_ns, spice_ns, error_pct, note).
A path fails when its endpoint does not switch in the simulation, or when its error is above `max_error_pct` if the project
sets one. Without `max_error_pct` the stage reports and does not judge the error.

Full-chip SPICE is not what this does: it simulates N paths, a few dozen cells each. See docs/chip-flow.md."""

from __future__ import annotations

import fnmatch
import json
import re
from pathlib import Path

from ... import settings
from ...tools import spicepath as sp
from ...tools.runner import Mount, ToolUnavailable
from ..result import ERROR, FAIL, PASS, StageResult

OUT = "spice"


def _err(msg: str, metrics: dict | None = None, arts: list[str] | None = None) -> StageResult:
    return StageResult("spice", ERROR, metrics or {}, arts or [], [f"spice: {msg}"])


def _corner(resolved: dict) -> tuple[str, str] | None:
    """(corner, spef directory) of the typical corner, or None if the flow's default corner is not a typical one."""
    c = resolved.get("DEFAULT_CORNER")
    if not isinstance(c, str) or "_tt_" not in c:
        return None
    return c, c.split("_")[0]


def _voltage(corner: str) -> float | None:
    m = re.search(r"_(\d)v(\d\d)$", corner)
    return int(m.group(1)) + int(m.group(2)) / 100 if m else None


def run(ctx) -> StageResult:
    project, spec = ctx.project, ctx.project.spice
    run_dir = project.build_dir / settings.RUNS_DIR / settings.RUN_TAG
    resolved_file = run_dir / "resolved.json"
    if not resolved_file.is_file() or not list(run_dir.glob("*-openroad-stapostpnr")):
        return _err("the results of `sta` are missing (run the stages before this one)")
    resolved = json.loads(resolved_file.read_text())
    pdk = project.pdk.name
    cor = _corner(resolved)
    if cor is None:
        return _err(f"the flow's default corner is {resolved.get('DEFAULT_CORNER')!r}; the SPICE models used here are typical (tt)")
    corner, spef_dir = cor
    vdd = _voltage(corner)
    if pdk not in sp.MODELS or vdd is None:
        return _err(f"PDK {pdk} has no SPICE model setup in icflow (supported: {', '.join(sp.MODELS)})")
    top = project.top
    final = run_dir / "final"
    needed = {"netlist": final / "nl" / f"{top}.nl.v", "sdc": final / "sdc" / f"{top}.sdc",
              "spef": final / "spef" / spef_dir / f"{top}.{spef_dir}.spef"}
    missing = [k for k, p in needed.items() if not p.is_file()]
    libs = next((v for k, v in (resolved.get("CELL_LIBS") or {}).items() if fnmatch.fnmatch(corner, k)), None)
    cells = [f for f in (resolved.get("CELL_SPICE_MODELS") or []) if isinstance(f, str)]
    power, ground = resolved.get("VDD_PIN"), resolved.get("GND_PIN")
    if missing or not libs or not cells or not power or not ground:
        return _err("missing input from the flow: " + ", ".join(missing + [k for k, v in
                    (("liberty file", libs), ("cell SPICE files", cells), ("power pin", power), ("ground pin", ground)) if not v]))

    out = project.build_dir / OUT
    out.mkdir(parents=True, exist_ok=True)
    for old in out.glob("p*"):
        old.unlink()
    w = f"{settings.BUILD_MOUNT}/{OUT}"
    rel = lambda p: f"{settings.BUILD_MOUNT}/{p.relative_to(project.build_dir).as_posix()}"      # noqa: E731
    mounts = [Mount(project.dir, settings.PROJECT_MOUNT, read_only=True), Mount(project.build_dir, settings.BUILD_MOUNT)]
    timeout = spec.timeout_s or settings.DEFAULT_TIMEOUT_S
    arts: list[str] = []

    def tool(argv: list[str]):
        return ctx.runner.run(argv, w, mounts, timeout=timeout)

    try:
        # 1. the cell SPICE files of the PDK, copied next to the run
        cp = tool(["sh", "-c", "cat " + " ".join(f"'{c}'" for c in cells) + f" > {w}/cells.spice"])
        if cp.returncode != 0 or not (out / "cells.spice").is_file():
            return _err("could not read the cell SPICE files of the PDK: " + (cp.stderr or cp.stdout)[-300:])
        original = (out / "cells.spice").read_text(errors="replace")
        (out / "cells.sta.sp").write_text(sp.sta_parseable(original))
        (out / "models.sp").write_text(sp.MODELS[pdk].format(root=resolved.get("PDK_ROOT", "/foss/pdks")))
        (out / "paths.tcl").write_text(sp.sta_script(
            libs[0], rel(needed["netlist"]), top, rel(needed["sdc"]), rel(needed["spef"]), f"{w}/p", f"{w}/cells.sta.sp",
            f"{w}/models.sp", power, ground, spec.setup_paths, spec.hold_paths))
        # 2. OpenSTA: the reports of the paths and their SPICE netlists
        sta = tool(["sh", "-c", f"sta -no_splash -exit {w}/paths.tcl > {w}/sta.log 2>&1"])
        log = (out / "sta.log").read_text(errors="replace") if (out / "sta.log").is_file() else ""
        arts += [f"{OUT}/paths.tcl", f"{OUT}/sta.log"]
        reports = sp.parse_reports(log)
        if sta.timed_out or sta.returncode != 0 or not reports:
            errs = [ln for ln in log.splitlines() if ln.startswith(("Error", "ERROR"))][:3]
            return _err(f"OpenSTA could not write the path netlists (exit {sta.returncode})" + (": " + "; ".join(errs) if errs else ""),
                        arts=arts)
        # 3. ngspice on each path (two at a time)
        decks, starts = [], {}
        for n, rep in enumerate(reports, start=1):
            net, sub = out / f"p{n}.sp_1.sp", out / f"p{n}.sp_1.subckt"
            if not net.is_file() or not sub.is_file():
                return _err(f"OpenSTA wrote no netlist for path {n} ({rep.endpoint})", arts=arts)
            (out / f"p{n}.real.subckt").write_text(sp.restore_subckts(sub.read_text(), original))
            stop = max(3 * rep.sta_delay_ns, rep.sta_delay_ns + 1.0) * 1e-9
            text, starts[n] = sp.deck(net.read_text(), f"p{n}.real.subckt", rep.hops, vdd, stop, f"{w}/p{n}.wave")
            (out / f"p{n}.run.sp").write_text(text)
            decks.append(n)
            arts.append(f"{OUT}/p{n}.run.sp")
        sim = tool(["sh", "-c", "printf '%s\\n' " + " ".join(map(str, decks)) +
                    " | xargs -P 2 -I{} sh -c 'ngspice -b p{}.run.sp > p{}.log 2>&1'"])
        if sim.timed_out:
            return _err(f"ngspice did not finish within {timeout:g} s", arts=arts)
    except ToolUnavailable as e:
        return _err(f"tool container unavailable: {e}", arts=arts)

    results = []
    for n, rep in enumerate(reports, start=1):
        wave = out / f"p{n}.wave"
        try:
            t, waves = sp.read_waves(wave.read_text(), len(rep.hops))
            res = sp.measure(rep, t, waves, vdd, starts[n])
        except (OSError, ValueError, IndexError):
            tail = (out / f"p{n}.log").read_text(errors="replace")[-300:] if (out / f"p{n}.log").is_file() else ""
            res = sp.PathResult(rep.kind, rep.startpoint, rep.endpoint, rep.sta_delay_ns, None, None, rep.slack_ns, len(rep.hops),
                                "ngspice wrote no waveform" + (f": {tail.strip()[-160:]}" if tail else ""))
        results.append(res)
        arts.append(f"{OUT}/p{n}.log")
    rows, msgs = [], []
    for r in results:
        bad = r.spice_ns is None or (spec.max_error_pct is not None and abs(r.error_pct or 0) > spec.max_error_pct)
        rows.append({"kind": r.kind, "endpoint": r.endpoint, "startpoint": r.startpoint, "sta_ns": round(r.sta_ns, 4),
                     "spice_ns": None if r.spice_ns is None else round(r.spice_ns, 4),
                     "error_pct": None if r.error_pct is None else round(r.error_pct, 2), "failed": bad, "note": r.note, "per_pin": r.per_pin})
        if bad:
            why = r.note or f"error {r.error_pct:+.1f} % is above the limit of {spec.max_error_pct:g} %"
            msgs.append(f"spice {r.kind} path to {r.endpoint}: {why} (STA {r.sta_ns:.3f} ns, SPICE "
                        f"{'n/a' if r.spice_ns is None else f'{r.spice_ns:.3f} ns'})")
    errs = [abs(r["error_pct"]) for r in rows if r["error_pct"] is not None]
    metrics = {"paths": rows, "paths_simulated": sum(r["spice_ns"] is not None for r in rows),
               "paths_failed": sum(r["failed"] for r in rows), "corner": corner,
               "worst_error_pct": round(max(errs), 2) if errs else None,
               "mean_abs_error_pct": round(sum(errs) / len(errs), 2) if errs else None,
               "error_spread_pct": round(max(e["error_pct"] for e in rows if e["error_pct"] is not None) -
                                         min(e["error_pct"] for e in rows if e["error_pct"] is not None), 2) if errs else None}
    (out / "results.json").write_text(json.dumps(metrics, indent=1, sort_keys=True) + "\n")
    arts.append(f"{OUT}/results.json")
    return StageResult("spice", FAIL if metrics["paths_failed"] else PASS, metrics, arts, msgs)
