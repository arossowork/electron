"""Generated schematics keep all placed content on their drawing sheet, on the smallest standard sheet that holds it."""

import pytest
import yaml

from hwflow import sch, sexpr
from hwflow.core.settings import get_settings
from hwflow.design import Design
from hwflow.libs import Libs

needs_kicad_libs = pytest.mark.skipif(
    not bool(get_settings().paths.kicad_share), reason="KiCad libraries not installed"
)


def _design(tmp_path, count, ground_count=1):
    raw = {
        "project": "sheet_size",
        "board": {"width_mm": 30, "height_mm": 20, "layers": 2},
        "nets": {f"GND{i}": {"class": "ground"} for i in range(ground_count)},
        "components": {
            f"R{i}": {
                "value": "10k", "symbol": "Device:R", "footprint": "Resistor_SMD:R_0603_1608Metric",
                "pins": {"1": f"SIGNAL_{i}", "2": f"GND{i % ground_count}"},
            }
            for i in range(count)
        },
    }
    (tmp_path / "design.yaml").write_text(yaml.safe_dump(raw))
    d = Design.load(tmp_path)
    return d, Libs(design=d)


def _assert_content_inside_page(tree, libs):
    paper = sexpr.find(tree, "paper")
    sizes = {"A4": (297, 210), "A3": (420, 297), "A2": (594, 420), "A1": (841, 594), "A0": (1189, 841)}
    width, height = sizes[paper[1]] if paper[1] in sizes else map(float, paper[2:4])
    for item in tree:
        if not isinstance(item, list) or not item:
            continue
        at = sexpr.find(item, "at")
        if at is None:
            continue
        x, y = map(float, at[1:3])
        assert 0 <= x <= width and 0 <= y <= height
        if item[0] == "symbol":
            symbol = libs.symbol(str(sexpr.value(item, "lib_id")))
            unit = int(sexpr.value(item, "unit"))
            for prop in sexpr.find_all(item, "property"):
                effects = sexpr.find(prop, "effects")
                if sexpr.find(effects, "hide"):
                    continue
                px, py = map(float, sexpr.find(prop, "at")[1:3])
                field_width = 1.27 * len(prop[2])
                justify = sexpr.find(effects, "justify") or []
                left, right = (px, px + field_width) if "left" in justify else (px - field_width / 2, px + field_width / 2)
                assert 0 <= left <= right <= width
                assert 0 <= py - 1.27 <= py + 1.27 <= height
            for pin in symbol["pins"]:
                if pin["unit"] in (0, unit):
                    assert 0 <= x + pin["x"] <= width
                    assert 0 <= y - pin["y"] <= height
        elif item[0] == "global_label":
            length = 1.27 * 0.92 * len(item[1]) + 2.5
            dx, dy = {0: (length, 0), 90: (0, -length), 180: (-length, 0), 270: (0, length)}[int(at[3])]
            assert 0 <= x + dx <= width
            assert 0 <= y + dy <= height


def _refs(tree):
    """Reference of every real part (power symbols and flags have `#` references)."""
    out = []
    for item in tree:
        if isinstance(item, list) and item and item[0] == "symbol":
            ref = next(str(p[2]) for p in sexpr.find_all(item, "property") if p[1] == "Reference")
            if not ref.startswith("#"):
                out.append(ref)
    return out


@needs_kicad_libs
def test_small_schematic_uses_the_smallest_sheet(tmp_path):
    d, libs = _design(tmp_path, 3)
    tree = sch.build_schematic(d, libs)
    assert sexpr.find(tree, "paper") == ["paper", "A4"]
    _assert_content_inside_page(tree, libs)


@needs_kicad_libs
@pytest.mark.parametrize("count,ground_count", [(160, 1), (50, 50)])
def test_large_schematic_sheet_contains_every_component_and_label(tmp_path, count, ground_count):
    d, libs = _design(tmp_path, count, ground_count)
    tree = sch.build_schematic(d, libs)
    paper = sexpr.find(tree, "paper")
    assert paper[1] in ("A3", "A2", "A1", "A0", "User")
    assert sorted(_refs(tree)) == sorted(f"R{i}" for i in range(count))
    grounds = [item for item in tree if isinstance(item, list) and item and item[0] == "symbol"
               and sexpr.value(item, "lib_id") == "power:GND"]
    assert len(grounds) >= ground_count  # a power symbol on every ground net (and the ERC flag of each)
    _assert_content_inside_page(tree, libs)


def test_canvas_connect_marks_routed_nodes_occupied():
    """A* wires committed by Canvas.connect() occupy their grid nodes so later nets cannot cross them."""
    from types import SimpleNamespace

    from hwflow.schematic.canvas import Canvas
    from hwflow.schematic.plan import Rails

    cv = Canvas(Rails({}))

    def make_pin(net: str, tip: tuple[int, int], esc: tuple[int, int]):
        part = SimpleNamespace(tip=lambda _p, t=tip: t)
        p = SimpleNamespace(part=part, net=net)
        cv.occ[tip] = net
        cv.occ[esc] = net
        cv.special.add(tip)
        cv.add_edges(net, [tip, esc])
        return p

    # Net A connects horizontally across y=0 from x=0 to x=6
    a1 = make_pin("NET_A", (-1, 0), (0, 0))
    a2 = make_pin("NET_A", (7, 0), (6, 0))
    # Net B wants to cross vertically at x=3 from y=-3 to y=3
    b1 = make_pin("NET_B", (3, -4), (3, -3))
    b2 = make_pin("NET_B", (3, 4), (3, 3))

    cv.connect("NET_A", [a1, a2], max_span=30)
    a_tree = cv.node_tree[(0, 0)]
    assert (3, 0) in a_tree.nodes
    for n in a_tree.nodes:
        assert cv.occ.get(n) == "NET_A"

    cv.connect("NET_B", [b1, b2], max_span=30)
    b_tree = cv.node_tree[(3, -3)]
    assert b_tree is cv.node_tree[(3, 3)]
    # Net B must route around Net A without sharing a single grid node
    assert not (a_tree.nodes & b_tree.nodes)


def test_emit_embeds_pos_power_symbol_for_unrailed_flag_and_avoids_pwr_ref_collision():
    """Flags for nets absent from plan.rails embed power:+3V3 and never collide with #PWR refs above 900."""
    from types import SimpleNamespace

    from hwflow.schematic import sch as sch_mod
    from hwflow.schematic.canvas import Canvas, PowerSym
    from hwflow.schematic.plan import Plan, Rails

    class FakeLibs:
        def symbol(self, lib_id: str):
            return {"tree": ["symbol", lib_id], "props": {}}

    rails = Rails({"GND": "ground"})
    cv = Canvas(rails)
    # 902 existing ground power symbols (#PWR001 .. #PWR902), no positive rails at all
    for i in range(902):
        cv.powers.append(PowerSym(net="GND", kind="ground", node=(i, 0), rot=0, text=None, ref=f"#PWR{i + 1:03d}"))

    design = SimpleNamespace(name="demo", raw={})
    plan = Plan(
        design=design,
        parts=[],
        groups=[],
        rails=rails,
        flags=["CUSTOM_VAUX"],  # not in rails.kinds -> defaults to "pos" (power:+3V3)
        flag_box=(0, 10, 20, 20),
        paper=("A4", 297.0, 210.0),
        nets={},
        cv=cv,
    )
    sch_mod._SEQ[0] = (__import__("uuid").uuid5(__import__("uuid").NAMESPACE_URL, "hwflow:demo"), 0)
    try:
        tree = sch_mod._emit(design, FakeLibs(), plan, cv)
    finally:
        sch_mod._SEQ[0] = None

    lib_syms = sexpr.find(tree, "lib_symbols")
    embedded_ids = {item[1] for item in lib_syms[1:] if isinstance(item, list) and item[0] == "symbol"}
    assert "power:+3V3" in embedded_ids
    assert "power:PWR_FLAG" in embedded_ids

    pwr_refs = [
        str(next(p[2] for p in sexpr.find_all(item, "property") if p[1] == "Reference"))
        for item in tree
        if isinstance(item, list) and item and item[0] == "symbol"
        and str(sexpr.value(item, "lib_id")).startswith("power:")
        and str(sexpr.value(item, "lib_id")) != "power:PWR_FLAG"
    ]
    assert len(pwr_refs) == 903
    assert len(set(pwr_refs)) == 903  # no collision on #PWR901/#PWR902
    assert "#PWR903" in pwr_refs
