"""Collect the numbers of a finished icflow build into chip/examples/moe_tile/measurements/<project>_<pdk>.json.

    uv run python chip/examples/moe_tile/collect_measure.py moe_unit sky130A [--search "20:-5.02,26:-4.85,38:+1.09"] [--note TEXT]

Reads chip/examples/<project>/build/<pdk>/status.json, the final netlist (flip-flop and latch counts), the worst setup
report of the last sta run (start and end point). Writes plain numbers only; every number comes from the build.
`--search` records the period search as "period_ns:setup_slack_ns" pairs (from the builds you ran; this script does not run any).
"""
import argparse
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
FF = re.compile(r"^\s*(\S+)\s+\S+\s*\(", re.M)


def count_cells(netlist: Path):
    ff = latch = 0
    for m in FF.finditer(netlist.read_text()):
        c = m.group(1).split("__")[-1].lower()
        if re.match(r"(e?dff|sdff)", c) or re.match(r"(dfx|dfr|dfs|dfb|edfx|sdf)", c):
            ff += 1
        elif re.match(r"(dlx|dlr|dlat|latq|latr)", c):
            latch += 1
    return ff, latch


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("project")
    ap.add_argument("pdk")
    ap.add_argument("--search", default="")
    ap.add_argument("--note", default="")
    a = ap.parse_args()
    b = ROOT / "chip/examples" / a.project / "build" / a.pdk
    st = json.loads((b / "status.json").read_text())
    out = {"project": a.project, "pdk": a.pdk, "verdict_ok": st["verdict"]["ok"], "verdict_reasons": st["verdict"]["reasons"],
           "requirements": st["requirements"], "stages": {}}
    for s in st["stages"]:
        name = s.get("stage") or s.get("name")
        out["stages"][name] = {"status": s["status"], "wall_s": s.get("wall_s"),
                               "metrics": {k: v for k, v in s.get("metrics", {}).items() if not isinstance(v, (dict, list))}}
    cfg = json.loads((b / "config.json").read_text())
    out["clock_period_ns"] = float(cfg.get("CLOCK_PERIOD"))
    nl = b / "runs/icflow/final/nl" / f"{cfg['DESIGN_NAME']}.nl.v"
    if nl.exists():
        out["flip_flops"], out["latches"] = count_cells(nl)
    for rpt in sorted((b / "runs/icflow").glob("*-openroad-stapostpnr/max_ss_*/max.rpt"))[-1:]:
        t = rpt.read_text()
        sp = re.search(r"Startpoint: (\S+) \((.*?)\)", t)
        ep = re.search(r"Endpoint: (\S+) \((.*?)\)", t)
        if sp and ep:
            out["worst_setup_path"] = {"start": sp.group(1), "start_kind": sp.group(2), "end": ep.group(1), "end_kind": ep.group(2),
                                       "corner": rpt.parent.name, "hold_fix_delay_cells": len(re.findall(r"dlybuf", t.split("Startpoint")[1]))}
    if a.search:
        out["period_search"] = [{"period_ns": float(p), "setup_slack_ns": float(s)} for p, s in (x.split(":") for x in a.search.split(","))]
    if a.note:
        out["note"] = a.note
    d = Path(__file__).parent / "measurements"
    d.mkdir(exist_ok=True)
    f = d / f"{a.project}_{a.pdk}.json"
    f.write_text(json.dumps(out, indent=1, sort_keys=True) + "\n")
    print(f)


if __name__ == "__main__":
    main()
