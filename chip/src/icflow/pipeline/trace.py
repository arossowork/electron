"""Requirement verification matrix: same row fields as hwflow's trace (id, text, priority, status, measures, method)."""

from __future__ import annotations

import re
from pathlib import Path

from ..core.model import AUTO_METHODS, MANUAL_METHODS, Project
from .limits import evaluate_checks, evaluate_limits, evaluate_tests


def natural(s: str):
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", s)]


def _manual_evidence(project: Project, ev) -> tuple[str, str]:
    """('pass'|'fail'|'none', reason). A record is an attestation: status plus a nonempty artifact in the project."""
    if not isinstance(ev, dict) or ev.get("status") not in ("pass", "fail"):
        return "none", "no evidence record with status pass or fail"
    art = ev.get("artifact")
    if not isinstance(art, str) or not art.strip():
        return "none", "evidence artifact is absent"
    rel = Path(art)
    path = (project.dir / rel).resolve()
    if rel.is_absolute() or not path.is_relative_to(project.dir.resolve()) or not path.is_file() or path.stat().st_size == 0:
        return "none", "evidence artifact is missing, empty, or not a file inside the project"
    return ev["status"], ""


def trace(project: Project, results: dict[str, dict]) -> dict:
    """`results` is {stage: metrics} of a current build, or {} when there is none."""
    tests = evaluate_tests(project.tests, results)
    limits = evaluate_limits(project.limits, results)
    checks = evaluate_checks(project, results)
    rows = []
    for q in sorted(project.requirements, key=lambda r: natural(r.id)):
        linked = ([(f"test {t['name']}", t["ok"]) for t in tests if q.id in t["verifies"]]
                  + [(f"limit {lim['name']} {lim['metric']}={lim['value']:g} ({lim['bound']})"
                      if lim["value"] is not None else f"limit {lim['name']}", lim["ok"])
                     for lim in limits if q.id in lim["verifies"]]
                  + [(f"{c['kind']} {c['name']}" + (f" ({c['note']})" if c["note"] else ""), c["ok"])
                     for c in checks if q.id in c["verifies"]])
        method = q.verification or ("limit" if all(n.startswith("limit") for n, _ in linked) and linked else
                                    "formal" if all(n.startswith(("formal", "fpga", "spice", "thermal")) for n, _ in linked) and linked else
                                    "simulation")
        absent = [n for n, ok in linked if ok is None]
        failed = [n for n, ok in linked if ok is False]
        ev_state, ev_reason = _manual_evidence(project, q.evidence) if method in MANUAL_METHODS else ("none", "")
        reason = ""
        if failed or ev_state == "fail":
            status = "FAIL"
        elif method in AUTO_METHODS and linked and not absent:
            status = "pass"
        elif method in MANUAL_METHODS and ev_state == "pass" and not absent:
            status = method
        else:
            status = "UNVERIFIED"
            if not linked and method in AUTO_METHODS:
                reason = "no test or limit names this requirement"
            elif absent:
                reason = "no current result for " + ", ".join(absent)
            else:
                reason = ev_reason
        rows.append({"id": q.id, "text": q.text, "priority": q.priority, "status": status, "method": method,
                     "measures": [f"{n}:{'ok' if ok else 'FAIL' if ok is False else 'n/a'}" for n, ok in linked],
                     "sources": sorted({n.split()[0] for n, _ in linked}), **({"reason": reason} if reason else {})})
    return {"rows": rows, "total": len(rows), "limits": limits, "tests": tests, "checks": checks,
            "covered": sum(r["status"] not in ("UNVERIFIED", "FAIL") for r in rows),
            "failing": sum(r["status"] == "FAIL" for r in rows),
            "unverified": sum(r["status"] == "UNVERIFIED" for r in rows),
            "unverified_must": sum(r["status"] == "UNVERIFIED" and r["priority"] == "must" for r in rows)}


def format_matrix(t: dict) -> str:
    """The text `icflow trace` prints (hwflow's line format)."""
    out = []
    for r in t["rows"]:
        out.append(f"{r['id']:<5} {r['status']:<10} {r['priority']:<6} {r['text'][:70]}"
                   + (f"  [{', '.join(r['measures'])}]" if r["measures"] else ""))
        if r.get("reason"):
            out.append(f"      {r['reason']}")
    out.append(f"coverage {t['covered']}/{t['total']} verified, {t['failing']} failing, {t['unverified']} unverified "
               f"({t['unverified_must']} must)")
    return "\n".join(out)


def summary(t: dict) -> dict:
    return {k: t[k] for k in ("total", "covered", "failing", "unverified", "unverified_must")}
