"""STA paths against SPICE: the text work of the `spice` stage (no tool is started here).

The flow: OpenSTA writes a SPICE netlist of one timing path (`write_path_spice`: the cells of the path as subcircuits from the
PDK, the parasitics of its nets as RC networks from the SPEF, the other inputs of each gate held at the value that lets the
path switch). ngspice simulates it with the PDK device models. The delay of the simulation is compared with the delay that
OpenSTA reports for the same path.

Two workarounds are needed with the PDKs of the image, and are done here:

1. OpenSTA reads the cell subcircuits with a reader that takes the last word of an `X` line as the subcircuit name. The PDK
   files end their `X` lines with `w=... l=...`, so the reader looks for subcircuits called `l=...`. `sta_parseable` removes
   the parameters (and defines the device models as empty subcircuits) in the copy that only OpenSTA reads; `restore_subckts`
   puts the real definitions back before ngspice runs.
2. The transient simulation needs the state before the edge. OpenSTA writes none, so a flip-flop can start in the state where
   nothing switches. `deck` adds a pre-roll for a path launched by a flip-flop: its D input starts at the opposite level, a
   first clock pulse loads that level, D moves to the value OpenSTA chose, and the second edge is the one the path is about.
   The delay is measured on that second edge. Paths from an input port need nothing: the circuit is settled before the edge.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

# device models and settings per PDK: lines of the SPICE model file. `{root}` is the PDK root of the run.
MODELS = {
    "sky130A": '.lib "{root}/sky130A/libs.tech/ngspice/sky130.lib.spice" tt\n',
    "gf180mcuD": '.include "{root}/gf180mcuD/libs.tech/ngspice/design.ngspice"\n'
                 '.lib "{root}/gf180mcuD/libs.tech/ngspice/sm141064.ngspice" typical\n',
}

_XLINE_PARAMS = re.compile(r"(?m)^(X.*?)((?: [A-Za-z_]\w*=\S+)+)[ \t]*$")
_SUBCKT = re.compile(r"^\.subckt\s+(\S+)", re.M | re.I)
_BLOCK = re.compile(r"^\.subckt\s+(\S+).*?^\.ends[^\n]*\n", re.M | re.S | re.I)
_PHYSICAL = re.compile(r"__(?:endcap|tap|fill|decap|filltie|antenna)", re.I)     # no signal pins: OpenSTA refuses them
_XUSE = re.compile(r"^X\S*[ \t][^\n]*[ \t](\S+)[ \t]*$", re.M)


def sta_parseable(cells: str) -> str:
    """The cell SPICE text as OpenSTA's reader accepts it: no parameters on `X` lines, and every subcircuit used and not
    defined (the transistor models) defined empty. Only for OpenSTA to read; never simulated."""
    t = _XLINE_PARAMS.sub(r"\1", cells)
    t = _BLOCK.sub(lambda m: "" if _PHYSICAL.search(m.group(1)) else m.group(0), t)
    missing = sorted(set(_XUSE.findall(t)) - set(_SUBCKT.findall(t)))
    return t + "\n" + "".join(f".subckt {m} d g s b\n.ends\n" for m in missing)


def restore_subckts(written: str, original: str) -> str:
    """The subcircuit file OpenSTA wrote (parsed copy), with the original definition of each cell in it. Names that the
    original does not define (the empty device models) are dropped: the model file defines them."""
    blocks = {m.group(1): m.group(0) for m in _BLOCK.finditer(original)}
    return "".join(blocks[n] for n in _SUBCKT.findall(written) if n in blocks)


@dataclass
class Hop:
    pin: str
    edge: str          # "rise" | "fall"
    time_ns: float     # arrival time in the STA report
    cell: str = ""     # library cell of the pin ("" for a port)


@dataclass
class PathReport:
    kind: str                      # "setup" | "hold"
    startpoint: str = ""
    endpoint: str = ""
    hops: list[Hop] = field(default_factory=list)       # from the first pin of the launch clock path to the endpoint
    slack_ns: float | None = None

    @property
    def sta_delay_ns(self) -> float:
        return self.hops[-1].time_ns - self.hops[0].time_ns


_ROW_TIME = re.compile(r"^\s+(?:\d+\s+)?((?:-?\d+\.\d+\s+)+)([\^v])\s+(\S+)")


def parse_reports(text: str) -> list[PathReport]:
    """The paths of an OpenSTA `report_checks -format full_clock_expanded` listing. Each path starts at a line
    `ICFLOW_PATH <setup|hold>` (written by the stage's Tcl) and has the pin rows `<delay> <time> ^|v <pin> (<cell>)`; the
    rows between the first pin and `data arrival time` are the path. The time column is the last number of a row."""
    out: list[PathReport] = []
    cur: PathReport | None = None
    done = False
    for line in text.splitlines():
        m = re.match(r"^ICFLOW_PATH (setup|hold)\b", line)
        if m:
            cur, done = PathReport(m.group(1)), False
            out.append(cur)
            continue
        if cur is None:
            continue
        s = line.strip()
        if s.startswith("Startpoint:"):
            cur.startpoint = s.split()[1]
        elif s.startswith("Endpoint:"):
            cur.endpoint = s.split()[1]
        elif "data arrival time" in s:
            done = True
        elif s.endswith("slack (MET)") or s.endswith("slack (VIOLATED)"):
            cur.slack_ns = float(s.split()[0])
        elif not done:
            r = _ROW_TIME.match(line)
            if r and "external delay" not in line:
                nums = [float(x) for x in r.group(1).split()]
                cm = re.search(r"\((\S+)\)\s*$", line)
                cell = cm.group(1) if cm and cm.group(1) not in ("in", "out") else ""
                cur.hops.append(Hop(r.group(3), "rise" if r.group(2) == "^" else "fall", nums[-1], cell))
    return [p for p in out if len(p.hops) >= 2]


def sta_script(lib: str, netlist: str, top: str, sdc: str, spef: str, out_prefix: str, subckts: str, models: str,
               power: str, ground: str, setup_paths: int, hold_paths: int) -> str:
    """The Tcl for `sta`: read the final design, pick the worst setup paths (one per endpoint) and the worst hold paths, print
    each as a report and write its SPICE netlist `<out_prefix><n>.sp_1.sp`. Paths are numbered in the order printed."""
    return f"""read_liberty {lib}
read_verilog {netlist}
link_design {top}
read_sdc {sdc}
read_spef {spef}
proc ic_find {{name}} {{
  set o [get_ports -quiet $name]
  if {{[llength $o] == 0}} {{ set o [get_pins -quiet $name] }}
  return $o
}}
set todo {{}}
foreach spec [list [list max {setup_paths} setup] [list min {hold_paths} hold]] {{
  lassign $spec dir count kind
  if {{$count < 1}} continue
  foreach pe [find_timing_paths -path_delay $dir -group_path_count $count -unique_paths_to_endpoint] {{
    lappend todo [list $dir $kind [get_full_name [$pe pin]]]
  }}
}}
set n 0
foreach item $todo {{
  lassign $item dir kind name
  incr n
  set pin [ic_find $name]
  puts "ICFLOW_PATH $kind"
  report_checks -path_delay $dir -to $pin -format full_clock_expanded -digits 4
  write_path_spice -path_args [list -path_delay $dir -to $pin] -spice_file {out_prefix}$n.sp \\
    -lib_subckt_files {subckts} -model_file {models} -power {power} -ground {ground} -simulator ngspice
}}
"""


PREROLL_S = 0.5e-9          # the source holds its first level this long, so the circuit has settled before the edge
_FLOP = re.compile(r"__(?:sdf|edf|df|dff)", re.I)     # edge-triggered flip-flop cells of sky130_fd_sc_hd and gf180mcu
_PWL = re.compile(r"(?m)^(v\d+ \S+ 0 pwl\(\n)((?:\+.*\n)+)(\+\))")
RAMP_FALLBACK_S = 50e-12


def launch_flop(hops: list[Hop]) -> int | None:
    """Index of the output pin of the flip-flop that launches the path (its clock pin is the hop before), or None."""
    for k in range(1, len(hops)):
        a, b = hops[k - 1], hops[k]
        if _FLOP.search(a.cell) and a.cell == b.cell and a.pin.rsplit("/", 1)[0] == b.pin.rsplit("/", 1)[0]:
            return k
    return None


def _pwl(points: list[tuple[float, float]]) -> str:
    return "\n".join(f"+{t:.6e} {v:.6e}" for t, v in points) + "\n"


def deck(sp: str, subckt_name: str, hops: list[Hop], vdd: float, stop_s: float, out: str) -> tuple[str, float]:
    """The ngspice deck of a path and the time after which its edge happens (measure from there). It is the netlist OpenSTA
    wrote, pointed at the restored subcircuits, with a transient run and the waveform of every pin of the path written to
    `out` (wrdata: a time and a value column per pin, in the order of `hops`).

    Path from an input port: the source starts `PREROLL_S` late. Path from a flip-flop: the pre-roll described at the top."""
    t = re.sub(r'\.include "[^"]*\.subckt"', f'.include "{subckt_name}"', sp)
    t = re.sub(r"(?m)^\.print .*\n", "", t)
    m = _PWL.search(t)
    pts = [(float(a), float(b)) for a, b in (ln[1:].split() for ln in m.group(2).splitlines())] if m else []
    ramp = next((b[0] - a[0] for a, b in zip(pts, pts[1:]) if a[1] != b[1]), RAMP_FALLBACK_S) if m else RAMP_FALLBACK_S
    k = launch_flop(hops)
    d_line = re.search(rf"(?m)^(v\d+ {re.escape(hops[k].pin.rsplit('/', 1)[0])}/D 0 )(\S+)[ \t]*$", t) if k is not None else None
    if m and d_line:
        first, final = pts[0][1], float(d_line.group(2))
        a, b = first, vdd - first                 # the level of the clock before the edge, and after it
        edge_t = 1.5e-9
        clk = [(0, a), (0.3e-9, a), (0.3e-9 + ramp, b), (0.8e-9, b), (0.8e-9 + ramp, a), (edge_t, a), (edge_t + ramp, b),
               (edge_t + stop_s + 2 * ramp, b)]
        init = vdd - final
        dpts = [(0, init), (1.1e-9, init), (1.1e-9 + ramp, final)]
        d_new = d_line.group(1) + "pwl(\n" + _pwl(dpts) + "+)"
        # replace the later one in the text first, so the offsets of the other stay valid
        edits = sorted([(m.start(), m.end(), m.group(1) + _pwl(clk) + m.group(3)), (d_line.start(), d_line.end(), d_new)], reverse=True)
        for lo, hi, new_text in edits:
            t = t[:lo] + new_text + t[hi:]
        start, total = edge_t - 0.05e-9, edge_t + stop_s
    else:
        if m:
            shifted = [(0.0, pts[0][1])] + [(a + PREROLL_S, b) for a, b in pts]
            t = t[:m.start()] + m.group(1) + _pwl(shifted) + m.group(3) + t[m.end():]
        start, total = PREROLL_S * 0.5, stop_s + PREROLL_S
    t = re.sub(r"(?m)^\.tran .*$", f".tran {total / 500:.3e} {total:.3e}\n.temp 25", t, count=1)
    vecs = " ".join(f"v({h.pin})" for h in hops)
    ctl = f".control\nset filetype=ascii\nrun\nwrdata {out} {vecs}\n.endc\n"
    t = t.replace("\n.end\n", "\n" + ctl + ".end\n") if "\n.end\n" in t else t + "\n" + ctl + ".end\n"
    # ngspice reads `[` in a node name as a vector index: bus bits like count[3] get plain letters, everywhere in the deck
    return t.replace("[", "__lb").replace("]", "__rb"), start


def crossing(t: list[float], v: list[float], level: float, rising: bool, after: float = 0.0) -> float | None:
    """Time of the first crossing of `level` in the given direction at or after `after`, linearly interpolated."""
    for i in range(1, len(t)):
        if t[i] < after:
            continue
        a, b = v[i - 1], v[i]
        if (rising and a < level <= b) or (not rising and a > level >= b):
            return t[i - 1] + (level - a) * (t[i] - t[i - 1]) / (b - a)
    return None


def read_waves(text: str, n: int) -> tuple[list[float], list[list[float]]]:
    """`wrdata` output of `n` vectors: each row is `time v1 time v2 ...`. Returns the time of the first column and the
    values of each vector."""
    rows = [[float(x) for x in ln.split()] for ln in text.splitlines() if ln.strip()]
    t = [r[0] for r in rows]
    return t, [[r[2 * k + 1] for r in rows] for k in range(n)]


@dataclass
class PathResult:
    kind: str
    startpoint: str
    endpoint: str
    sta_ns: float
    spice_ns: float | None
    error_pct: float | None
    slack_ns: float | None
    hops: int
    note: str = ""
    per_pin: list = field(default_factory=list)     # [pin, sta_ns, spice_ns] from the first pin; spice None when not found


def measure(report: PathReport, t: list[float], waves: list[list[float]], vdd: float, t_start: float = 0.0) -> PathResult:
    """SPICE delay of a path: from the 50 % point of its first pin to the 50 % point of its endpoint, each in the direction
    of its transition. A pin that never crosses is an error of the path (no delay is invented)."""
    half = vdd / 2
    base = dict(kind=report.kind, startpoint=report.startpoint, endpoint=report.endpoint, sta_ns=report.sta_delay_ns,
                slack_ns=report.slack_ns, hops=len(report.hops))
    first, last = report.hops[0], report.hops[-1]
    t0 = crossing(t, waves[0], half, first.edge == "rise", t_start)
    if t0 is None:
        return PathResult(**base, spice_ns=None, error_pct=None, note=f"the start pin {first.pin} did not switch")
    t1 = crossing(t, waves[-1], half, last.edge == "rise", t0)
    if t1 is None:
        return PathResult(**base, spice_ns=None, error_pct=None, note=f"the endpoint {last.pin} did not switch within the run")
    spice = (t1 - t0) * 1e9
    per_pin, prev = [], t0
    for h, w in zip(report.hops, waves):
        c = crossing(t, w, half, h.edge == "rise", prev)
        per_pin.append([h.pin, round(h.time_ns - first.time_ns, 4), None if c is None else round((c - t0) * 1e9, 4)])
        prev = c if c is not None else prev
    err = 100.0 * (spice - report.sta_delay_ns) / report.sta_delay_ns if report.sta_delay_ns > 0 else None
    return PathResult(**base, spice_ns=spice, error_pct=err, per_pin=per_pin)
