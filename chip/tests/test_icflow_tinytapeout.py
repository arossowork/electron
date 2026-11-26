"""The `tinytapeout` target profile without docker: vendored data, check rules, port contract, config generation, the
signoff checks on LEF, DEF, netlist and GDS (real LEF and netlist cut from runs, a written GDS), info.yaml, and the
stage hooks on a fabricated run directory."""

import json
import re
import shutil
from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from conftest import EXAMPLES, edit_yaml
from tt_helpers import FIX, TOP, fake_run, good_gds, ports_json, write_gds

from icflow import settings
from icflow.core.load import load_project
from icflow.core.profiles import PROFILES, CheckResult
from icflow.core.validate import check_project
from icflow.pipeline.result import ERROR, FAIL, PASS, StageResult
from icflow.pipeline.report import render
from icflow.pipeline.stages import StageContext, gds
from icflow.pipeline.stages._flow import mounts
from icflow.pipeline.stages._profile import apply_profile_checks
from icflow.profiles.tinytapeout import outputs as tt_outputs
from icflow.profiles.tinytapeout import ports as tt_ports
from icflow.profiles.tinytapeout import signoff as tt_signoff
from icflow.profiles.tinytapeout import tech as tt
from icflow.profiles.tinytapeout.config import config as tt_config
from icflow.profiles.tinytapeout.config import for_pinned_librelane
from icflow.profiles.tinytapeout.lefdef import ParseError, parse_def, parse_lef
from icflow.tools import librelane
from icflow.tools.gds import GdsError, point_in_polygon, read_gds
from icflow.tools.runner import FakeRunner

@pytest.fixture
def example(tmp_path):
    """Like the conftest fixture, but a project can be copied more than once per test."""
    count = [0]

    def make(name="tt_counter") -> Path:
        count[0] += 1
        dst = tmp_path / f"{name}{count[0]}"
        shutil.copytree(EXAMPLES / name, dst, ignore=shutil.ignore_patterns("build"))
        return dst
    return make


PDKS = ["sky130A", "gf180mcuD"]
TT_EXAMPLES = ["tt_counter", "tt_uart"]


def codes(path, pdk=None, severity="error"):
    _, issues = check_project(path, pdk)
    return sorted(i.code for i in issues if i.severity == severity)


def messages(path, code, pdk=None):
    _, issues = check_project(path, pdk)
    return [i.message for i in issues if i.code == code]


# ---- vendored data --------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("pdk", PDKS)
def test_every_tile_key_has_a_template_with_the_tile_size_and_43_pins(pdk):
    keys = tt.tile_keys(pdk)
    assert "1x1" in keys and "micro" not in keys
    for key in keys:
        t = parse_def(tt.def_template(pdk, key).read_text())
        w, h = tt.tile_sizes(pdk)[key]
        assert t.die == (0, 0, int(w * 1000), int(h * 1000)), key
        assert len(t.pins) == 43
        assert {n.split("[")[0] for n in t.pins} == {"clk", "ena", "rst_n", "ui_in", "uo_out", "uio_in", "uio_out", "uio_oe"}


def test_tile_sizes_of_the_two_pdks():
    assert tt.tile_sizes("sky130A")["1x1"] == (Decimal("161"), Decimal("111.52"))
    assert tt.tile_sizes("gf180mcuD")["1x1"] == (Decimal("346.64"), Decimal("160.72"))
    assert "2x1" in tt.tile_keys("gf180mcuD") and "2x1" not in tt.tile_keys("sky130A")


def test_template_config_has_no_comment_keys_and_the_documented_values():
    cfg = tt.template_config()
    assert "//" not in cfg and cfg["PL_TARGET_DENSITY_PCT"] == 60 and cfg["RUN_KLAYOUT_DRC"] == 0
    assert cfg["FP_PDN_VPITCH"] == 38.87 and cfg["MAGIC_WRITE_LEF_PINONLY"] == 1


def test_source_and_license_ship_with_the_data():
    text = (tt.DATA / "SOURCE.md").read_text()
    assert "21568ef7dc774bfadfd3ff6793f36f8437d088b2" in text and "Apache License 2.0" in text
    assert "Apache License" in (tt.DATA / "LICENSE").read_text()


def test_data_is_part_of_the_package_directory():
    import icflow
    assert tt.DATA.is_relative_to(Path(icflow.__file__).parent)


# ---- check rules ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", TT_EXAMPLES)
@pytest.mark.parametrize("pdk", PDKS)
def test_examples_pass_check_on_both_pdks(name, pdk):
    project, issues = check_project(EXAMPLES / name, pdk)
    assert project is not None and issues == []
    assert project.die.utilization is None and project.target.options["tiles"] == "1x1"


def test_die_is_optional_with_a_profile_and_required_without(example):
    p = example("tt_counter")
    assert "die" not in yaml.safe_load((p / "chip.yaml").read_text()) and codes(p) == []
    edit_yaml(p / "chip.yaml", lambda d: d.pop("target"))
    assert codes(p) == ["missing-key"]


def test_die_together_with_the_profile_is_an_error(example):
    p = example("tt_counter")
    edit_yaml(p / "chip.yaml", lambda d: d.update(die={"utilization": 0.5}))
    assert codes(p) == ["die-fixed-by-profile"]
    assert "remove `die`" in messages(p, "die-fixed-by-profile")[0]


@pytest.mark.parametrize("mutate,code", [
    (lambda d: d.update(top="counter8_top"), "top-prefix"),
    (lambda d: d["target"].update(tiles="9x9"), "bad-value"),
    (lambda d: d["target"].update(tiles="micro"), "bad-value"),
    (lambda d: d["target"].pop("tiles"), "missing-key"),
    (lambda d: d.update(clocks=[{"port": "clock", "period_ns": 20}]), "clock-port"),
    (lambda d: d["target"].pop("info"), "missing-key"),
    (lambda d: d["target"]["info"].pop("author"), "missing-key"),
    (lambda d: d["target"]["info"].update(title=""), "missing-key"),
    (lambda d: d["target"]["info"].update(titel="x"), "unknown-key"),
    (lambda d: d["target"]["pinout"].update({"ui[8]": "x"}), "unknown-key"),
    (lambda d: d["target"].update(pinout={}), "empty-pinout"),
    (lambda d: d["target"].pop("pinout"), "empty-pinout"),
    (lambda d: d.update(description=""), "missing-key"),
    (lambda d: d["target"].update(tile="1x1"), "unknown-key"),
])
def test_profile_rules_fire(example, mutate, code):
    p = example("tt_counter")
    edit_yaml(p / "chip.yaml", mutate)
    assert code in codes(p)


def test_tiles_error_lists_the_valid_keys_of_the_pdk(example):
    p = example("tt_counter")
    edit_yaml(p / "chip.yaml", lambda d: d["target"].update(tiles="2x1"))
    assert "2x1" not in " ".join(re.findall(r"valid keys: ([^(]*)", messages(p, "bad-value", "sky130A")[0])[0].split(", "))
    assert "1x1, 1x2, 2x2" in messages(p, "bad-value", "sky130A")[0]
    assert codes(p, "gf180mcuD") == []                     # 2x1 is a gf180mcuD tile


def test_unsupported_pdk_has_no_profile_data(example):
    p = example("tt_counter")
    assert "profile-pdk" in codes(p, "ihp-sg13g2")


def test_fast_clock_is_a_warning_with_its_source(example):
    p = example("tt_counter")
    edit_yaml(p / "chip.yaml", lambda d: d.update(clocks=[{"port": "clk", "period_ns": 10}]))
    assert codes(p) == [] and codes(p, severity="warning") == ["clock-too-fast"]
    assert "specs/clock" in messages(p, "clock-too-fast")[0]
    edit_yaml(p / "chip.yaml", lambda d: d.update(clocks=[{"port": "clk", "period_ns": 15.2}]))
    assert codes(p, severity="warning") == []


def test_two_sources_with_one_name_clash(example):
    p = example("tt_counter")
    (p / "rtl2").mkdir()
    shutil.copy(p / "rtl/tt_um_icflow_counter.v", p / "rtl2/tt_um_icflow_counter.v")
    edit_yaml(p / "chip.yaml", lambda d: d.update(sources=["rtl/*.v", "rtl2/*.v"]))
    assert "source-name-clash" in codes(p)


def test_a_profile_free_project_is_untouched(example):
    p = example("counter8")
    project, issues = check_project(p)
    assert issues == [] and project.target is None
    assert librelane.profile_config(project) is None and all(m.container != tt.MOUNT for m in mounts(project))


# ---- port contract (synth) ------------------------------------------------------------------------------------------

def test_the_contract_accepts_the_fixture_ports():
    assert tt_ports.port_problems(ports_json()["modules"][TOP]["ports"]) == []


@pytest.mark.parametrize("change,needle", [
    ({"ena": None}, "port 'ena' is missing"),
    ({"uo_out": None}, "port 'uo_out' is missing (needs output [7:0])"),
    ({"uo_out": {"direction": "output", "bits": [1, 2, 3]}}, "port 'uo_out' is 3 bit wide, must be 8"),
    ({"ui_in": {"direction": "output", "bits": list(range(8))}}, "port 'ui_in' is output, must be input"),
    ({"clk": {"direction": "inout", "bits": [1]}}, "port 'clk' is inout, must be input"),
    ({"debug": {"direction": "output", "bits": [1]}}, "extra port 'debug'"),
    ({"VPWR": {"direction": "inout", "bits": [1]}}, "power ports are added by the flow"),
])
def test_port_contract_violations_are_named(change, needle):
    problems = tt_ports.port_problems(ports_json(**change)["modules"][TOP]["ports"])
    assert any(needle in p for p in problems), problems


def test_synth_hook_reads_the_yosys_header(example, tmp_path):
    project, _ = check_project(example("tt_counter"))
    fake_run(project.build_dir, "sky130A")
    (row,) = tt_ports.check_ports(project, project.target, project.build_dir)
    assert row.name == "top-ports" and row.passed
    header = project.build_dir / f"runs/icflow/05-yosys-jsonheader/{TOP}.h.json"
    header.write_text(json.dumps(ports_json(extra={"direction": "input", "bits": [1]}, uio_oe=None)))
    (row,) = tt_ports.check_ports(project, project.target, project.build_dir)
    assert not row.passed and "port 'uio_oe' is missing" in row.message and "extra port 'extra'" in row.message
    header.unlink()
    with pytest.raises(FileNotFoundError):
        tt_ports.check_ports(project, project.target, project.build_dir)


def test_profile_checks_fold_into_the_stage_result(example):
    project, _ = check_project(example("tt_counter"))
    fake_run(project.build_dir, "sky130A")
    ctx = StageContext(project.dir, FakeRunner())
    ctx.project = project
    res = apply_profile_checks(ctx, "synth", StageResult("synth", PASS, {"cell_count": 5}))
    assert res.status == PASS and res.metrics["profile_violations"] == 0
    assert res.metrics["profile_checks"]["top-ports"]["passed"] is True
    (project.build_dir / f"runs/icflow/05-yosys-jsonheader/{TOP}.h.json").write_text(json.dumps(ports_json(ena=None)))
    res = apply_profile_checks(ctx, "synth", StageResult("synth", PASS))
    assert res.status == FAIL and res.metrics["profile_violations"] == 1
    assert "profile tinytapeout: top-ports: port 'ena' is missing" in res.messages[0]
    untouched = StageResult("synth", FAIL)
    assert apply_profile_checks(ctx, "synth", untouched) is untouched and "profile_checks" not in untouched.metrics
    assert "profile_checks" not in apply_profile_checks(ctx, "pnr", StageResult("pnr", PASS)).metrics
    (project.build_dir / f"runs/icflow/05-yosys-jsonheader/{TOP}.h.json").unlink()
    assert apply_profile_checks(ctx, "synth", StageResult("synth", PASS)).status == ERROR


# ---- config generation ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("pdk,suffix,metal", [("sky130A", "pg", "met4"), ("gf180mcuD", "pgvdd", "Metal4")])
def test_config_has_the_tiny_tapeout_variables(example, pdk, suffix, metal):
    project, _ = check_project(example("tt_counter"), pdk)
    cfg = librelane.make_config(project)
    w, h = tt.tile_sizes(pdk)["1x1"]
    assert cfg["DESIGN_NAME"] == TOP and cfg["VERILOG_FILES"] == [f"/project/rtl/{TOP}.v"]
    assert cfg["DIE_AREA"] == [0, 0, float(w), float(h)] and cfg["FP_SIZING"] == "absolute"
    assert "FP_CORE_UTIL" not in cfg
    assert cfg["FP_DEF_TEMPLATE"] == f"{tt.MOUNT}/def/tt_block_1x1_{suffix}.def"
    assert (cfg["VDD_PIN"], cfg["GND_PIN"], cfg["RT_MAX_LAYER"]) == ("VPWR", "VGND", metal)
    # the template config
    assert cfg["PL_TARGET_DENSITY_PCT"] == 60 and cfg["LEFT_MARGIN_MULT"] == 6 and cfg["FP_PDN_VPITCH"] == 38.87
    assert cfg["FP_PDN_MULTILAYER"] == 0 and cfg["MAGIC_WRITE_LEF_PINONLY"] == 1 and cfg["RUN_CTS"] == 1
    # the project's clock wins over the template's 20 ns
    assert cfg["CLOCK_PORT"] == "clk" and cfg["CLOCK_PERIOD"] == 20.0 and "//" not in cfg


def test_the_clock_of_the_project_overrides_the_template(example):
    p = example("tt_counter")
    edit_yaml(p / "chip.yaml", lambda d: d.update(clocks=[{"port": "clk", "period_ns": 25}]))
    project, _ = check_project(p)
    assert librelane.make_config(project)["CLOCK_PERIOD"] == 25.0


def test_template_switches_that_turn_signoff_off_are_forced_on(example):
    assert tt.template_config()["RUN_KLAYOUT_DRC"] == 0 and tt.template_config()["RUN_KLAYOUT_XOR"] == 0
    project, _ = check_project(example("tt_counter"))
    cfg = librelane.make_config(project)
    assert cfg["RUN_KLAYOUT_DRC"] is True and cfg["RUN_KLAYOUT_XOR"] is True
    assert not [k for k in librelane.SIGNOFF_SWITCHES if k in cfg and not cfg[k]]


def test_gf180_extras_are_the_33v_corners_under_the_names_of_the_pinned_librelane(example):
    project, _ = check_project(example("tt_counter"), "gf180mcuD")
    cfg = librelane.make_config(project)
    assert cfg["DEFAULT_CORNER"] == "nom_tt_025C_3v30" and len(cfg["STA_CORNERS"]) == 9
    assert set(cfg["CELL_LIBS"]) == {"*_tt_025C_3v30", "*_ss_125C_3v00", "*_ff_n40C_3v60"}
    assert all(p.endswith("__tt_025C_3v30.lib.gz") for p in cfg["CELL_LIBS"]["*_tt_025C_3v30"])
    assert not {"LIB", "LIB_SYNTH", "LIB_FASTEST", "LIB_SLOWEST", "VDD_PIN_VOLTAGE"} & set(cfg)
    sky, _ = check_project(example("tt_counter"), "sky130A")
    assert "CELL_LIBS" not in librelane.make_config(sky) and "STA_CORNERS" not in librelane.make_config(sky)


def test_pinned_translation_keeps_the_upstream_values():
    up = tt.TECHS["gf180mcuD"].config
    out = for_pinned_librelane(up)
    assert out["STA_CORNERS"] == up["STA_CORNERS"] and out["DEFAULT_CORNER"] == up["DEFAULT_CORNER"]
    assert out["CELL_LIBS"]["*_ss_125C_3v00"][0] == up["LIB"]["*_ss_125C_3v00"][0] + ".gz"
    assert for_pinned_librelane({}) == {} and up["LIB_SYNTH"].endswith(".lib")     # upstream data is not changed


@pytest.mark.parametrize("pdk", PDKS)
def test_template_is_mounted_read_only_and_the_config_is_deterministic(example, pdk):
    project, _ = check_project(example("tt_counter"), pdk)
    extra = tt_config(project, project.target)
    assert extra.mounts == ((tt.DATA / pdk / "def", f"{tt.MOUNT}/def"),)
    ms = mounts(project)
    assert [(m.container, m.read_only) for m in ms] == [(settings.PROJECT_MOUNT, True), (settings.BUILD_MOUNT, False),
                                                        (f"{tt.MOUNT}/def", True)]
    assert (ms[-1].host / f"tt_block_1x1_{tt.TECHS[pdk].def_suffix}.def").is_file()
    assert librelane.config_text(project) == librelane.config_text(project)


# ---- LEF, DEF and GDS readers ---------------------------------------------------------------------------------------

def test_gds_reader_roundtrip(tmp_path):
    f = tmp_path / "a.gds"
    write_gds(f, {"leaf": {"rects": {(5, 1): [(0, 0, 10, 10)]}}, "top": {"rects": {(7, 2): [(1, 2, 30, 40)]}, "refs": ["leaf"]}})
    g = read_gds(f, {(7, 2)})
    assert list(g.cells) == ["leaf", "top"] and g.top_cells() == ["top"] and abs(g.dbu_nm - 1.0) < 1e-9
    assert g.cells["top"].layers == {(7, 2)} and g.cells["leaf"].layers == {(5, 1)}
    assert g.cells["top"].polygons[(7, 2)] == [[(1, 2), (30, 2), (30, 40), (1, 40), (1, 2)]] and not g.cells["leaf"].polygons
    (tmp_path / "b.gds").write_bytes(b"\x00\x02\x00")
    with pytest.raises(GdsError):
        read_gds(tmp_path / "b.gds")


def test_point_in_polygon():
    sq = [(0, 0), (10, 0), (10, 10), (0, 10)]
    assert point_in_polygon(5, 5, sq) and point_in_polygon(0, 5, sq) and not point_in_polygon(11, 5, sq)


@pytest.mark.parametrize("pdk", PDKS)
def test_lef_reader_on_a_real_lef(pdk):
    lef = parse_lef((FIX / pdk / f"{TOP}.lef").read_text(), TOP)
    assert lef.origin == (0, 0) and lef.size == tuple(int(v * 1000) for v in tt.tile_sizes(pdk)["1x1"])
    assert len(lef.pins) == 45 and lef.pins["VGND"].use == "GROUND" and lef.pins["VPWR"].use == "POWER"
    assert lef.pins["uo_out[0]"].ports and all(p[0] == tt.TECHS[pdk].top_metal for p in lef.pins["VPWR"].ports)
    with pytest.raises(ParseError):
        parse_lef("MACRO other\nEND other\n", TOP)


def test_def_reader_rejects_a_broken_template():
    text = tt.def_template("sky130A", "1x1").read_text()
    with pytest.raises(ParseError):
        parse_def(text.replace("PINS 43", "PINS 44"))
    with pytest.raises(ParseError):
        parse_def(text.replace("DIEAREA ( 0 0 )", "DIEAREA ( 1 0 )"))


# ---- signoff checks -------------------------------------------------------------------------------------------------

def signoff_rows(example, pdk, edit=None, gds_kwargs=None, no_gds=False):
    """Run check_signoff on a fabricated run, after `edit(run_dir)` changed the final views."""
    project, _ = check_project(example("tt_counter"), pdk)
    run = fake_run(project.build_dir, pdk, gds=not no_gds)
    if gds_kwargs is not None:
        good_gds(run / "final/gds" / f"{TOP}.gds", pdk, (run / "final/lef" / f"{TOP}.lef").read_text(), **gds_kwargs)
    if edit:
        edit(run)
    return {r.name: r for r in tt_signoff.check_signoff(project, project.target, project.build_dir)}


def edit_lef(fn):
    def go(run):
        f = run / "final/lef" / f"{TOP}.lef"
        f.write_text(fn(f.read_text()))
    return go


@pytest.mark.parametrize("pdk", PDKS)
def test_real_outputs_pass_every_signoff_check(example, pdk):
    rows = signoff_rows(example, pdk)
    assert set(rows) == {"pin-check", "power-pin-check", "forbidden-layers", "top-cell-name", "cell-name-chars"}
    assert all(r.passed for r in rows.values()), {n: r.message for n, r in rows.items() if not r.passed}
    assert "43 signal pins and 2 power pins match tile 1x1" in rows["pin-check"].message


@pytest.mark.parametrize("pdk", PDKS)
@pytest.mark.parametrize("name,fn,needle", [
    ("moved", lambda t: t.replace("RECT 0.000 25.880 0.600 26.480", "RECT 0.000 25.880 0.600 26.680"), "other dimensions"),
    ("size", lambda t: re.sub(r"SIZE [0-9.]+ BY", "SIZE 150.000 BY", t), "differs from the template die"),
    ("origin", lambda t: t.replace("ORIGIN 0.000 0.000", "ORIGIN 1.000 0.000"), "LEF origin"),
    ("extra pin", lambda t: t.replace("  PIN clk\n", "  PIN debug\n    DIRECTION INPUT ;\n    PORT\n      LAYER met1 ;\n"
                                      "        RECT 1 1 2 2 ;\n    END\n  END debug\n  PIN clk\n"), "unexpected pin debug"),
    ("polygon", lambda t: t.replace("  PIN clk\n    DIRECTION INPUT ;\n    USE SIGNAL ;\n", "  PIN clk\n    DIRECTION INPUT ;\n    USE SIGNAL ;\n    PORT\n      POLYGON 0 0 1 0 1 1 ;\n    END\n"), "POLYGON"),
])
def test_pin_check_failures(example, pdk, name, fn, needle):
    text = (FIX / pdk / f"{TOP}.lef").read_text()
    if name == "moved":
        # a signal pin: take the first rectangle of `clk` whatever the PDK writes
        m = re.search(r"PIN clk\b.*?RECT (\S+) (\S+) (\S+) (\S+) ;", text, re.S)
        old = f"RECT {m.group(1)} {m.group(2)} {m.group(3)} {m.group(4)} ;"
        new = f"RECT {m.group(1)} {m.group(2)} {m.group(3)} {float(m.group(4)) + 0.2:.3f} ;"
        fn = lambda t, old=old, new=new: t.replace(old, new, 1)        # noqa: E731
    rows = signoff_rows(example, pdk, edit_lef(fn), gds_kwargs={})
    assert not rows["pin-check"].passed and needle in rows["pin-check"].message, rows["pin-check"].message


def test_pin_check_fails_when_a_pin_is_missing_or_a_power_pin_is_wrong(example):
    def drop_clk(t):
        return re.sub(r"  PIN clk\n.*?  END clk\n", "", t, flags=re.S)
    rows = signoff_rows(example, "sky130A", edit_lef(drop_clk), gds_kwargs={})
    assert "pin clk not found in the LEF" in rows["pin-check"].message
    rows = signoff_rows(example, "sky130A", edit_lef(lambda t: t.replace("LAYER met4 ;\n        RECT 21.580", "LAYER met3 ;\n        RECT 21.580")))
    assert "power pin VGND is on met3, must be met4" in rows["pin-check"].message
    rows = signoff_rows(example, "sky130A", edit_lef(lambda t: t.replace("RECT 21.580 2.480 23.180 109.040", "RECT 21.580 2.480 22.180 109.040")))
    assert "power pin VGND is 0.6 um wide, needs 1.2 um" in rows["pin-check"].message
    rows = signoff_rows(example, "sky130A", edit_lef(lambda t: t.replace("RECT 21.580 2.480 23.180 109.040", "RECT 21.580 12.480 23.180 109.040")))
    assert "power pin VGND starts 12.48 um above the bottom edge" in rows["pin-check"].message
    rows = signoff_rows(example, "sky130A", edit_lef(lambda t: t.replace("RECT 21.580 2.480 23.180 109.040", "RECT 21.580 2.480 23.180 100.040")))
    assert "ends 11.48 um below the top edge" in rows["pin-check"].message


def test_pin_check_fails_on_overlapping_pins(example):
    lef = (FIX / "sky130A" / f"{TOP}.lef").read_text()
    m = re.search(r"PIN ui_in\[0\]\n.*?RECT (\S+) (\S+) (\S+) (\S+) ;", lef, re.S)
    rect = " ".join(m.groups())
    rows = signoff_rows(example, "sky130A", edit_lef(lambda t: t.replace(
        "  PIN clk\n", f"  PIN VPWR2\n    PORT\n      LAYER met4 ;\n        RECT {rect} ;\n    END\n  END VPWR2\n  PIN clk\n")))
    assert "overlap" in rows["pin-check"].message or "unexpected pin" in rows["pin-check"].message


def test_pin_check_fails_when_the_gds_lacks_a_pin_shape(example):
    rows = signoff_rows(example, "sky130A", gds_kwargs={"skip_pins": ("uo_out[3]",)})
    assert not rows["pin-check"].passed and "pin uo_out[3] is missing from GDS layer 71/16" in rows["pin-check"].message


def test_pin_check_fails_without_the_top_cell_in_the_gds(example):
    rows = signoff_rows(example, "sky130A", gds_kwargs={"top_name": "something_else"})
    assert not rows["pin-check"].passed and "is not in the GDS" in rows["pin-check"].message
    assert not rows["top-cell-name"].passed and "['something_else']" in rows["top-cell-name"].message


@pytest.mark.parametrize("pdk", PDKS)
def test_fifth_metal_is_forbidden(example, pdk):
    forbidden = list(tt.TECHS[pdk].forbidden.items())
    for name, gl in forbidden:
        rows = signoff_rows(example, pdk, gds_kwargs={"extra_layers": [gl]})
        assert not rows["forbidden-layers"].passed and name in rows["forbidden-layers"].message
        assert rows["pin-check"].passed


def test_two_top_cells_fail_the_top_cell_name_check(example):
    def add_second_top(run):
        f = run / "final/gds" / f"{TOP}.gds"
        lef = (run / "final/lef" / f"{TOP}.lef").read_text()
        good_gds(f, "sky130A", lef)
        g = read_gds(f)
        assert g.top_cells() == [TOP]
        write_gds(f, {"std_cell": {"rects": {(1, 0): [(0, 0, 10, 10)]}}, TOP: {"refs": ["std_cell"]}, "orphan": {}})
    rows = signoff_rows(example, "sky130A", add_second_top)
    assert not rows["top-cell-name"].passed and "orphan" in rows["top-cell-name"].message


def test_cell_names_with_odd_characters_fail(example):
    rows = signoff_rows(example, "sky130A", gds_kwargs={"child": "bad cell/name"})
    assert not rows["cell-name-chars"].passed and "'bad cell/name'" in rows["cell-name-chars"].message
    ok = signoff_rows(example, "sky130A", gds_kwargs={"child": "good-cell$1_A"})
    assert ok["cell-name-chars"].passed


def test_power_pin_check_on_netlist_and_lef():
    net = (FIX / "sky130A" / f"{TOP}.pnl.v").read_text()
    lef = (FIX / "sky130A" / f"{TOP}.lef").read_text()
    assert tt_signoff.power_pin_problems(net, lef) == []
    assert tt_signoff.power_pin_problems(net.replace("VGND", "GND"), lef) == ["the netlist does not contain VGND"]
    no_power = re.sub(r"\n\s+VPWR,|\n\s+VGND,|\n inout V[A-Z]+;|\(\.V[A-Z]+\(V[A-Z]+\)|\.V[A-Z]+\(V[A-Z]+\),?", "", net)
    assert len(tt_signoff.power_pin_problems(no_power, lef)) == 2
    bad_use = lef.replace("USE GROUND ;", "USE SIGNAL ;")
    assert tt_signoff.power_pin_problems(net, bad_use) == ["LEF pin VGND lacks 'USE GROUND ;'"]
    assert any("VAPWR" in p for p in tt_signoff.power_pin_problems(net + " VAPWR", lef))
    commented = net.replace("inout VGND;", "// inout VGND;").replace("VGND", "GND")
    assert any("netlist does not contain VGND" in p for p in tt_signoff.power_pin_problems(commented, lef))


def test_vpwr_in_the_flow_output_is_read_as_vdpwr(example):
    lef = (FIX / "gf180mcuD" / f"{TOP}.lef").read_text()
    assert "PIN VPWR" in lef and "VDPWR" not in lef
    rows = signoff_rows(example, "gf180mcuD")
    assert rows["power-pin-check"].passed


def test_signoff_hook_in_the_stage(example):
    project, _ = check_project(example("tt_counter"))
    run = fake_run(project.build_dir, "sky130A")
    ctx = StageContext(project.dir, FakeRunner())
    ctx.project = project
    ok = apply_profile_checks(ctx, "signoff", StageResult("signoff", PASS, {"drc_violations": 0}))
    assert ok.status == PASS and ok.metrics["profile_violations"] == 0 and len(ok.metrics["profile_checks"]) == 5
    good_gds(run / "final/gds" / f"{TOP}.gds", "sky130A", (run / "final/lef" / f"{TOP}.lef").read_text(),
             extra_layers=[(72, 20)])
    bad = apply_profile_checks(ctx, "signoff", StageResult("signoff", PASS))
    assert bad.status == FAIL and bad.metrics["profile_violations"] == 1
    assert bad.messages == ["signoff: profile tinytapeout: forbidden-layers: 1 problem(s): layer met5.drawing (72/20) is used"]


def test_report_lists_the_profile_checks(example):
    project, _ = check_project(example("tt_counter"))
    fake_run(project.build_dir, "sky130A")
    ctx = StageContext(project.dir, FakeRunner())
    ctx.project = project
    res = apply_profile_checks(ctx, "signoff", StageResult("signoff", PASS, {"drc_violations": 0}))
    from icflow.pipeline.engine import build_status
    text = render(project, build_status(project, "sky130A", "gds", [res]))
    assert "profile 0" in text and "profile check pin-check: ok" in text and "profile check cell-name-chars: ok" in text


# ---- info.yaml and outputs ------------------------------------------------------------------------------------------

def test_info_yaml_of_the_examples_is_valid(example):
    for name in TT_EXAMPLES:
        project, _ = check_project(example(name))
        data = tt_outputs.info_yaml(project, project.target)
        assert tt_outputs.info_problems(data, tt.tile_keys("sky130A")) == []
        p = data["project"]
        assert p["clock_hz"] == 50_000_000 and p["tiles"] == "1x1" and p["top_module"] == project.top
        assert p["language"] == "Verilog" and p["source_files"] == [f"{project.top}.v"]
        assert list(data["pinout"]) == [f"{g}[{i}]" for g in ("ui", "uo", "uio") for i in range(8)]
        assert data["yaml_version"] == 6


def test_info_yaml_pins_default_to_empty_and_clock_follows_the_period(example):
    p = example("tt_counter")
    edit_yaml(p / "chip.yaml", lambda d: (d.update(clocks=[{"port": "clk", "period_ns": 40}]),
                                          d["target"]["info"].update(discord="someone", language="Amaranth")))
    project, _ = check_project(p)
    data = tt_outputs.info_yaml(project, project.target)
    assert data["pinout"]["uio[3]"] == "" and data["pinout"]["ui[0]"] == "count enable"
    assert data["project"]["clock_hz"] == 25_000_000 and data["project"]["discord"] == "someone"
    assert data["project"]["language"] == "Amaranth"


@pytest.mark.parametrize("mutate,needle", [
    (lambda d: d["project"].pop("title"), "project.title"),
    (lambda d: d["project"].update(author=""), "project.author"),
    (lambda d: d["project"].update(top_module="counter"), "tt_um_"),
    (lambda d: d["project"].update(tiles="3x3"), "project.tiles"),
    (lambda d: d["project"].update(clock_hz=50.0), "clock_hz"),
    (lambda d: d["project"].update(source_files=[]), "source_files"),
    (lambda d: d.update(yaml_version=5), "yaml_version"),
    (lambda d: d["pinout"].pop("ui[3]"), "missing 'ui[3]'"),
    (lambda d: d["pinout"].update({"ua[0]": "x"}), "invalid keys"),
    (lambda d: d.update(pinout={k: "" for k in d["pinout"]}), "pinout is empty"),
])
def test_info_validator_rejects(example, mutate, needle):
    project, _ = check_project(example("tt_counter"))
    data = tt_outputs.info_yaml(project, project.target)
    mutate(data)
    assert any(needle in e for e in tt_outputs.info_problems(data, tt.tile_keys("sky130A")))


def test_outputs_folder_has_the_submission_shaped_files(example):
    project, _ = check_project(example("tt_counter"))
    run = fake_run(project.build_dir, "sky130A")
    final = run / "final"
    (final / "metrics.csv").write_text("a,b\n1,2\n")
    (run / "resolved.json").write_text("{}\n")
    for corner in ("nom", "min", "max"):
        (final / "spef" / corner).mkdir(parents=True)
        (final / "spef" / corner / f"{TOP}.{corner}.spef").write_text("*SPEF\n")
    (run / "06-yosys-synthesis/reports").mkdir(parents=True)
    (run / "06-yosys-synthesis/reports/stat.rpt").write_text("stats\n")
    out = tt_outputs.write_outputs(project, project.target, project.build_dir)
    base = project.build_dir / "out/tinytapeout"
    files = sorted(p.relative_to(base).as_posix() for p in base.rglob("*") if p.is_file())
    assert files == sorted([f"{TOP}.gds", f"{TOP}.lef", f"{TOP}.v", f"{TOP}.nom.spef", f"{TOP}.min.spef", f"{TOP}.max.spef",
                            "info.yaml", "resolved.json", f"src/{TOP}.v", "stats/metrics.csv", "stats/synthesis-stats.txt"])
    assert out.artifacts == [f"out/tinytapeout/{f}" for f in files]
    assert (base / f"{TOP}.v").read_text() == (final / "pnl" / f"{TOP}.pnl.v").read_text()
    loaded = yaml.safe_load((base / "info.yaml").read_text())
    assert tt_outputs.info_problems(loaded, tt.tile_keys("sky130A")) == [] and loaded["project"]["tiles"] == "1x1"
    assert out.manifest["files"]["info.yaml"]["sha256"] and "not accepted by Tiny Tapeout" in out.manifest["meaning"]
    again = tt_outputs.write_outputs(project, project.target, project.build_dir)       # rewriting is idempotent
    assert again.manifest["files"] == out.manifest["files"]


def test_gds_stage_writes_the_profile_outputs_and_the_manifest(example, tmp_path):
    from test_icflow_tools import VERSION_OUT
    from icflow.tools.runner import RunResult
    project, _ = check_project(example("tt_counter"))
    run = fake_run(project.build_dir, "sky130A")
    (run / "final/metrics.csv").write_text("a\n")
    (run / "resolved.json").write_text("{}\n")
    (run / "final/gds" / f"{TOP}.gds").write_bytes((run / "final/gds" / f"{TOP}.gds").read_bytes())
    runner = FakeRunner().on(("sh",), RunResult(0, VERSION_OUT, ""))
    ctx = StageContext(project.dir, runner)
    ctx.project = project
    res = gds.run(ctx)
    assert res.status == PASS, res.messages
    assert "out/tinytapeout/info.yaml" in res.artifacts and f"out/{TOP}.gds" in res.artifacts
    man = json.loads((project.build_dir / "out/manifest.json").read_text())
    assert man["profile"]["name"] == "tinytapeout" and f"{TOP}.gds" in man["profile"]["files"]


def test_gds_stage_reports_an_error_for_an_invalid_info(example):
    from test_icflow_tools import VERSION_OUT
    from icflow.tools.runner import RunResult
    project, _ = check_project(example("tt_counter"))
    fake_run(project.build_dir, "sky130A")
    ctx = StageContext(project.dir, FakeRunner().on(("sh",), RunResult(0, VERSION_OUT, "")))
    ctx.project = project                                  # no metrics.csv in the fake run: copying fails
    res = gds.run(ctx)
    assert res.status == ERROR and "profile tinytapeout outputs failed" in res.messages[0]


def test_registry_knows_the_profile_and_its_hooks():
    p = PROFILES["tinytapeout"]
    assert p.fixes_die and set(p.stage_checks) == {"synth", "signoff"} and p.outputs and p.config
    assert set(p.options) == {"tiles", "info", "pinout"}
    assert CheckResult("x", True, "m").as_dict() == {"passed": True, "message": "m"}
    _, issues = load_project(EXAMPLES / "tt_counter")
    assert issues == []


# ---- the core stays generic -----------------------------------------------------------------------------------------

def test_no_tiny_tapeout_special_case_outside_the_profile_package():
    root = Path(__file__).resolve().parents[1] / "src" / "icflow"
    hits = []
    for f in root.rglob("*.py"):
        if "profiles/tinytapeout" in f.as_posix():
            continue
        text = f.read_text()
        if re.search(r"tinytapeout|tt_um", text, re.I):
            hits.append(f.relative_to(root).as_posix())
    assert hits == ["core/profiles.py"]        # the registry entry (and the docstring example) only
