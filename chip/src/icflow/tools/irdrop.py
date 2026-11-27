"""IR drop of the power grid, read from the `irdrop.rpt` of the LibreLane step `OpenROAD.IRDropReport`.

The step analyses each supply net at the default corner only and reports the tool's own numbers; icflow shows them and
does not judge them (the limit is a product decision, docs/chip-flow.md "IR drop").
"""

from __future__ import annotations

import re
from pathlib import Path

_FIELDS = {
    "Net": "net", "Corner": "corner", "Total power": "total_power_w", "Supply voltage": "supply_v",
    "Worstcase voltage": "worst_voltage_v", "Average voltage": "average_voltage_v", "Average IR drop": "average_drop_v",
    "Worstcase IR drop": "worst_drop_v", "Percentage drop": "drop_pct",
}
_LINE = re.compile(r"^(?P<key>[A-Za-z ]+?)\s*:\s*(?P<val>\S+)(?:\s*(?:W|V|%))?\s*$")


def parse_report(text: str) -> dict[str, dict]:
    """{net: {corner, supply_v, worst_drop_v, average_drop_v, worst_drop_fraction, ...}} from the text of irdrop.rpt.
    `worst_drop_fraction` is the worst-case drop in volts over the highest supply voltage of the report (the ground
    net has a supply of 0 V, so its own value cannot be the reference; the tool prints the same ratio rounded to
    0.01 % as `Percentage drop`)."""
    nets: dict[str, dict] = {}
    cur: dict | None = None
    for ln in text.splitlines():
        if ln.startswith("###") and "IR report" in ln:
            cur = {}
            continue
        m = _LINE.match(ln.strip())
        if not m or cur is None or m["key"] not in _FIELDS:
            continue
        name, val = _FIELDS[m["key"]], m["val"]
        if name in ("net", "corner"):
            cur[name] = val
        else:
            try:
                cur[name] = float(val)
            except ValueError:
                continue
        if name == "drop_pct" and "net" in cur:
            nets[cur["net"]] = cur
            cur = None
    supply = max((r.get("supply_v", 0.0) for r in nets.values()), default=0.0)
    for r in nets.values():
        r["worst_drop_fraction"] = r["worst_drop_v"] / supply if supply > 0 and "worst_drop_v" in r else None
    return nets


def read_run(run_dir: Path) -> dict[str, dict]:
    """The nets of the IR drop report of a LibreLane run directory; empty when the step left none."""
    for d in sorted(run_dir.glob("*-openroad-irdropreport")):
        f = d / "irdrop.rpt"
        if f.is_file():
            return parse_report(f.read_text(errors="replace"))
    return {}


def worst(nets: dict[str, dict]) -> tuple[str, dict] | None:
    """(net, row) with the largest worst-case drop in volts, or None."""
    return max(nets.items(), key=lambda kv: kv[1].get("worst_drop_v", 0.0)) if nets else None
