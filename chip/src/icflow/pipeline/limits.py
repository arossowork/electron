"""Limits against stage metrics, and test outcomes."""

from __future__ import annotations


# Hook: the stage whose metrics carry the outcome of a test of each level, `metrics["tests"][<name>]["passed"]`.
# Gate-level tests run in signoff: they need the final netlist the implementation produces.
TEST_STAGE = {"rtl": "sim", "gate": "signoff"}


def lookup(results: dict[str, dict], dotted: str):
    """Value of `<stage>.<key>[.<key>...]` in {stage: metrics}; None when absent or not a number or bool."""
    stage, *path = dotted.split(".")
    cur = results.get(stage)
    for k in path:
        if not isinstance(cur, dict) or k not in cur:
            return None
        cur = cur[k]
    return cur if isinstance(cur, (int, float)) and not isinstance(cur, bool) else None


def evaluate_limits(limits, results: dict[str, dict]) -> list[dict]:
    """One row per limit: value (None when the metric was not produced), ok (None when not evaluated)."""
    rows = []
    for lim in limits:
        v = lookup(results, lim.metric)
        rows.append({"name": lim.name, "metric": lim.metric, "bound": lim.bound_text(), "value": v,
                     "ok": None if v is None else lim.check(v), "verifies": list(lim.verifies)})
    return rows


def evaluate_tests(tests, results: dict[str, dict]) -> list[dict]:
    rows = []
    for t in tests:
        stage = TEST_STAGE[t.level]
        rec = ((results.get(stage) or {}).get("tests") or {}).get(t.name)
        ok = rec.get("passed") if isinstance(rec, dict) and isinstance(rec.get("passed"), bool) else None
        rows.append({"name": t.name, "level": t.level, "stage": stage, "ok": ok, "verifies": list(t.verifies)})
    return rows


def evaluate_checks(project, results: dict[str, dict]) -> list[dict]:
    """Rows for what the optional stages prove: each formal task, the equivalence check and the FPGA build, in the shape
    of `evaluate_tests`. `ok` is True (verified), False (a counterexample or a violation) or None (no result, or an
    inconclusive one: it stays unverified). `note` says why a row is None."""
    rows = []
    formal, equiv, fpga = project.formal, (project.formal.equiv if project.formal else None), project.fpga
    for t in (formal.tasks if formal else ()):
        rec = ((results.get("formal") or {}).get("tasks") or {}).get(t.name)
        ok = rec.get("passed") if isinstance(rec, dict) and isinstance(rec.get("passed"), bool) else None
        note = rec.get("status", "") if isinstance(rec, dict) and ok is None else ""
        rows.append({"name": t.name, "kind": "formal", "ok": ok, "verifies": list(t.verifies), "note": note})
    if equiv:
        recs = (results.get("equiv") or {}).get("netlists") or {}
        oks = [(recs.get(n) or {}).get("passed") if isinstance((recs.get(n) or {}).get("passed"), bool) else None
               for n in equiv.netlists]
        ok = False if False in oks else (True if oks and all(o is True for o in oks) else None)
        note = "" if ok is not None else ", ".join(f"{n}: {(recs.get(n) or {}).get('status', 'not run')}"
                                                   for n in equiv.netlists if (recs.get(n) or {}).get("passed") is not True)
        rows.append({"name": "equiv", "kind": "formal", "ok": ok, "verifies": list(equiv.verifies), "note": note})
    if fpga and fpga.verifies:
        rec = results.get("fpga")
        ok = (rec.get("fits") == 1 and rec.get("timing_met") == 1) if isinstance(rec, dict) and "fits" in rec else None
        rows.append({"name": "fpga", "kind": "fpga", "ok": ok, "verifies": list(fpga.verifies), "note": ""})
    if project.spice and project.spice.verifies:
        rec = results.get("spice")
        ok = None
        if isinstance(rec, dict) and "paths_failed" in rec:
            ok = rec["paths_failed"] == 0 and rec.get("paths_simulated", 0) > 0
        rows.append({"name": "spice", "kind": "spice", "ok": ok, "verifies": list(project.spice.verifies), "note": ""})
    if project.thermal and project.thermal.verifies:
        rec = results.get("thermal")
        ok = None
        if isinstance(rec, dict) and rec.get("verdict") in ("PASS", "FAIL"):
            ok = rec["verdict"] == "PASS"
        rows.append({"name": "thermal", "kind": "thermal", "ok": ok, "verifies": list(project.thermal.verifies),
                     "note": "" if ok is not None else "the thermal result is inconclusive or missing"})
    return rows
