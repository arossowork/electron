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
