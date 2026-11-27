"""build/<pdk>/REPORT.md: the short feedback after a run. Pure function of the status, so it is deterministic."""

from __future__ import annotations

from ..core.model import Project
from .result import ERROR, FAIL, PASS, SKIPPED
from .trace import trace

LABEL = {PASS: "OK", FAIL: "FAIL", ERROR: "ERROR", SKIPPED: "not run"}
MAX_MESSAGES = 8

# The key normalized metrics shown on the line of each stage: (label, metric, unit).
SUMMARY: dict[str, tuple[tuple[str, str, str], ...]] = {
    "sim": (("tests", "tests_run", ""), ("failed", "tests_failed", "")),
    "synth": (("cells", "cell_count", ""), ("area", "area_um2", " um2"), ("profile", "profile_violations", "")),
    "pnr": (("die", "die_area_um2", " um2"), ("util", "utilization", ""), ("instances", "instance_count", ""),
            ("route DRC", "route_drc_errors", "")),
    "sta": (("setup slack", "setup_slack_ns", " ns"), ("hold slack", "hold_slack_ns", " ns"),
            ("max slew", "max_slew_violations", ""), ("max cap", "max_cap_violations", ""),
            ("power", "power_total_w", " W")),
    "signoff": (("DRC", "drc_violations", ""), ("LVS", "lvs_mismatches", ""), ("antenna", "antenna_violations", ""),
                ("XOR", "xor_differences", ""), ("profile", "profile_violations", "")),
    "gds": (("GDS", "gds_bytes", " bytes"),),
    "formal": (("tasks", "tasks_run", ""), ("failed", "tasks_failed", ""), ("unverified", "tasks_unverified", "")),
    "fpga": (("LUT", "luts", ""), ("FF", "ffs", ""), ("BRAM", "bram", ""), ("fmax", "fmax_mhz", " MHz"),
             ("fits", "fits", "")),
    "equiv": (("netlists", "netlists_compared", ""), ("mismatches", "mismatches", ""), ("unverified", "unverified", "")),
    "spice": (("paths", "paths_simulated", ""), ("worst error", "worst_error_pct", " %")),
    "thermal": (("Tmax", "t_max_c", " C"), ("limit", "limit_c", " C"), ("power", "total_power_w", " W"),
                ("cross-check", "crosscheck_status", ""), ("diff", "crosscheck_diff_c", " C")),
}


# The corner of a worst value (stage sta): the summary shows it next to the value.
CORNER_OF = {"setup_slack_ns": "setup_slack_corner", "hold_slack_ns": "hold_slack_corner",
             "max_slew_violations": "max_slew_corner", "max_cap_violations": "max_cap_corner"}


def _line_metrics(stage: str, metrics: dict) -> str:
    parts = []
    for label, key, unit in SUMMARY.get(stage, ()):
        if key not in metrics:
            continue
        where = metrics.get(CORNER_OF.get(key, ""))
        # a count of zero is the same in every corner: name the corner only where it explains a value
        show = where and not (key.endswith("violations") and metrics[key] == 0)
        parts.append(f"{label} {_fmt(metrics[key])}{unit}" + (f" @ {where}" if show else ""))
    return f" ({', '.join(parts)})" if parts else ""


def _detail_lines(stage: str, metrics: dict) -> list[str]:
    """Extra report lines under a stage: the IR drop of the sta stage."""
    out = []
    if stage == "sta":
        limit = metrics.get("ir_drop_limit_pct")
        for net, row in sorted((metrics.get("ir_drop") or {}).items()):
            frac = row.get("worst_drop_fraction")
            verdict = "n/a" if frac is None or limit is None else "ok" if row.get("ok", frac * 100 <= limit) else "FAIL"
            out.append(f"IR drop {net} ({row.get('corner', '?')}): worst {row.get('worst_drop_v', float('nan')) * 1e3:.4g} mV"
                       f" = {_fmt(frac * 100) if frac is not None else 'n/a'} % of the supply, need <= {_fmt(limit)} %: {verdict}")
        if limit is not None and not metrics.get("ir_drop"):
            out.append(f"IR drop: no result, need <= {_fmt(limit)} %: FAIL (missing)")
    return out


def _fmt(v) -> str:
    return "n/a" if v is None else f"{v:.5g}" if isinstance(v, float) else str(v)


def render(project: Project | None, status: dict) -> str:
    name = status.get("project") or "(project did not load)"
    v = status["verdict"]
    L = [f"# {name}: build report ({status['pdk']})", "Source: chip.yaml, requirements.yaml.",
         f"Verdict: {'PASS' if v['ok'] else 'FAIL: ' + '; '.join(v['reasons'])}"]
    if status.get("note"):
        L.append(f"Note: {status['note']}")
    L.append("")
    results = {}
    for s in status["stages"]:
        extra = ""
        if s["stage"] == "check" and s["status"] != SKIPPED:
            m = s["metrics"]
            extra = f" ({m.get('errors', 0)} errors, {m.get('warnings', 0)} warnings)"
        if s["stage"] != "check" and s["status"] != SKIPPED:
            extra = _line_metrics(s["stage"], s["metrics"])
        wall = f", {s['wall_s']} s" if s.get("wall_s") is not None and s["stage"] != "check" and not s.get("carried") else ""
        kept = " [carried over from the previous build]" if s.get("carried") else ""
        L.append(f"- {s['stage']}: {LABEL[s['status']]}{extra}{wall}{kept}")
        for msg in ([] if s["status"] == SKIPPED else s["messages"][:MAX_MESSAGES]):
            L.append("  - " + msg.replace("\n", "\n    "))
        if s["status"] != SKIPPED:
            for ln in _detail_lines(s["stage"], s["metrics"]):
                L.append("  - " + ln)
        if len(s["messages"]) > MAX_MESSAGES:
            L.append(f"  - ... {len(s['messages']) - MAX_MESSAGES} more in status.json")
        if s["status"] != SKIPPED:
            results[s["stage"]] = s["metrics"]
            for name, r in sorted((s["metrics"].get("tasks") or {}).items()) if s["stage"] == "formal" else ():
                L.append(f"  - formal task {name}: {r.get('status')}" + (f" ({r['detail']})" if r.get("detail") else ""))
            for name, r in sorted((s["metrics"].get("netlists") or {}).items()) if s["stage"] == "equiv" else ():
                L.append(f"  - equiv {name} netlist: {r.get('status')}" + (f" ({r['detail']})" if r.get("detail") else ""))
            for name, c in sorted((s["metrics"].get("profile_checks") or {}).items()):
                if c["passed"]:      # a failed check is already in the messages above
                    L.append(f"  - profile check {name}: ok ({c['message']})")
    if project is not None:
        t = trace(project, results)
        L.append(f"- requirements: {t['covered']}/{t['total']} verified, {t['failing']} failing, "
                 f"{t['unverified']} unverified")
        for r in t["rows"]:
            if r["status"] in ("FAIL", "UNVERIFIED"):
                L.append(f"  - {r['id']} {r['status']} ({r['priority']}): {r.get('reason') or ', '.join(r['measures'])}")
        shown = [lim for lim in t["limits"] if lim["ok"] is not None]
        if shown:
            L.append("- limits:")
            for lim in shown:
                L.append(f"  - {lim['name']}: {lim['metric']} = {_fmt(lim['value'])}, need {lim['bound']}: "
                         f"{'ok' if lim['ok'] else 'FAIL'}")
    L.append("")
    return "\n".join(L)
