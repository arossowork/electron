"""Equivalence of the RTL against a gate-level netlist, and of a netlist against another one, with Yosys.

Two independent methods must both prove it (docs/chip-flow.md, "Equivalence check"; the claims are tested with mutants,
`tools/mutants.py`):

1. Both designs are flattened and reduced to single-bit flip-flops and gates. The cell functions of a netlist come from
   the PDK liberty file (the Verilog models use primitives Yosys cannot read).
2. The two designs must have the same ports (names, directions, widths), every flip-flop must be clocked directly by the
   same clock port on the rising edge, and the flip-flops must pair up one to one by a shared net name (the register
   name for RTL against a netlist; the cell name for a netlist against a netlist, which place and route keeps).
3. Method A, `equiv_make`, `equiv_simple`, `equiv_induct`: points are the output bits and the wires of the same name;
   each is proved from the points one step earlier.
4. Method B, a cut miter: every flip-flop is cut (its output becomes a free input, its input and its clock become
   outputs), the pairs get the same port names, and a SAT solver looks for any input and state where an output,
   a flip-flop input or a flip-flop clock differs.
5. PASS only when A proves every point and B finds no difference. B was added because A alone can pass a netlist whose
   fault turns a named net into a constant: `equiv_make` drops such a pair instead of comparing it.
   FAIL when B finds a difference (with a complete pairing it is a real one). UNVERIFIED when the pairing is not complete
   or the two methods disagree: the netlist may be right and the method cannot tell.

The proof assumes that both designs start in corresponding states (the usual assumption of logic equivalence checking). It
does not use the reset sequence and it does not compare the timing of anything.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field

# The liberty file the cell functions are read from: one typical corner, the same for every cell library of the PDK.
LIBERTY_CORNER = {"sky130A": "tt_025C_1v80", "gf180mcuD": "tt_025C_3v30"}

FLOP_TYPES = re.compile(r"^\$(_DFF|_DFFE|_SDFF|_SDFFE|_DFFSR|_ALDFF|dff|dffe|sdff|adff|aldff|dffsr)")


def liberty_path(pdk: str, cell_library: str) -> str:
    return f"/foss/pdks/{pdk}/libs.ref/{cell_library}/lib/{cell_library}__{LIBERTY_CORNER[pdk]}.lib.gz"


_NO_CONNECTIONS = re.compile(r"^[ \t]*[A-Za-z_]\w*[ \t]+(?:\\\S+|[A-Za-z_]\w*)[ \t]*\(\s*\)\s*;[ \t]*\n", re.M)


def strip_unconnected(netlist: str) -> tuple[str, int]:
    """Remove the cells that have no pin connection (tap, decap and fill cells: they are in the netlist after place and
    route, have no function and are not in the liberty file). Returns the text and the number removed."""
    return _NO_CONNECTIONS.subn("", netlist)


PREP = "hierarchy -check -top {top}\nproc\nflatten\nopt_clean\nsplitnets\ndffunmap\nasync2sync\ntechmap\nopt_clean\n"


def _read(kind: str, src: list[str], include_dirs: list[str], work: str) -> str:
    """Yosys commands that load a design. `kind` is `rtl` (Verilog files) or `netlist` (one netlist and the liberty cells)."""
    if kind == "rtl":
        return f"read_verilog -sv {' '.join(f'-I{d}' for d in include_dirs)} {' '.join(src)}\n"
    return (f"read_liberty -ignore_miss_func -ignore_miss_dir -overwrite -setattr liberty_cell {work}/cells.lib\n"
            f"read_verilog -sv {src[0]}\n")


def prepare_script(top: str, gold_kind: str, gold_src: list[str], gate_src: str, include_dirs: list[str], work: str) -> str:
    """Phase 1: load both designs, reduce them to single-bit flip-flops and gates, write `gold.json`, `gate.json` (read by
    `plan`) and `gold.il`, `gate.il` (the designs as RTLIL, modules `gold` and `gate`)."""
    def side(kind, src, name):
        return (_read(kind, src, include_dirs, work) + PREP.format(top=top) + f"write_json {work}/{name}.json\n"
                f"rename {top} {name}\nwrite_rtlil {work}/{name}.il\ndesign -reset\n")
    return side(gold_kind, gold_src, "gold") + side("netlist", [gate_src], "gate")


def equiv_script(work: str) -> str:
    """Phase 2. Method A on `gold_x.il` and `gate_x.il` (the phase 1 files with each paired flip-flop renamed `flop_<k>` in both):
    `equiv_*`. Method B on `gold_c.il` and `gate_c.il` (the same designs with every paired flip-flop cut out: its Q net is a new
    input `flopin_<k>`, its D net a new output `flopout_<k>`): a miter and a SAT solver."""
    return (f"read_rtlil {work}/gold_x.il\nread_rtlil {work}/gate_x.il\n"
            "equiv_make gold gate equiv\nhierarchy -top equiv\nequiv_simple -seq 5\nequiv_induct -seq 5\nequiv_status\n"
            f"design -reset\nread_rtlil {work}/gold_c.il\nread_rtlil {work}/gate_c.il\n"
            "miter -equiv -flatten -make_assert gold gate miter\nhierarchy -top miter\n"
            "sat -prove-asserts -timeout 600 miter\n")


_CELL = re.compile(r"^(\s*cell \S+ )(\S+)(?:\s+#\s*(.*?))?\s*$")


def rename_flops(il_text: str, cells: list[str]) -> str:
    """Rename the flip-flop cells (JSON names, in order) to `flop_0`, `flop_1`, ... in an RTLIL text."""
    new = {c.lstrip("\\"): k for k, c in enumerate(cells)}
    out = []
    for line in il_text.splitlines():
        # this Yosys writes `cell <type> <short name>  # <real name>`: the real name is in the comment
        m = _CELL.match(line)
        if m:
            k = new.get((m.group(3) or m.group(2)).lstrip("\\"))
            if k is not None:
                line = f"{m.group(1)}\\flop_{k}"
        out.append(line)
    return "\n".join(out) + "\n"


def cut_flops(il_text: str) -> str:
    """Cut every flip-flop named `flop_<k>` out of an RTLIL text: its Q net becomes driven by a new input port
    `flopin_<k>` and its D net feeds a new output port `flopout_<k>`. What is left is combinational, so a miter of two such
    designs compares the next-state and output logic for every state bit at once."""
    lines = il_text.splitlines()
    out: list[str] = []
    ports: list[str] = []
    i = 0
    port_id = 100000
    while i < len(lines):
        m = _CELL.match(lines[i])
        km = re.match(r"^\\flop_(\d+)$", m.group(2)) if m else None
        if not km:
            out.append(lines[i])
            i += 1
            continue
        k = km.group(1)
        while out and out[-1].strip().startswith("attribute"):
            out.pop()
        q = d = None
        i += 1
        while lines[i].strip() != "end":
            c = re.match(r"^\s*connect \\([QD]) (.*?)(?:\s+#.*)?$", lines[i])
            if c:
                q, d = (c.group(2).strip(), d) if c.group(1) == "Q" else (q, c.group(2).strip())
            i += 1
        i += 1
        if q is None or d is None:
            raise ValueError(f"flop_{k} has no Q or D connection")
        port_id += 2
        ports += [f"  wire input {port_id} \\flopin_{k}", f"  wire output {port_id + 1} \\flopout_{k}",
                  f"  connect {q} \\flopin_{k}", f"  connect \\flopout_{k} {d}"]
    last = max(j for j, ln in enumerate(out) if ln == "end")          # the end of the (only) module
    out[last:last] = ports
    return "\n".join(out) + "\n"


@dataclass
class Design:
    ports: dict[str, tuple[str, int]]           # name -> (direction, width)
    clocks: dict[str, set]                      # edge ("pos", "neg") -> set of clock net ids
    flops: list[tuple[str, frozenset]]          # per flip-flop bit: (cell name, every public name of its output net)
    clock_bits: dict[str, int] = field(default_factory=dict)   # input port name -> net id (single bit ports)


def _polarity(ctype: str) -> str:
    m = re.match(r"^\$_[A-Z]+_([PN])", ctype)
    return "pos" if (m is None or m.group(1) == "P") else "neg"


def load_design(json_text: str, top: str) -> Design:
    mod = json.loads(json_text)["modules"][top]
    cand: dict[int, list[str]] = {}
    for n, w in mod["netnames"].items():
        if n.startswith("$"):
            continue
        for i, b in enumerate(w["bits"]):
            if isinstance(b, int):
                cand.setdefault(b, []).append(n if len(w["bits"]) == 1 else f"{n}[{i + w.get('offset', 0)}]")
    ports = {n: (p["direction"], len(p["bits"])) for n, p in mod["ports"].items()}
    clock_bits = {n: p["bits"][0] for n, p in mod["ports"].items() if len(p["bits"]) == 1 and p["direction"] == "input"}
    clocks: dict[str, set] = {}
    flops: list[tuple[str, frozenset]] = []
    for cname, c in mod["cells"].items():
        if not FLOP_TYPES.match(c["type"]):
            continue
        conn = c["connections"]
        clk = conn.get("C") or conn.get("CLK") or []
        clocks.setdefault(_polarity(c["type"]), set()).update(b for b in clk if isinstance(b, int))
        for q in conn.get("Q", []):
            flops.append((cname, frozenset(cand.get(q, ())) if isinstance(q, int) else frozenset()))
    return Design(ports, clocks, flops, clock_bits)


def check_ports(gold: Design, gate: Design) -> list[str]:
    msgs = []
    for n in sorted(set(gold.ports) | set(gate.ports)):
        if n not in gate.ports:
            msgs.append(f"port '{n}' is in the reference and not in the netlist")
        elif n not in gold.ports:
            msgs.append(f"port '{n}' is in the netlist and not in the reference")
        elif gold.ports[n] != gate.ports[n]:
            msgs.append(f"port '{n}': reference has {gold.ports[n][0]} width {gold.ports[n][1]}, "
                        f"netlist has {gate.ports[n][0]} width {gate.ports[n][1]}")
    return msgs


def check_clocks(design: Design, side: str, clock_port: str) -> list[str]:
    """Every flip-flop must be clocked by the clock port itself on the rising edge."""
    clk = design.clock_bits.get(clock_port)
    msgs = []
    if "neg" in design.clocks:
        msgs.append(f"{side}: flip-flops on the falling edge: not supported by this check")
    nets = design.clocks.get("pos", set())
    if nets and nets != ({clk} if clk is not None else set()):
        msgs.append(f"{side}: a flip-flop is not clocked directly by '{clock_port}' "
                    "(an inverter, a gate or another signal is in its clock path)")
    return msgs


def pair_flops(gold: list[tuple[str, frozenset]], gate: list[tuple[str, frozenset]]) -> list[tuple[str, str]] | None:
    """One-to-one pairing of the flip-flops by a shared net name (the way `equiv_make` pairs wires), or None."""
    if len(gold) != len(gate):
        return None
    owner: dict[str, int] = {}
    for i, (_, names) in enumerate(gold):
        for n in names:
            owner.setdefault(n, i)
    used: set[int] = set()
    pairs = []
    for cname, names in gate:
        free = {owner[n] for n in names if n in owner} - used
        if not free:
            return None
        i = min(free)
        used.add(i)
        pairs.append((gold[i][0], cname))
    return pairs


@dataclass
class Plan:
    pairs: list[tuple[str, str]] | None = None        # set when phase 2 can run
    outcome: "Outcome | None" = None                  # set when phase 1 already decides
    gold: Design | None = None


def plan(top: str, clock_port: str, gold_json: str, gate_json: str) -> Plan:
    """Phase 1 decisions from the two prepared designs: ports, clocks, pairing."""
    gold, gate = load_design(gold_json, top), load_design(gate_json, top)
    msgs = check_ports(gold, gate)
    if msgs:
        return Plan(outcome=Outcome("failed", "ports differ", messages=msgs))
    msgs = check_clocks(gold, "reference", clock_port) + check_clocks(gate, "netlist", clock_port)
    if msgs:
        return Plan(outcome=Outcome("failed", "clock path differs", messages=msgs))
    pairs = pair_flops(gold.flops, gate.flops)
    if pairs is None:
        return Plan(outcome=Outcome("unverified", "flip-flops do not pair up by name", messages=[
            f"the reference has {len(gold.flops)} flip-flop bits and the netlist {len(gate.flops)}; they cannot be compared "
            "one to one (a re-encoded state machine or a merged register), so no verdict is possible"]))
    return Plan(pairs=pairs, gold=gold)


_STAT = re.compile(r"Found (\d+) \$equiv cells in equiv:\s+Of those cells (\d+) are proven and (\d+) are unproven", re.S)
_UNPROVEN = re.compile(r"^\s*Unproven \$equiv cell .*?: (\S+) (\S+)", re.M)


@dataclass
class Outcome:
    status: str            # "proved" | "failed" | "unverified" | "error"
    detail: str = ""
    points: int = 0
    unproven: int = 0
    messages: list[str] = field(default_factory=list)

    @property
    def passed(self):
        return {"proved": True, "failed": False}.get(self.status)


_SAT_OK = re.compile(r"SAT proof finished - no model found: SUCCESS")
_SAT_FAIL = re.compile(r"SAT proof finished - model found: FAIL")


def judge(gold: Design, log: str, returncode: int = 0) -> Outcome:
    """Decide from the phase 2 Yosys log: method A (the `equiv_status` summary) and method B (the SAT result)."""
    cut_error = returncode != 0 and "ERROR: No matching port" in log
    if returncode != 0 and not cut_error:
        return Outcome("error", f"Yosys stopped (exit {returncode})")
    m = _STAT.search(log)
    if m is None:
        return Outcome("error", "no equivalence summary in the Yosys log")
    points, unproven = int(m.group(1)), int(m.group(3))
    out_bits = sum(w for d, w in gold.ports.values() if d == "output")
    if _SAT_FAIL.search(log):
        bad = _UNPROVEN.findall(log)
        names = ", ".join(sorted({a for a, _ in bad})[:4])
        return Outcome("failed", f"the cut miter finds a difference ({unproven} of {points} points unproven in method A)",
                       points, unproven, ["the netlist differs from the reference" + (f" at: {names}" if names else "")])
    if cut_error or not _SAT_OK.search(log):
        return Outcome("unverified", "the cut miter did not run to a result", points, unproven,
                       ["the flip-flops of the two designs could not be cut into the same ports"])
    if points < max(out_bits, 1):
        return Outcome("unverified", f"only {points} comparison points for {out_bits} output bits", points, unproven,
                       ["the designs share too few wire names to compare every output"])
    if unproven:
        return Outcome("unverified", f"method B proves it, method A leaves {unproven} of {points} points unproven", points,
                       unproven, ["the two methods disagree: not accepted"])
    return Outcome("proved", f"{points} points, {len(gold.flops)} flip-flops", points, 0)
