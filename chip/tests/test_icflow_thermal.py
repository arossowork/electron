"""Thermal analysis (`icflow/thermal/`, the `thermal` stage and `icflow thermal`): the solver against closed forms, the loaders, the
verdict, the report, the chip stage on a small real build (fixture) and the ngspice cross-check (host ngspice when there is one,
the pinned image in the slow tier)."""

import os
import copy
import math
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest
import yaml
from conftest import EXAMPLES, edit_yaml

from icflow import settings
from icflow.core.validate import check_project
from icflow.core.model import active_stages
from icflow.pipeline import engine
from icflow.pipeline.stages import StageContext
from icflow.pipeline.stages import check as check_stage
from icflow.pipeline.stages import thermal as thermal_stage
from icflow.thermal import chipmodel, grid, output, rcnet, tables
from icflow.thermal import run as trun
from icflow.thermal import study as tstudy
from icflow.thermal.grid import ModelError
from icflow.thermal.materials import MATERIALS, Material
from icflow.thermal.model import (Block, Case, Face, Group, Layer, Report, Search, Study, Transient)
from icflow.thermal.solver import Solver, time_plan
from icflow.tools.runner import FakeRunner, RunResult

FIXTURE = Path(__file__).parent / "fixtures" / "thermal_uart_sky130A"
NOTE = EXAMPLES.parents[1] / "docs" / "moe-product.md"
HOST_NGSPICE = shutil.which("ngspice") is not None
needs_ngspice = pytest.mark.skipif(not HOST_NGSPICE, reason="ngspice is not installed on the host")


def mat(k=10.0, cv=1.0e6):
    return Material("x", k, k, cv)


def run_solve(study, **kw):
    return trun.solve(study, trun.Options(crosscheck=False, **kw), kind="package")


class HostNgspice:
    """Runs ngspice on the host in place of the container: the mount of the build folder is mapped to the folder."""

    def run(self, argv, cwd, mounts=(), env=None, timeout=None):
        host = {m.container: Path(m.host) for m in mounts}
        cwd = str(cwd)
        for cont, h in host.items():
            if cwd.startswith(cont):
                cwd = str(h / cwd[len(cont):].lstrip("/"))
        p = subprocess.run(list(argv), cwd=cwd, capture_output=True, text=True, timeout=timeout or 600)
        return RunResult(p.returncode, p.stdout, p.stderr)


# ---- the solver against closed forms --------------------------------------------------------------------------------

def slab(nz, k=10.0, power=2.0, length=1e-3, area=1e-6):
    st = Study("s", "package", (1e-3, 1e-3), (Layer("a", length, mat(k), cells=nz),),
               (Block("b", "a", (0, 0, 1e-3, 1e-3), power, dx=1.0),), faces={"top": (Face("t", 25.0),)}, dx=1.0)
    m = grid.build(st)
    assert m.nz == nz and m.nx == m.ny == 1
    th = Solver(m).steady()
    zc = (m.zl[:-1] + m.zl[1:]) / 2
    qv = power / (area * length)
    exact = qv * (length ** 2 - zc ** 2) / (2 * k)
    return float(np.abs(th - exact).max() / (qv * length ** 2 / (2 * k)))


def test_1d_slab_with_uniform_heating_matches_the_parabola_and_converges_at_second_order():
    e10, e20, e40 = slab(10), slab(20), slab(40)
    assert e40 < 2e-3
    assert e10 / e20 > 3.5 and e20 / e40 > 3.5          # halving the cell divides the error by four


def test_series_resistance_of_two_layers():
    k1, t1, k2, t2, area, p = 5.0, 0.4e-3, 50.0, 1.1e-3, 4e-6, 1.5
    st = Study("s", "package", (2e-3, 2e-3), (Layer("a", t1, mat(k1), cells=1), Layer("b", t2, mat(k2), cells=1)),
               (Block("h", "a", (0, 0, 2e-3, 2e-3), p, heat_at="bottom", dx=2.0),), faces={"top": (Face("t", 25.0),)}, dx=2.0)
    m = grid.build(st)
    th = Solver(m).steady()
    # node of a to node of b to the fixed face, each through half a cell on each side of the interface
    expect = p * (t1 / (2 * k1 * area) + t2 / (k2 * area))
    assert th[0] == pytest.approx(expect, rel=1e-9)
    # the face resistance `r` of the boundary adds in series
    st2 = copy.copy(st)
    st2.faces = {"top": (Face("r", 3.0),)}
    th2 = Solver(grid.build(st2)).steady()
    assert th2[0] == pytest.approx(p * (t1 / (2 * k1 * area) + t2 / (k2 * area) + 3.0), rel=1e-9)


def test_lumped_step_response_follows_one_exponential():
    k, cv, t, area, h, p = 2000.0, 2.0e6, 1e-3, 1e-6, 2000.0, 0.4
    st = Study("s", "package", (1e-3, 1e-3), (Layer("a", t, mat(k, cv), cells=1),),
               (Block("b", "a", (0, 0, 1e-3, 1e-3), p, dx=1.0),), faces={"top": (Face("h", h),)}, dx=1.0)
    m = grid.build(st)
    r = 1 / (h * area) + t / (2 * k * area)
    c = cv * area * t
    tau = r * c
    times = time_plan(8 * tau, tau / 400, 64)
    seen = []
    Solver(m).transient(times, np.zeros(m.n), lambda i, tt, th: seen.append(float(th[0])))
    exact = p * r * (1 - np.exp(-times / tau))
    assert np.abs(np.array(seen) - exact).max() / (p * r) < 2e-3
    assert seen[-1] == pytest.approx(p * r, rel=1e-3)


def multi_material_study(**kw):
    layers = (Layer("sub", 600e-6, mat(1.0), cells=3), Layer("die", 300e-6, MATERIALS["silicon"], cells=2),
              Layer("lid", 500e-6, MATERIALS["copper"], cells=1))
    blocks = (Block("hot", "die", (1e-3, 1e-3, 2e-3, 2e-3), 0.8, heat_at="bottom", limit_c=33.0, dx=0.25e-3),
              Block("warm", "die", (3e-3, 3e-3, 4e-3, 4e-3), 0.3, limit_c=90.0, dx=0.5e-3))
    return Study("m", "package", (5e-3, 5e-3), layers, blocks, faces={"top": (Face("h", 500.0),), "bottom": (Face("r", 9.0),)},
                 ambient_c=30.0, dx=0.5e-3, **kw)


def test_energy_balance_and_scalars():
    res = run_solve(multi_material_study())
    assert res["solver"]["energy_balance_rel_err"] < 1e-9
    assert res["total_power_w"] == pytest.approx(1.1)
    assert res["t_max_c"] > res["t_avg_c"] > 30.0
    assert (res["hotspot"]["block"], res["hotspot"]["layer"]) == ("hot", "die")


def test_a_closed_box_without_a_path_to_the_ambient_is_an_error():
    st = Study("s", "package", (1e-3, 1e-3), (Layer("a", 1e-3, mat()),), (Block("b", "a", (0, 0, 1e-3, 1e-3), 1.0, dx=1.0),), dx=1.0)
    with pytest.raises(ModelError):
        Solver(grid.build(st)).steady()


def test_a_symmetric_model_gives_a_symmetric_map():
    layers = (Layer("a", 400e-6, mat(30.0), cells=2),)
    st = Study("s", "package", (6e-3, 6e-3), layers, (Block("b", "a", (2e-3, 2e-3, 4e-3, 4e-3), 1.0, dx=0.5e-3),),
               faces={"top": (Face("h", 300.0),), "bottom": (Face("h", 20.0),)}, dx=0.5e-3)
    res = run_solve(st)
    for lay in res["layers"]:
        t = np.array(lay["t_c"])
        assert np.allclose(t, t[::-1, :], atol=0.006) and np.allclose(t, t[:, ::-1], atol=0.006) and np.allclose(t, t.T, atol=0.006)


def test_refining_the_grid_converges():
    def tmax(dx_mm):
        st = multi_material_study()
        st.dx = dx_mm * 1e-3
        st.blocks = tuple(Block(**{**b.__dict__, "dx": None}) for b in st.blocks)
        return run_solve(st)["t_max_c"]
    a, b, c = tmax(0.5), tmax(0.25), tmax(0.125)
    assert abs(c - b) < abs(b - a) and abs(c - b) < 0.02 * (c - 30.0)


def test_the_solution_is_deterministic():
    a, b = run_solve(multi_material_study()), run_solve(multi_material_study())
    assert a == b


def test_transient_goes_to_the_steady_state_and_never_overshoots_it():
    st = multi_material_study(transient=Transient(60.0, 1e-3, 8))
    res = run_solve(st)
    tr = res["transient"]
    assert tr["time_s"][0] == pytest.approx(1e-3, abs=1e-6) and tr["t_max_c"][0] - 30.0 < 0.5 * (res["t_max_c"] - 30.0)
    assert all(b >= a - 1e-9 for a, b in zip(tr["t_max_c"], tr["t_max_c"][1:]))      # monotone from the ambient with constant power
    assert tr["t_max_c"][-1] <= res["t_max_c"] + 1e-6
    assert res["blocks"][0]["t_peak_c"] <= res["blocks"][0]["t_max_c"] + 1e-9


def test_power_profile_scales_the_source_in_time():
    st = multi_material_study(transient=Transient(10.0, 1e-3, 3))
    blocks = tuple(Block(**{**b.__dict__, "profile": ((0.0, 0.0), (5.0, 0.0), (5.001, 1.0), (10.0, 1.0))}) if b.name == "hot"
                   else Block(**{**b.__dict__, "power_w": 0.0}) for b in st.blocks)
    st.blocks = blocks
    tr = run_solve(st)["transient"]
    ts = np.array(tr["time_s"])
    hot = np.array(tr["per_block_t_max_c"]["hot"])
    assert hot[ts < 4.9].max() == pytest.approx(30.0, abs=1e-6)       # off until 5 s
    assert hot[-1] > 30.5


# ---- verdicts -------------------------------------------------------------------------------------------------------

def ok_cc():
    return {"method": "ngspice", "status": "ok", "max_abs_diff_c": 0.0, "tolerance_c": 0.1}


def blocks_for(ok):
    return [{"name": "b", "t_max_c": 90.0, "limit_c": 100.0, "ok": ok}]


def test_verdict_rules():
    v = output.verdict_of
    assert v(blocks_for(True), ok_cc(), [])[0] == "PASS"
    assert v(blocks_for(False), ok_cc(), [])[0] == "FAIL"
    assert v(blocks_for(False), {**ok_cc(), "status": "not_run"}, [])[0] == "FAIL"        # over the limit is a fail whatever else
    assert v(blocks_for(True), {**ok_cc(), "status": "not_run"}, [])[0] == "UNVERIFIED"
    assert v(blocks_for(True), {**ok_cc(), "status": "disagree"}, [])[0] == "FAIL"
    assert v(blocks_for(True), {**ok_cc(), "status": "error"}, [])[0] == "ERROR"
    assert v(blocks_for(True), {**ok_cc(), "status": "skipped"}, [])[0] == "PASS"          # explicit opt-out
    verdict, reasons = v(blocks_for(True), ok_cc(), ["something else"])
    assert verdict == "FAIL" and "something else" in reasons


def test_per_block_limits_decide_and_the_result_follows_the_contract():
    res = run_solve(multi_material_study())
    assert res["verdict"] == "FAIL"
    by = {b["name"]: b for b in res["blocks"]}
    assert by["hot"]["ok"] is False and by["hot"]["limit_c"] == 33.0 and by["warm"]["limit_c"] == 90.0
    assert {"schema", "kind", "name", "ambient_c", "limit_c", "verdict", "solver", "total_power_w", "t_max_c", "t_avg_c", "hotspot",
            "extent_um", "layers", "blocks", "transient", "inputs"} <= set(res)
    assert res["schema"] == 1 and res["kind"] == "package" and res["transient"] is None
    assert set(res["solver"]) >= {"method", "cells", "crosscheck"} and res["solver"]["method"] == "fv3d"
    lay = res["layers"][1]
    assert {"name", "z_um", "material", "nx", "ny", "t_c", "power_w_mm2"} <= set(lay)
    assert len(lay["t_c"]) == lay["ny"] and len(lay["t_c"][0]) == lay["nx"] and lay["nx"] <= 256 and lay["ny"] <= 256
    assert set(res["hotspot"]) >= {"x_um", "y_um", "layer", "block"}
    text = trun.report_md(res)
    assert "FAIL" in text and "hot" in text


def test_without_the_second_method_the_result_is_unverified():
    st = multi_material_study()
    st.blocks = tuple(Block(**{**b.__dict__, "limit_c": 500.0}) for b in st.blocks)
    res = trun.solve(st, trun.Options(crosscheck=True, runner=None), kind="package")
    assert res["verdict"] == "UNVERIFIED" and res["solver"]["crosscheck"]["status"] == "not_run"


# ---- loaders --------------------------------------------------------------------------------------------------------

MINIMAL = """
name: t
extent_mm: [4, 4]
layers:
  - {name: a, material: silicon, thickness_um: 300}
blocks:
  - {name: b, layer: a, rect_mm: [1, 1, 2, 2], power_w: 0.5}
boundary:
  top: [{h_w_m2k: 20000}]
"""


def load(text, tmp_path):
    f = tmp_path / "s.yaml"
    f.write_text(text)
    return tstudy.load_study(f)


def errors(issues):
    return [str(i) for i in issues if getattr(i, "severity", "error") == "error"]


def test_minimal_study_loads_with_documented_defaults(tmp_path):
    st, issues = load(MINIMAL, tmp_path)
    assert st is not None and errors(issues) == []
    assert st.ambient_c == 25.0 and st.limit_c == 105.0 and st.transient is None and st.extent == (4e-3, 4e-3)
    assert res_ok(st)


def res_ok(st):
    return run_solve(st)["verdict"] == "PASS"


@pytest.mark.parametrize("edit, fragment", [
    (lambda d: d.pop("layers"), "layers"),
    (lambda d: d["layers"][0].update(thickness_um=-1), "thickness_um"),
    (lambda d: d["layers"][0].update(material="unobtainium"), "unobtainium"),
    (lambda d: d["blocks"][0].update(layer="nope"), "nope"),
    (lambda d: d["blocks"][0].update(heat_at="middle"), "heat_at"),
    (lambda d: d["blocks"][0].update(bogus=1), "bogus"),
    (lambda d: d.update(bogus=1), "bogus"),
    (lambda d: d["boundary"]["top"][0].update(r_k_w=1.0), "exactly one"),
    (lambda d: d["boundary"].update(sideways=[{"h_w_m2k": 1}]), "sideways"),
    (lambda d: d.update(cases=[{"name": "c", "blocks": {"zzz*": {"power_w": 1}}}]), "zzz"),
])
def test_bad_studies_are_refused_with_the_place_of_the_error(tmp_path, edit, fragment):
    d = yaml.safe_load(MINIMAL)
    edit(d)
    st, issues = load(yaml.safe_dump(d), tmp_path)
    msgs = " ".join(errors(issues))
    assert st is None and fragment in msgs, msgs


def test_cases_override_blocks_layers_and_boundary(tmp_path):
    d = yaml.safe_load(MINIMAL)
    d["cases"] = [{"name": "base"}, {"name": "hot", "blocks": {"b": {"power_w": 2.0}}, "boundary": {"top[0]": {"h_w_m2k": 10}},
                                     "layers": {"a": {"k_w_mk": 20}}}]
    st, issues = load(yaml.safe_dump(d), tmp_path)
    assert errors(issues) == []
    base, hot = (tstudy.apply_case(st, c) for c in st.cases)
    assert base.blocks[0].power_w == 0.5 and hot.blocks[0].power_w == 2.0
    assert hot.layers[0].material.k_z == 20 and hot.faces["top"][0].value == 10


def test_shipped_package_studies_load_clean():
    for rel in ("thermal_qfn/study.yaml", "moe_product/thermal.yaml"):
        st, issues = tstudy.load_study(EXAMPLES / rel)
        assert st is not None and errors(issues) == [], rel
    st, _ = tstudy.load_study(EXAMPLES / "moe_product" / "thermal.yaml")
    assert {c.name for c in st.cases} >= {"nominal", "bond_good", "bond_poor", "hbm_high", "worst"}
    assert st.ambient_c == 35.0 and st.limit_c == 105.0


def test_the_materials_all_have_a_source_and_sane_values():
    for name, m in MATERIALS.items():
        assert m.source and m.k_xy > 0 and m.k_z > 0 and m.cv > 0, name
    assert MATERIALS["copper"].k_xy > MATERIALS["silicon"].k_xy > MATERIALS["silicon_dioxide"].k_xy > MATERIALS["air"].k_xy


# ---- the QFN example ------------------------------------------------------------------------------------------------

def test_qfn_example_steady_state_is_plausible_and_ordered():
    st, _ = tstudy.load_study(EXAMPLES / "thermal_qfn" / "study.yaml")
    res = {}
    for c in st.cases:
        s = tstudy.apply_case(st, c)
        s.transient = None
        res[c.name] = run_solve(s)
    tj = {n: r["t_max_c"] for n, r in res.items()}
    assert 25 < tj["fan"] < tj["still_air"] < tj["no_plane"]
    # a 1.5 W part in a small QFN on a small board: junction-to-ambient of a few tens of K/W
    assert 15 < (tj["still_air"] - 25) / 1.5 < 120
    assert all(r["solver"]["energy_balance_rel_err"] < 1e-9 for r in res.values())


def test_the_moe_study_powers_are_those_of_the_product_model():
    sys.path.insert(0, str(EXAMPLES / "moe_product" / "model"))
    import product_model as pm
    try:
        p = pm.power(0.8 * pm.bw_bytes())
    except Exception as e:                     # the model needs a measure of the demonstrator build
        pytest.skip(f"product model not computable here: {e}")
    st, _ = tstudy.load_study(EXAMPLES / "moe_product" / "thermal.yaml")
    stacks = [b for b in st.blocks if b.name.startswith("hbm_s")]
    hbm = sum(sum(e.power_w for e in b.stack) for b in stacks)
    assert hbm == pytest.approx(p["hbm_mid"] + 5 * pm.HBM["idle_w_per_stack"][0], abs=0.1)
    assert [b for b in st.blocks if b.name == "logic_compute"][0].power_w == pytest.approx(p["logic_w"], abs=0.01)


# ---- tables and the note --------------------------------------------------------------------------------------------

def test_sync_note_rewrites_only_its_blocks(tmp_path):
    f = tmp_path / "n.md"
    f.write_text("a\n<!-- thermal:cases -->\nold\n<!-- /thermal:cases -->\nb\n<!-- table:x -->\nkeep\n<!-- /table:x -->\n")
    done = tables.sync_note(f, {"cases": "| t |\n|---|\n| 1 |"})
    assert done == ["cases"]
    text = f.read_text()
    assert "| 1 |" in text and "old" not in text and "keep" in text
    assert tables.sync_note(f, {"cases": "| t |\n|---|\n| 1 |"}) == ["cases"] and f.read_text() == text      # idempotent


def test_tables_of_a_small_study():
    st = multi_material_study(transient=Transient(20.0, 0.01, 3))
    st.report = Report((Group("the hot block", ("hot",), (60.0, 100.0)),))
    st.cases = (Case("a"), Case("b", blocks={"hot": {"power_w": 0.1}}))
    res = [(c.name, c.description, run_solve(tstudy.apply_case(st, c))) for c in st.cases]
    out = tables.render(st, res, None)
    assert set(out) == {"cases", "transient"}
    assert "the hot block, max C" in out["cases"] and "| a |" in out["cases"] and "| b |" in out["cases"]
    assert "10 s" in out["transient"]


def test_the_moe_note_blocks_match_the_generated_tables():
    text = NOTE.read_text()
    assert "<!-- thermal:cases -->" in text and "<!-- thermal:transient -->" in text
    assert "ESTIMATE" in text.split("## Thermal study")[1].split("\n## ")[0] if "## Thermal study" in text else True


@pytest.mark.slow
def test_the_moe_note_tables_are_the_output_of_the_study(tmp_path):
    st, _ = tstudy.load_study(EXAMPLES / "moe_product" / "thermal.yaml")
    res = trun.run_study(st, trun.Options(crosscheck=False), tmp_path)
    note = tmp_path / "note.md"
    shutil.copy(NOTE, note)
    tables.sync_note(note, res["tables"])
    assert note.read_text() == NOTE.read_text(), "run: uv run icflow thermal chip/examples/moe_product/thermal.yaml --sync-note docs/moe-product.md"


# ---- resistance search ----------------------------------------------------------------------------------------------

def test_find_resistance_meets_the_limit_just():
    st = Study("s", "package", (4e-3, 4e-3), (Layer("a", 300e-6, mat(100.0), cells=1),),
               (Block("b", "a", (0, 0, 4e-3, 4e-3), 2.0, limit_c=85.0, dx=4.0),), faces={"top": (Face("r", 1.0),)}, ambient_c=25.0, dx=4.0)
    out = trun.find_resistance(st, Search("top", 0, 0.01, 50.0, 0.001))
    # 2 W and 60 K allowed: R + the half cell of silicon is 30 K/W, so the boundary resistance is about 30 - 0.0003/(2*100*16e-6)
    expect = 30.0 - 300e-6 / (2 * 100.0 * 16e-6)
    assert out["status"] == "found" and out["r_k_w"] == pytest.approx(expect, abs=0.01)


# ---- chip loader, parsers, stage ------------------------------------------------------------------------------------

def thermal_project(example, **keys):
    p = example("uart_tx", optional=True)
    edit_yaml(p / "chip.yaml", lambda d: d.__setitem__("thermal", {**d["thermal"], **keys}))
    return p


def install_build(p):
    dst = p / "build" / "sky130A" / settings.RUNS_DIR / settings.RUN_TAG
    shutil.copytree(FIXTURE / "runs" / "icflow", dst)
    return dst


def stage_ctx(p, runner=None):
    ctx = StageContext(p, FakeRunner())
    check_stage.run(ctx)                     # loads the project into the context
    ctx.runner = runner or FakeRunner()
    return ctx


def test_thermal_key_defaults_and_errors(example):
    p = example("uart_tx", optional=True)
    project, issues = check_project(p)
    assert [i for i in issues if i.severity == "error"] == [] and "thermal" in active_stages(project)
    assert project.thermal.max_junction_c == 105.0 and project.thermal.corner_check == "block" and project.thermal.verifies == ("R24",)
    edit_yaml(p / "chip.yaml", lambda d: d.__setitem__("thermal", {}))
    project, _ = check_project(p)
    s = project.thermal
    assert (s.ambient_c, s.power_corner, s.power_scale, s.mount, s.die_thickness_um, s.crosscheck, s.max_cells) == \
        (25.0, "worst", 1.0, "wirebond", 300.0, True, 60000)
    for bad, where in (({"max_junction_c": -1}, "thermal.max_junction_c"), ({"corner_check": "maybe"}, "thermal.corner_check"),
                       ({"mount": "glue"}, "thermal.mount"), ({"die_mm": [1]}, "thermal.die_mm"), ({"bogus": 1}, "thermal.bogus"),
                       ({"cooling": {"top": {"h_w_m2k": 1, "r_k_w": 2}}}, "thermal.cooling.top"),
                       ({"max_cells": 10}, "thermal.max_cells"), ({"package": {"base": {"material": "unobtainium", "thickness_um": 10}}}, "base")):
        edit_yaml(p / "chip.yaml", lambda d, b=bad: d.__setitem__("thermal", b))
        _, issues = check_project(p)
        assert any(where in i.where for i in issues if i.severity == "error"), bad


def test_a_project_without_the_key_has_no_thermal_stage(example):
    project, _ = check_project(example("uart_tx"))
    assert project.thermal is None and "thermal" not in active_stages(project)


def test_power_report_parser_and_corner_choice():
    rpt = (FIXTURE / "runs" / "icflow" / "55-openroad-stapostpnr" / "nom_ss_100C_1v60" / "power.rpt").read_text()
    g = chipmodel.parse_power_report(rpt)
    assert g["Total"]["total"] == pytest.approx(1.186486e-4) and g["Clock"]["total"] == pytest.approx(5.520737e-5)
    reports = {"a": {"Total": {"total": 1.0}}, "b": {"Total": {"total": 3.0}}}
    assert chipmodel.pick_corner(reports, "worst")[0] == "b" and chipmodel.pick_corner(reports, "a")[0] == "a"
    with pytest.raises(chipmodel.ChipInputError):
        chipmodel.pick_corner(reports, "zzz")
    assert chipmodel.corner_temperatures(["nom_tt_025C_1v80", "nom_ss_100C_1v60", "nom_ff_n40C_1v95"]) == \
        {"nom_tt_025C_1v80": 25.0, "nom_ss_100C_1v60": 100.0, "nom_ff_n40C_1v95": -40.0}


def test_def_parser_reads_die_and_instances():
    d = chipmodel.parse_def((FIXTURE / "runs" / "icflow" / "final" / "def" / "uart_tx.def").read_text())
    assert d.die == (0.0, 0.0, 68.555, 79.275)       # micrometres
    assert len(d.comps) > 20


def test_effective_beol_is_thin_and_between_the_metal_and_the_oxide():
    thick, m, _ = chipmodel.effective_beol(list(chipmodel.PDK_STACKS["sky130A"]), 0.25, 0.02)
    assert 5e-6 < thick < 20e-6
    assert MATERIALS["silicon_dioxide"].k_xy < m.k_xy < MATERIALS["aluminium"].k_xy


def test_stage_on_a_real_build_runs_without_place_and_route(example):
    p = thermal_project(example, crosscheck=False)
    install_build(p)
    res = thermal_stage.run(stage_ctx(p))
    assert res.status == "pass", res.messages
    m = res.metrics
    assert m["power_corner"] == "nom_tt_025C_1v80"      # the corner with the highest total of the three in the fixture
    assert 25.0 < m["t_max_c"] < 25.5 and m["limit_c"] == 105.0 and m["timing_corner_c"] == 100.0 and m["total_power_w"] > 0
    assert m["crosscheck_status"] == "skipped" and m["unverified"] == 0
    out = p / "build" / "sky130A" / "thermal"
    import json
    j = json.loads((out / "thermal.json").read_text())
    assert j["kind"] == "chip" and j["verdict"] == "PASS" and j["solver"]["method"] == "fv3d" and j["layers"] and j["blocks"] is not None
    assert (out / "REPORT.md").is_file()


def test_stage_without_a_build_is_an_error_naming_what_is_missing(example):
    p = thermal_project(example)
    res = thermal_stage.run(stage_ctx(p))
    assert res.status == "error" and "sta" in res.messages[0]


def test_corner_check_blocks_warns_or_is_off(example):
    base = dict(crosscheck=False, power_scale=2000, max_junction_c=400)
    p = thermal_project(example, **base)
    install_build(p)
    res = thermal_stage.run(stage_ctx(p))
    assert 100.0 < res.metrics["t_max_c"] < 400 and res.status == "fail"
    assert any("timing" in m for m in res.messages) and res.metrics["margin_c"] < 0
    edit_yaml(p / "chip.yaml", lambda d: d["thermal"].update(corner_check="warn"))
    res = thermal_stage.run(stage_ctx(p))
    assert res.status == "pass" and any(m.startswith("warning") for m in res.messages)
    edit_yaml(p / "chip.yaml", lambda d: d["thermal"].update(corner_check="off"))
    res = thermal_stage.run(stage_ctx(p))
    assert res.status == "pass" and not res.messages



def test_a_hotter_junction_over_the_limit_fails(example):
    p = thermal_project(example, crosscheck=False, power_scale=2000, corner_check="off")
    install_build(p)
    res = thermal_stage.run(stage_ctx(p))
    assert res.status == "fail" and res.metrics["t_max_c"] > 105.0


def test_run_stage_on_build_without_a_stored_status_writes_only_the_stage_output(example):
    p = thermal_project(example, crosscheck=False)
    install_build(p)
    project, _ = check_project(p)
    res, status = engine.run_stage_on_build(project, FakeRunner(), "thermal")
    assert res.status == "pass" and status is None
    assert (p / "build" / "sky130A" / "thermal" / "thermal.json").is_file()


# ---- the ngspice cross-check ----------------------------------------------------------------------------------------

def test_rc_network_of_a_slab_has_the_expected_elements():
    st = Study("s", "package", (1e-3, 1e-3), (Layer("a", 1e-3, mat(10.0), cells=4),),
               (Block("b", "a", (0, 0, 1e-3, 1e-3), 2.0, dx=1.0),), faces={"top": (Face("t", 25.0),)}, dx=1.0)
    m = grid.build(st)
    deck = rcnet.steady_deck(m, m.power_vector())
    assert deck.count("\nRz") == 3 and ".op" in deck and "klu" in deck and deck.rstrip().endswith(".end")
    # a Dirichlet face is a Norton source: a conductance to ground and a current of g * theta_ref
    assert any(line.startswith("Rb") or line.startswith("Rt") for line in deck.splitlines())


@needs_ngspice
def test_steady_crosscheck_agrees_with_host_ngspice(tmp_path):
    st = multi_material_study()
    res = trun.solve(st, trun.Options(crosscheck=True, runner=HostNgspice(), work_dir=tmp_path), kind="package")
    cc = res["solver"]["crosscheck"]
    assert cc["status"] == "ok", cc
    assert cc["max_abs_diff_c"] <= cc["tolerance_c"] and cc["max_abs_diff_c"] < 1e-6


@needs_ngspice
def test_transient_crosscheck_agrees_with_host_ngspice(tmp_path):
    st = multi_material_study(transient=Transient(30.0, 0.01, 8))
    st.blocks = tuple(Block(**{**b.__dict__, "limit_c": 500.0}) for b in st.blocks)
    res = trun.solve(st, trun.Options(crosscheck=True, runner=HostNgspice(), work_dir=tmp_path), kind="package")
    cc = res["solver"]["crosscheck"]
    assert cc["status"] == "ok" and "transient_max_abs_diff_c" in cc and cc["transient_max_abs_diff_c"] <= cc["transient_tolerance_c"]
    assert res["verdict"] == "PASS"


@needs_ngspice
def test_the_crosscheck_fails_when_the_two_models_differ(tmp_path, monkeypatch):
    st = multi_material_study()
    st.blocks = tuple(Block(**{**b.__dict__, "limit_c": 500.0}) for b in st.blocks)
    real = rcnet.steady_deck

    def wrong(m, q, *a, **kw):                  # the network is given a different power than the solver
        return real(m, q * 1.5, *a, **kw)
    monkeypatch.setattr(rcnet, "steady_deck", wrong)
    res = trun.solve(st, trun.Options(crosscheck=True, runner=HostNgspice(), work_dir=tmp_path), kind="package")
    assert res["solver"]["crosscheck"]["status"] == "disagree" and res["verdict"] == "FAIL"


def test_crosscheck_with_a_broken_tool_is_an_error(tmp_path):
    st = multi_material_study()
    st.blocks = tuple(Block(**{**b.__dict__, "limit_c": 500.0}) for b in st.blocks)
    res = trun.solve(st, trun.Options(crosscheck=True, runner=FakeRunner(RunResult(1, "", "boom")), work_dir=tmp_path), kind="package")
    assert res["solver"]["crosscheck"]["status"] == "error" and res["verdict"] == "ERROR"


@needs_ngspice
def test_ngspice_raw_parser_reads_a_real_run(tmp_path):
    deck = tmp_path / "d.cir"
    deck.write_text("* t\nV1 a 0 2\nR1 a b 1\nR2 b 0 1\n.options klu\n.op\n.control\nset filetype=ascii\nrun\nwrite d.raw v(a) v(b)\n.endc\n.end\n")
    subprocess.run(["ngspice", "-b", "-o", "d.log", "d.cir"], cwd=tmp_path, check=True, capture_output=True)
    data = rcnet.parse_raw((tmp_path / "d.raw").read_text())
    assert float(np.ravel(data["v(b)"])[0]) == pytest.approx(1.0) and math.isfinite(float(np.ravel(data["v(a)"])[0]))


# ---- slow tier: the pinned image and the real builds ----------------------------------------------------------------

@pytest.mark.slow
def test_crosscheck_in_the_pinned_image(tmp_path):
    from icflow.tools.runner import DockerRunner
    st = multi_material_study(transient=Transient(30.0, 0.01, 8))
    st.blocks = tuple(Block(**{**b.__dict__, "limit_c": 500.0}) for b in st.blocks)
    res = trun.solve(st, trun.Options(crosscheck=True, runner=DockerRunner(), work_dir=tmp_path), kind="package")
    assert res["solver"]["crosscheck"]["status"] == "ok", res["solver"]["crosscheck"]
    assert res["verdict"] == "PASS"


@pytest.mark.slow
@pytest.mark.parametrize("name, rise_lo, rise_hi", [("uart_tx", 0.01, 0.5), ("rv32i_pipe", 0.2, 3.0)])
def test_a_real_example_build(name, rise_lo, rise_hi, tmp_path):
    # a real build of the example: in this checkout, or under ICFLOW_REAL_BUILDS (a folder of examples)
    build = Path(os.environ.get("ICFLOW_REAL_BUILDS", EXAMPLES)) / name / "build"
    if not build.is_dir():
        pytest.skip("no real build of the example here")
    from icflow.tools.runner import DockerRunner
    dst = tmp_path / name
    shutil.copytree(EXAMPLES / name, dst, ignore=shutil.ignore_patterns("build"))
    shutil.copytree(build, dst / "build", ignore=shutil.ignore_patterns("*.gds", "*.odb", "*.spef", "*.sdf", "*.mag"))
    project, issues = check_project(dst)
    assert [i for i in issues if i.severity == "error"] == []
    res, _ = engine.run_stage_on_build(project, DockerRunner(), "thermal", write=False)
    assert res.status == "pass", res.messages
    assert rise_lo < res.metrics["rise_max_c"] < rise_hi and res.metrics["crosscheck_status"] == "ok"
