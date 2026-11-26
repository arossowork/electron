"""Timing simulation with the SDF of the flow's post-route extraction (`timing: sdf` tests).

Icarus Verilog reads the SDF (`$sdf_annotate`: IOPATH delays and INTERCONNECT delays) and runs the PDK timing models. What
it does not do, and icflow therefore adds from the same SDF (measured, docs/chip-flow.md "Timing simulation"):

- setup/hold, recovery/removal, pulse width and period checks. The sky130 flip-flop models use `$setuphold` with delayed
  signals, which Icarus skips ("timestamp/timecheck conditions are not currently supported"), and Icarus does not
  match the SDF `TIMINGCHECK` entries to the models ("Unable to match SETUP D -> CLK"). `render_checks` writes one small
  checker module instance per check of the SDF, bound to the pins of the placed cells by hierarchical reference. A
  violation prints a line starting `ICFLOW_TIMING_VIOLATION`, which fails the test (tools/simulate.py).
- a copy of the gf180 model without the `ifnone` paths with an edge, which Icarus cannot compile (settings.py).

Pure functions on text; nothing here runs a tool.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

VIOLATION_TAG = "ICFLOW_TIMING_VIOLATION"
MAX_VIOLATIONS = 20          # the checker stops the simulation after this many violations: the test has failed

# ---- parsing the SDF ------------------------------------------------------------------------------------------------

_TOKEN = re.compile(r'\(|\)|"[^"]*"|[^\s()"]+')


def _parse(tokens: list[str], i: int) -> tuple[list, int]:
    """One parenthesized expression starting at tokens[i] == '('; returns (list, index after the closing paren)."""
    out: list = []
    i += 1
    while i < len(tokens) and tokens[i] != ")":
        if tokens[i] == "(":
            sub, i = _parse(tokens, i)
            out.append(sub)
        else:
            out.append(tokens[i])
            i += 1
    return out, i + 1


@dataclass(frozen=True)
class Check:
    kind: str                  # setup, hold, recovery, removal, width, period
    instance: str              # SDF instance path of the cell, relative to the design
    data: str | None           # pin of the checked signal (None for width and period)
    data_edge: int             # 1 rising, 0 falling, 2 both
    ref: str                   # reference pin (the clock)
    ref_edge: int
    value: float               # ns, the largest of min:typ:max


@dataclass
class Checks:
    checks: list[Check]
    unsupported: list[str]     # entries icflow could not turn into a check (conditional or malformed)
    cells: int = 0


def _value(node) -> float | None:
    """A delay value `(a:b:c)` or `(a)`: the largest number present."""
    if not isinstance(node, list) or len(node) != 1 or not isinstance(node[0], str):
        return None
    nums = []
    for part in node[0].split(":"):
        try:
            nums.append(float(part))
        except ValueError:
            continue
    return max(nums) if nums else None


def _port(node) -> tuple[str, int] | None:
    """`(posedge D)` or `D` -> (pin, edge); a `COND` form is not supported (None)."""
    if isinstance(node, str):
        return node, 2
    if isinstance(node, list) and len(node) == 2 and node[0] in ("posedge", "negedge") and isinstance(node[1], str):
        return node[1], 1 if node[0] == "posedge" else 0
    return None


def parse_timing_checks(text: str) -> Checks:
    """Every TIMINGCHECK entry of an SDF as `Check`s. SETUPHOLD and RECREM give two checks."""
    res = Checks([], [])
    pos = 0
    while True:
        a = text.find("(TIMINGCHECK", pos)
        if a < 0:
            break
        # the instance of this cell: the last `(INSTANCE x)` before the block
        inst_at = text.rfind("(INSTANCE", 0, a)
        m = re.match(r"\(INSTANCE\s*([^)\s]*)\s*\)", text[inst_at:inst_at + 400])
        instance = m.group(1) if m else ""
        # a block can be longer than the window: grow until the parse closes
        window = 20000
        while True:
            tokens = _TOKEN.findall(text[a:a + window])
            depth, end = 0, None
            for k, t in enumerate(tokens):
                depth += (t == "(") - (t == ")")
                if depth == 0:
                    end = k
                    break
            if end is not None or a + window >= len(text):
                break
            window *= 4
        block, _ = _parse(tokens, 0)
        res.cells += 1
        for entry in block[1:]:
            _add(res, instance, entry)
        pos = a + 1
    return res


_PAIRED = {"setup": ("setup",), "hold": ("hold",), "recovery": ("recovery",), "removal": ("removal",),
           "setuphold": ("setup", "hold"), "recrem": ("recovery", "removal")}


def _add(res: Checks, instance: str, entry) -> None:
    if not isinstance(entry, list) or not entry or not isinstance(entry[0], str):
        return
    kind = entry[0].lower()
    if kind in ("width", "period"):
        port = _port(entry[1]) if len(entry) > 1 else None
        val = _value(entry[2]) if len(entry) > 2 else None
        if port is None or val is None:
            res.unsupported.append(f"{instance}: {kind} entry not understood")
            return
        res.checks.append(Check(kind, instance, None, 2, port[0], port[1], val))
        return
    if kind not in _PAIRED:
        res.unsupported.append(f"{instance}: {entry[0]} not supported")
        return
    data = _port(entry[1]) if len(entry) > 1 else None
    ref = _port(entry[2]) if len(entry) > 2 else None
    vals = [_value(v) for v in entry[3:]]
    if data is None or ref is None or len(vals) != len(_PAIRED[kind]) or any(v is None for v in vals):
        res.unsupported.append(f"{instance}: {kind} entry with a condition or an unknown form")
        return
    for k, v in zip(_PAIRED[kind], vals):
        res.checks.append(Check(k, instance, data[0], data[1], ref[0], ref[1], v))   # type: ignore[arg-type]


# ---- Verilog names ----------------------------------------------------------------------------------------------------

_SIMPLE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


def _split_path(path: str) -> list[str]:
    """SDF hierarchy path with divider '.', where a backslash escapes the next character (`a\\.b.c` -> [`a.b`, `c`])."""
    parts, cur, i = [], "", 0
    while i < len(path):
        c = path[i]
        if c == "\\" and i + 1 < len(path):
            cur += path[i + 1]
            i += 2
            continue
        if c == ".":
            parts.append(cur)
            cur = ""
        else:
            cur += c
        i += 1
    parts.append(cur)
    return [p for p in parts if p]


def verilog_ident(name: str) -> str:
    """A Verilog identifier for any name: escaped (`\\name `) when it is not a simple identifier."""
    return name if _SIMPLE.match(name) else f"\\{name} "


def pin_ref(scope: str, instance: str, pin: str) -> str:
    """Hierarchical reference to a pin of an instance below `scope` (a Verilog path such as `tb.dut`)."""
    parts = [verilog_ident(p) for p in _split_path(instance)]
    return ".".join([scope, *parts]) + "." + verilog_ident(pin) if parts else f"{scope}.{verilog_ident(pin)}"


# ---- the checks as Verilog --------------------------------------------------------------------------------------------

CHECKER_MODULES = f'''`timescale 1ns/1ps
// Timing checks of the SDF (icflow, tools/sdf.py). A violation prints `{VIOLATION_TAG}`.
module icflow_tc_window #(parameter real SU = 0.0, parameter real HD = 0.0, parameter integer DE = 2,
                          parameter integer CE = 1, parameter ID = "") (input d, input c);
  // The data signal must not change between SU before and HD after the active clock edge (HD may be negative).
  real td, tc;
  reg dp, cp;
  integer n;
  initial begin td = -1.0e9; tc = -1.0e9; dp = 1'bx; cp = 1'bx; n = 0; end
  task report;
    begin
      if (td > tc - SU && td < tc + HD && td > -1.0e8 && tc > -1.0e8) begin
        n = n + 1;
        icflow_sdf_checks.nviol = icflow_sdf_checks.nviol + 1;
        if (n <= 3)
          $display("{VIOLATION_TAG}: %0s: data changed at %f ns, clock edge at %f ns (setup %f, hold %f)", ID, td, tc, SU, HD);
        if (icflow_sdf_checks.nviol >= {MAX_VIOLATIONS}) begin
          $display("{VIOLATION_TAG}: stopping after {MAX_VIOLATIONS} violations");
          $finish;
        end
      end
    end
  endtask
  always @(d) begin
    if (dp !== 1'bx && dp !== 1'bz && d !== 1'bx && d !== 1'bz && dp !== d && (DE == 2 || (DE == 1 && d === 1'b1) || (DE == 0 && d === 1'b0))) begin
      td = $realtime; report;
    end
    dp = d;
  end
  always @(c) begin
    if (cp !== 1'bx && cp !== 1'bz && c !== 1'bx && c !== 1'bz && cp !== c && ((CE == 1 && c === 1'b1) || (CE == 0 && c === 1'b0))) begin
      tc = $realtime; report;
    end
    cp = c;
  end
endmodule

module icflow_tc_width #(parameter real W = 0.0, parameter integer E = 1, parameter integer PERIOD = 0, parameter ID = "") (input c);
  // E = 1: the high pulse is at least W long; E = 0: the low pulse is. PERIOD = 1: rising edges are at least W apart.
  real tr, tf;
  reg cp;
  integer n;
  initial begin tr = -1.0e9; tf = -1.0e9; cp = 1'bx; n = 0; end
  task fail(input real got);
    begin
      n = n + 1;
      icflow_sdf_checks.nviol = icflow_sdf_checks.nviol + 1;
      if (n <= 3) $display("{VIOLATION_TAG}: %0s: %f ns, the minimum is %f ns (at %f ns)", ID, got, W, $realtime);
      if (icflow_sdf_checks.nviol >= {MAX_VIOLATIONS}) begin
        $display("{VIOLATION_TAG}: stopping after {MAX_VIOLATIONS} violations");
        $finish;
      end
    end
  endtask
  always @(c) begin
    if (cp !== 1'bx && cp !== 1'bz && c !== 1'bx && c !== 1'bz && cp !== c) begin
      if (c === 1'b1) begin
        if (PERIOD == 1 && tr > -1.0e8 && $realtime - tr < W - 1.0e-6) fail($realtime - tr);
        if (PERIOD == 0 && E == 0 && tf > -1.0e8 && $realtime - tf < W - 1.0e-6) fail($realtime - tf);
        tr = $realtime;
      end else begin
        if (PERIOD == 0 && E == 1 && tr > -1.0e8 && $realtime - tr < W - 1.0e-6) fail($realtime - tr);
        tf = $realtime;
      end
    end
    cp = c;
  end
endmodule
'''


def _str(s: str) -> str:
    return '"' + s.replace("\\", "").replace('"', "") + '"'


def render_checks(checks: Checks, scope: str, sdf_file: str) -> tuple[str, dict]:
    """The Verilog file of one corner: the checker modules, `icflow_sdf_checks` (the extra top module that annotates the
    SDF onto `scope` and instantiates every check) and counts {setup_hold, width, period}."""
    pairs: dict[tuple, dict[str, float]] = {}
    other: list[Check] = []
    for c in checks.checks:
        if c.kind in ("setup", "hold", "recovery", "removal"):
            key = (c.instance, c.data, c.data_edge, c.ref, c.ref_edge, "su" if c.kind in ("setup", "recovery") else "hd")
            pairs.setdefault(key[:5], {})[key[5]] = c.value
        else:
            other.append(c)
    L = [CHECKER_MODULES, "module icflow_sdf_checks;", "  integer nviol;", "  initial nviol = 0;",
         f"  initial $sdf_annotate({_str(sdf_file)}, {scope});"]
    counts = {"setup_hold": 0, "width": 0, "period": 0}
    for i, ((inst, data, de, ref, ce), v) in enumerate(sorted(pairs.items(), key=lambda kv: kv[0][:1] + (kv[0][1] or "",))):
        ident = f"{inst}.{data}->{ref}"
        L.append(f"  icflow_tc_window #(.SU({v.get('su', 0.0)!r}), .HD({v.get('hd', 0.0)!r}), .DE({de}), .CE({ce}), .ID({_str(ident)})) "
                 f"w{i} (.d({pin_ref(scope, inst, data)}), .c({pin_ref(scope, inst, ref)}));")
        counts["setup_hold"] += 1
    for i, c in enumerate(other):
        per = int(c.kind == "period")
        L.append(f"  icflow_tc_width #(.W({c.value!r}), .E({1 if c.ref_edge == 1 else 0}), .PERIOD({per}), "
                 f".ID({_str(f'{c.instance}.{c.ref} {c.kind}')})) p{i} (.c({pin_ref(scope, c.instance, c.ref)}));")
        counts["period" if per else "width"] += 1
    L.append("endmodule")
    return "\n".join(L) + "\n", counts


# ---- model preparation and annotation errors ---------------------------------------------------------------------------

def cut_model(text: str, cuts: tuple[str, ...]) -> tuple[str, int]:
    """The model text without the statements that match the regexes of `PdkInfo.sdf_model_cuts`, and how many were cut."""
    total = 0
    for pat in cuts:
        text, n = re.subn(pat, "", text)
        total += n
    return text, total


_SDF_ERR = re.compile(r"SDF (?:ERROR|WARNING): .*?:(\d+): (.*)")


def annotation_problems(log: str) -> dict:
    """Count what Icarus said while it read the SDF. `unmatched_checks`: timing-check entries not matched to the model
    (expected: icflow does its own checks); `unmatched_paths`: IOPATH/INTERCONNECT entries with no path in the model
    (those arcs keep the model's own delay: 0 in sky130, 1 ns in gf180); `other`: anything else."""
    out = {"unmatched_checks": 0, "unmatched_paths": 0, "other": 0, "unmatched_path_cells": []}
    cells: set[str] = set()
    for ln in log.splitlines():
        m = _SDF_ERR.search(ln)
        if not m:
            continue
        msg = m.group(2)
        if re.match(r"Unable to match (SETUP|HOLD|WIDTH|PERIOD|RECOVERY|REMOVAL|SETUPHOLD|RECREM)\b", msg):
            out["unmatched_checks"] += 1
        elif msg.startswith("Unable to match"):
            out["unmatched_paths"] += 1
            tail = msg.rsplit(" in ", 1)[-1].strip()
            cells.add(tail.rsplit(".", 1)[-1])
        elif "Chosen value not defined" in msg:
            continue            # the VOLTAGE and TEMPERATURE header lines `a::b`, no delay
        else:
            out["other"] += 1
    out["unmatched_path_cells"] = sorted(cells)[:10]
    return out
