"""Markdown tables of a package study for a note, generated from the results (never typed by hand), and the sync of the
`<!-- thermal:NAME -->` ... `<!-- /thermal:NAME -->` blocks of a markdown file with them (`icflow thermal study.yaml --sync-note
FILE`). The tables are defined by the `report:` key of the study (groups of blocks, limits to compare with, times)."""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

import numpy as np

from .model import Group, Study

BLOCK = re.compile(r"<!-- thermal:(\w+) -->\n(.*?)\n?<!-- /thermal:\1 -->", re.S)


def _tbl(header: list[str], rows: list[list[str]]) -> str:
    return "\n".join(["| " + " | ".join(header) + " |", "|" + "---|" * len(header),
                      *("| " + " | ".join(r) + " |" for r in rows)])


def _match(names, patterns) -> list[str]:
    return [n for n in names if any(fnmatch.fnmatchcase(n, p) for p in patterns)]


def group_peak(res: dict, g: Group) -> float | None:
    vals = [b["t_max_c"] for b in res["blocks"] if any(fnmatch.fnmatchcase(b["name"], p) for p in g.match)]
    return max(vals) if vals else None


def _series(res: dict, g: Group) -> np.ndarray | None:
    per = (res.get("transient") or {}).get("per_block_t_max_c") or {}
    arrs = [np.array(per[n]) for n in _match(per, g.match)]
    return np.max(arrs, axis=0) if arrs else None


def _fmt_time(t: float) -> str:
    return f"{t * 1e3:g} ms" if t < 1 else f"{t:g} s"


def _resistance(s: dict | None) -> str:
    if not s:
        return "not searched"
    if s["r_k_w"] is None:
        return "not reachable"
    if s["status"] == "unbounded":
        return f"{s['r_k_w']:.3g} or more"
    if s["status"] == "at_lower_bound":
        return f"{s['r_k_w'] + s['tol_k_per_w']:.2g} or less"
    return f"{s['r_k_w']:.3g}"


def render(study: Study, results: list[tuple[str, str, dict]], search: list[dict] | None) -> dict[str, str]:
    """{table name: markdown}. `results`: (case name, description, thermal.json dict) of every case."""
    rep = study.report
    if rep is None or not rep.groups:
        return {}
    titles = list(dict.fromkeys(s["target"] for s in (search or [])))
    r_of = {(s["case"], s["target"]): s for s in (search or [])}
    header = ["case", "total W"]
    for g in rep.groups:
        header.append(f"{g.title}, max C")
        header += [f"{g.title} <= {lim:g} C" for lim in g.limits_c]
    for t in titles:
        header.append(f"cooler resistance at which {t or 'every limit'} is just met, K/W")
    rows = []
    for name, _, res in results:
        row = [name, f"{res['total_power_w']:.1f}"]
        for g in rep.groups:
            t = group_peak(res, g)
            row.append("n/a" if t is None else f"{t:.1f}")
            row += [("n/a" if t is None else ("yes" if t <= lim else "no")) for lim in g.limits_c]
        for t in titles:
            s = r_of.get((name, t))
            row.append(_resistance(s))
        rows.append(row)
    out = {"cases": _tbl(header, rows)}
    if any(res.get("transient") for _, _, res in results):
        dur = max(res["transient"]["time_s"][-1] for _, _, res in results if res.get("transient"))
        times = list(rep.times_s) or [t for t in (1e-3, 1e-2, 1e-1, 1.0, 10.0, 100.0, 1000.0) if t <= dur * 1.0001]
        th = ["case", "temperature of"] + [_fmt_time(t) for t in times]
        tr = []
        for name, _, res in results:
            if not res.get("transient"):
                continue
            ts = np.array(res["transient"]["time_s"])
            rows_t = [("everything", np.array(res["transient"]["t_max_c"]))] + [(g.title, _series(res, g)) for g in rep.groups]
            for title, ser in rows_t:
                if ser is not None:
                    tr.append([name, title] + [f"{np.interp(t, ts, ser):.1f}" for t in times])
        out["transient"] = _tbl(th, tr)
    return out


def sync_note(path: str | Path, tables: dict[str, str]) -> list[str]:
    """Rewrite the blocks of the file for which there is a table; returns their names. A block without a table is left alone."""
    p = Path(path)
    text = p.read_text()
    done: list[str] = []

    def sub(m):
        if m.group(1) in tables:
            done.append(m.group(1))
            return f"<!-- thermal:{m.group(1)} -->\n{tables[m.group(1)]}\n<!-- /thermal:{m.group(1)} -->"
        return m.group(0)

    p.write_text(BLOCK.sub(sub, text))
    return done
