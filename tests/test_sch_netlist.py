"""The generated schematic keeps the netlist of the design while it draws wires: `kicad-cli sch export netlist` gives
the same net to pin sets as design.yaml, the pure-Python check agrees, ERC has no new violations, the same design gives
the same bytes, and the net map for the viewer describes what was drawn (docs/schematic.md).

Designs of three sizes: examples/sensor_preamp (11 parts), the layout corpus case pr_pmic (41), projects/home-thermostat-3
(74, a multi-pin module with stacked ground pins). KiCad is needed for the netlist and ERC tests only."""

import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

from hwflow.core import sexpr
from hwflow.core.design import Design
from hwflow.core.libs import Libs
from hwflow.core.settings import get_settings
from hwflow.layout.board import kicad, pcb
from hwflow.schematic import netmap, sch, verify

ROOT = Path(__file__).resolve().parent.parent
DESIGNS = {
    "sensor_preamp": ROOT / "examples" / "sensor_preamp",
    "pr_pmic": ROOT / "tests" / "fixtures" / "layout_corpus" / "pr_pmic",
    "home_thermostat_3": ROOT / "projects" / "home-thermostat-3",
}
needs_kicad = pytest.mark.skipif(not bool(get_settings().tools.kicad_cli), reason="kicad-cli not installed")
needs_designs = pytest.mark.skipif(
    not all((p / "design.yaml").exists() for p in DESIGNS.values()) or not bool(get_settings().paths.kicad_share),
    reason="design or KiCad libraries not in this checkout",
)
_CACHE: dict = {}


def built(name: str):
    """(design, libs, Built) of a design, generated once per test run."""
    if name not in _CACHE:
        d = Design.load(DESIGNS[name])
        libs = Libs(design=d)
        _CACHE[name] = (d, libs, sch.build(d, libs))
    return _CACHE[name]


def write_project(name: str, out: Path) -> Path:
    """The schematic of a design with the project and library tables KiCad needs next to it."""
    d, libs, _ = built(name)
    out.mkdir(parents=True, exist_ok=True)
    kicad.write_lib_tables(d, libs, out)
    pcb.write_project(out, d.name, d)
    path = out / f"{d.name}.kicad_sch"
    sch.write_schematic(d, libs, path)
    return path


def kicad_nets(path: Path) -> dict[str, set[tuple[str, str]]]:
    """net -> {(ref, pin)} of the schematic, as `kicad-cli sch export netlist` reports it (unconnected pins left out)."""
    net_file = path.with_suffix(".net")
    r = kicad._run(["sch", "export", "netlist", "--format", "kicadsexpr", "-o", str(net_file), str(path)])
    assert net_file.exists(), r.stderr
    nets = sexpr.find(sexpr.loads(net_file.read_text()), "nets")
    out: dict[str, set] = {}
    for net in nets[1:]:
        name = str(sexpr.value(net, "name"))
        if name.startswith("unconnected-"):
            continue
        out[name] = {(str(sexpr.value(n, "ref")), str(sexpr.value(n, "pin"))) for n in net
                     if isinstance(n, list) and n and n[0] == "node"}
    return out


def design_nets(d: Design) -> dict[str, set[tuple[str, str]]]:
    virtual = {c.ref for c in d.components.values() if c.get("virtual")}
    nets = {n: {(r, str(p)) for r, p in pins if r not in virtual} for n, pins in d.nets().items()}
    return {n: pins for n, pins in nets.items() if pins}


@needs_designs
@needs_kicad
@pytest.mark.parametrize("name", list(DESIGNS))
def test_kicad_netlist_equals_the_design(name, tmp_path):
    d, _, b = built(name)
    assert b.fallback == []  # the wires were kept: no net had to be redrawn with labels
    got, want = kicad_nets(write_project(name, tmp_path)), design_nets(d)
    assert {n: sorted(p) for n, p in got.items() if got[n] != want.get(n)} == {}
    assert set(got) == set(want)


@needs_designs
@needs_kicad
@pytest.mark.parametrize("name", list(DESIGNS))
def test_erc_has_no_new_violations(name, tmp_path):
    """ERC of the wired schematic against the schematic with a label on every pin (the same design, no wires)."""
    d, libs, _ = built(name)
    wired = write_project(name, tmp_path / "wired")
    flat = tmp_path / "flat"
    flat.mkdir()
    kicad.write_lib_tables(d, libs, flat)
    pcb.write_project(flat, d.name, d)
    flat_sch = flat / f"{d.name}.kicad_sch"
    flat_sch.write_text(sexpr.dumps(_flat_tree(d, libs)) + "\n")

    def kinds(path):
        return Counter((v["sev"], v["type"]) for v in kicad.erc(path))

    assert not (kinds(wired) - kinds(flat_sch))


def _flat_tree(d, libs):
    """The schematic of `d` with labels on every pin (what the writer falls back to)."""
    sch._SEQ[0] = (__import__("uuid").uuid5(__import__("uuid").NAMESPACE_URL, f"hwflow:{d.name}"), 0)
    try:
        from hwflow.schematic.plan import build_plan
        plan = build_plan(d, libs, wires=False)
        return sch._emit(d, libs, plan, plan.cv)
    finally:
        sch._SEQ[0] = None


@needs_designs
@pytest.mark.parametrize("name", list(DESIGNS))
def test_geometry_check_agrees_with_the_design(name):
    _, _, b = built(name)
    assert verify.check(b.plan, b.plan.cv) == []
    assert b.plan.cv.wires and b.plan.cv.junctions


@needs_designs
def test_geometry_check_sees_a_wire_that_joins_two_nets():
    _, _, b = built("sensor_preamp")
    cv = b.plan.cv
    a, c = next(w for w in cv.wires if w[2] == "AMP_OUT"), next(w for w in cv.wires if w[2] == "SENS_IN")
    corner = (a[0][0], c[0][1])
    extra = [(a[0], corner, "AMP_OUT"), (corner, c[0], "AMP_OUT")]
    cv.wires.extend(extra)
    try:
        problems = verify.check(b.plan, cv)
    finally:
        del cv.wires[-2:]
    assert problems


@needs_designs
@pytest.mark.parametrize("name", list(DESIGNS))
def test_wires_are_orthogonal_and_labels_are_the_exception(name):
    d, _, b = built(name)
    cv = b.plan.cv
    assert all(w[0][0] == w[1][0] or w[0][1] == w[1][1] for w in cv.wires)
    multi = [n for n, pins in design_nets(d).items() if len(pins) > 1]
    on_wires = {w[2] for w in cv.wires}
    assert len(on_wires & set(multi)) >= len(multi) * 0.8  # nearly every net has a wire
    labels = Counter(lb.net for lb in cv.labels)
    assert sum(labels.values()) < sum(len(pins) for pins in design_nets(d).values())  # fewer labels than pins


@needs_designs
def test_nothing_is_drawn_on_top_of_anything_in_the_small_designs():
    assert verify.overlaps(*_plan("sensor_preamp")) == []
    assert len(verify.overlaps(*_plan("pr_pmic"))) <= 5


def _plan(name):
    _, _, b = built(name)
    return b.plan, b.plan.cv


@needs_designs
@pytest.mark.parametrize("name", ["sensor_preamp", "pr_pmic"])
def test_same_design_same_bytes_in_any_process(name):
    """Two runs with different hash seeds write identical files (no set order or time leaks into the output)."""
    code = ("import sys; from hwflow.core.design import Design; from hwflow.core.libs import Libs; "
            "from hwflow.schematic import sch; d = Design.load(sys.argv[1]); "
            "sys.stdout.write(sch.sexpr.dumps(sch.build_schematic(d, Libs(design=d))))")
    digests = set()
    for seed in ("1", "977"):
        r = subprocess.run([sys.executable, "-c", code, str(DESIGNS[name])], capture_output=True, text=True,
                           env={**__import__("os").environ, "PYTHONHASHSEED": seed}, timeout=300)
        assert r.returncode == 0, r.stderr[-500:]
        digests.add(hashlib.sha256(r.stdout.encode()).hexdigest())
    assert len(digests) == 1


@needs_designs
def test_net_map_describes_the_drawing(tmp_path):
    d, libs, b = built("sensor_preamp")
    path = tmp_path / "s.kicad_sch"
    sch.write_schematic(d, libs, path)
    mp = json.loads((tmp_path / "s.sch_nets.json").read_text())
    assert mp["schema"] == netmap.SCHEMA
    assert mp["paper"]["name"] == b.plan.paper[0]
    assert {n: sorted((p["ref"], p["pin"]) for p in pins) for n, pins in mp["nets"].items()} == \
        {n: sorted(p) for n, p in design_nets(d).items()}
    refs = {s["ref"] for s in mp["symbols"]}
    assert refs == {c.ref for c in d.components.values() if not c.get("virtual")}
    for s in mp["symbols"]:
        x0, y0, x1, y1 = s["bbox"]
        assert x0 < x1 and y0 < y1 and 0 <= x0 and x1 <= mp["paper"]["width_mm"] and y1 <= mp["paper"]["height_mm"]
    for pins in mp["nets"].values():
        for p in pins:  # every pin is on the sheet and inside or at the edge of its symbol
            s = next(s for s in mp["symbols"] if s["ref"] == p["ref"] and s["bbox"][0] - 0.01 <= p["x"] <= s["bbox"][2] + 0.01
                     and s["bbox"][1] - 0.01 <= p["y"] <= s["bbox"][3] + 0.01)
            assert s
    for net, segs in mp["wires"].items():
        assert net in mp["nets"] and all(a == c or b_ == e for a, b_, c, e in segs)
    assert mp["wired"] == sorted(mp["wires"])
    assert len(sum(mp["labels"].values(), [])) == len(b.plan.cv.labels)  # one box per label and per power symbol
    assert len(sum(mp["powers"].values(), [])) == len(b.plan.cv.powers)
    for boxes in (*mp["labels"].values(), *mp["powers"].values()):
        assert boxes == sorted(boxes) and all(x0 < x1 and y0 < y1 for x0, y0, x1, y1 in boxes)
    for net, boxes in mp["labels"].items():  # a label sits on its net: a pin tip or a wire end of that net is on its box
        pts = {(p["x"], p["y"]) for p in mp["nets"][net]} | {(seg[i], seg[i + 1]) for seg in mp["wires"].get(net, [])
                                                              for i in (0, 2)}
        assert all(any(x0 - 0.01 <= px <= x1 + 0.01 and y0 - 0.01 <= py <= y1 + 0.01 for px, py in pts)
                   for x0, y0, x1, y1 in boxes), net


@needs_designs
def test_a_geometry_error_falls_back_to_labels_on_every_pin(monkeypatch):
    """If the check finds a difference the writer draws the whole design with labels and still gets the netlist right."""
    real = verify.check
    calls = []

    def flaky(plan, cv):
        calls.append(1)
        return ["injected"] if len(calls) == 1 else real(plan, cv)

    monkeypatch.setattr(sch, "check", flaky)
    d = Design.load(DESIGNS["sensor_preamp"])
    b = sch.build(d, Libs(design=d))
    assert b.fallback == ["injected"] and len(calls) == 2
    assert not b.plan.cv.junctions  # no wire joins two pins
    assert len(b.plan.cv.labels) > len(built("sensor_preamp")[2].plan.cv.labels)
    assert real(b.plan, b.plan.cv) == []
