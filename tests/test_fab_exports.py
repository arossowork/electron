"""The fab stage's viewer files: one artifact per file (`fab/<key>`), media types by extension, optional outputs that
may be missing, and the export steps (kicad-cli stubbed: no KiCad needed)."""
from __future__ import annotations

import subprocess
from pathlib import Path

from hwflow.artifacts import LocalCAS
from hwflow.layout.board import kicad
from hwflow.pipeline.exec import collect
from hwflow.pipeline.spec import FAB_OUTPUTS, STAGE_SPECS
from hwflow.runs import USER_VISIBLE

OPTIONAL = {"board_glb", "board_png", "pcb_layer_f_cu", "pcb_layer_in1_cu", "pcb_layer_in2_cu", "pcb_layer_b_cu",
            "pcb_layer_f_silk", "pcb_layer_b_silk", "pcb_layer_edge"}
EXPECTED_TYPES = {"fab": "application/vnd.hwflow.tree+json", "board_glb": "model/gltf-binary", "board_png": "image/png",
                  "pcb_svg": "image/svg+xml", "pcb_bottom_svg": "image/svg+xml", "sch_svg": "image/svg+xml",
                  "sch_pdf": "application/pdf", "bom_csv": "text/csv", "cpl_csv": "text/csv"}


def test_fab_declares_the_tree_and_every_viewer_file():
    spec = STAGE_SPECS["fab"]
    assert spec.outputs is FAB_OUTPUTS and spec.version >= 2
    assert "kicad-libs" in spec.tools  # kicad._env() probes kicad_share/3dmodels for the GLB export
    assert spec.outputs["fab"] == "fab"  # the fab package tree stays
    files = {k: v for k, v in spec.outputs.items() if k != "fab"}
    assert all(v.startswith("fab/") and "{" not in v for v in files.values())  # fixed names, inside the tree
    assert len(set(files.values())) == len(files)
    assert {"board_glb", "board_png", "pcb_svg", "pcb_bottom_svg", "sch_svg", "sch_pdf", "bom_csv", "cpl_csv"} <= set(files)
    assert all(k == k.lower() and " " not in k for k in files)  # snake_case
    assert set(files) <= USER_VISIBLE  # the UI learns of each through artifact.created
    # what export_fab writes is what the spec collects
    assert {f for _, _, f in kicad.PCB_LAYER_SVGS} <= {Path(v).name for v in files.values()}
    assert {k for k, _, _ in kicad.PCB_LAYER_SVGS} <= set(files)


def test_sch_declares_the_net_map_for_the_schematic_viewer(tmp_path):
    spec = STAGE_SPECS["sch"]
    assert spec.outputs["sch_nets"] == "{name}.sch_nets.json" and spec.version >= 2
    assert "sch_nets" in USER_VISIBLE  # artifact.created tells the UI when the net map exists
    build = tmp_path / "build"
    build.mkdir()
    (build / "demo.kicad_sch").write_text("(kicad_sch)")
    (build / "demo.sch_nets.json").write_text('{"schema": "hwflow.sch_nets/1"}')
    out = collect(spec, LocalCAS(tmp_path / "cas"), build, "demo")
    assert out["sch_nets"].media_type == "application/json"  # a browser reads it with fetch().json()
    assert set(out) == {"schematic", "sch_nets"}  # the files the stage did not write are left out


def test_collect_gives_files_their_media_type_and_skips_what_was_not_produced(tmp_path):
    store = LocalCAS(tmp_path / "cas")
    build = tmp_path / "build"
    fab = build / "fab"
    fab.mkdir(parents=True)
    written = {"pcb.svg": b"<svg/>", "schematic.svg": b"<svg/>", "bom.csv": b"a,b\n", "cpl.csv": b"a,b\n",
               "schematic.pdf": b"%PDF", "pcb.glb": b"glTF"}
    for n, data in written.items():
        (fab / n).write_bytes(data)
    out = collect(STAGE_SPECS["fab"], store, build, "demo")  # no PNG, no layer SVGs: no error, no entry
    types = {k: v.media_type for k, v in out.items()}
    assert set(out) == {"fab", "board_glb", "pcb_svg", "sch_svg", "sch_pdf", "bom_csv", "cpl_csv"}
    assert all(types[k] == EXPECTED_TYPES[k] for k in out)
    assert not set(out) & (OPTIONAL - {"board_glb"})
    with store.open(out["board_glb"].sha256) as fh:
        assert fh.read() == b"glTF"
    assert collect(STAGE_SPECS["fab"], store, tmp_path / "empty", "demo") == {}  # a stage that wrote nothing


def _stub_cli(monkeypatch, fail: tuple[str, ...] = (), glb_bytes: int = 100, boom: tuple[str, ...] = ()):
    """kicad-cli stand-in: writes the file named after `-o`/`--output` and records the commands."""
    calls: list[list[str]] = []

    def run(args, timeout=600):
        calls.append(args)
        key = " ".join(args[:3])
        if any(f in " ".join(args) for f in boom):
            raise subprocess.TimeoutExpired(args, 1)
        if any(f in " ".join(args) for f in fail):
            return subprocess.CompletedProcess(args, 1, "", "no display")
        flag = "-o" if "-o" in args else "--output"
        raw = args[args.index(flag) + 1]
        out = Path(raw)
        if raw.endswith("/"):
            out.mkdir(parents=True, exist_ok=True)
            if key == "sch export svg":
                (out / "demo.svg").write_text("<svg/>")
        else:
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(b"x" * (glb_bytes if out.suffix == ".glb" else 10))
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(kicad, "_run", run)
    return calls


def _board(tmp_path, inner: bool) -> Path:
    pcb = tmp_path / "demo.kicad_pcb"
    pcb.write_text('(kicad_pcb (version 20241229)\n\t(layers\n\t\t(0 "F.Cu" signal)\n'
                   + ('\t\t(4 "In1.Cu" signal)\n\t\t(6 "In2.Cu" signal)\n' if inner else "")
                   + '\t\t(2 "B.Cu" signal)\n\t\t(5 "F.SilkS" user "F.Silkscreen")\n\t\t(7 "B.SilkS" user)\n'
                     '\t\t(25 "Edge.Cuts" user)\n\t)\n\t(setup))\n')
    return pcb


def test_board_layers_reads_the_layer_table(tmp_path):
    assert {"In1.Cu", "In2.Cu"} <= kicad._board_layers(_board(tmp_path, True))
    assert not {"In1.Cu", "In2.Cu"} & kicad._board_layers(_board(tmp_path, False))
    # 2-space indented sexpr.dumps() format beyond 4000 bytes still matches the layers block
    spaced = tmp_path / "spaced.kicad_pcb"
    spaced.write_text(
        '(kicad_pcb (version 20241229)\n'
        + '  ' + ('(property "pad" "' + 'x' * 80 + '")\n  ') * 50
        + '(layers\n    (0 "F.Cu" signal)\n    (4 "In1.Cu" signal)\n    (2 "B.Cu" signal)\n  )\n)\n'
    )
    assert {"F.Cu", "In1.Cu", "B.Cu"} <= kicad._board_layers(spaced)


def test_export_fab_writes_one_svg_per_layer_the_board_has_and_one_schematic_sheet(tmp_path, monkeypatch):
    calls = _stub_cli(monkeypatch)
    msgs = kicad.export_fab(_board(tmp_path, False), tmp_path / "demo.kicad_sch", tmp_path / "fab")
    assert all(m.endswith("ok") for m in msgs)
    names = {p.name for p in (tmp_path / "fab").iterdir()}
    assert {"pcb.glb", "pcb_F_Cu.svg", "pcb_B_Cu.svg", "pcb_F_SilkS.svg", "pcb_B_SilkS.svg", "pcb_Edge_Cuts.svg",
            "schematic.svg", "schematic.pdf"} <= names
    assert not {"pcb_In1_Cu.svg", "pcb_In2_Cu.svg"} & names  # a 2-layer board
    layer_calls = [c for c in calls if c[:3] == ["pcb", "export", "svg"] and "--mode-single" in c and "pcb.svg" not in c[-2]
                   and "pcb_bottom.svg" not in c[-2]]
    assert len(layer_calls) == 5
    # the same framing for every layer, so they stack exactly
    assert all(c[c.index("--page-size-mode") + 1] == "2" and "--exclude-drawing-sheet" in c and "--mirror" not in c
               for c in layer_calls)
    assert any(c[:3] == ["sch", "export", "svg"] and "--no-background-color" in c for c in calls)
    glb = next(c for c in calls if c[:3] == ["pcb", "export", "glb"])
    assert "--subst-models" in glb and "--include-tracks" not in glb and "--include-zones" not in glb
    kicad.export_fab(_board(tmp_path, True), None, tmp_path / "fab4")
    assert {"pcb_In1_Cu.svg", "pcb_In2_Cu.svg"} <= {p.name for p in (tmp_path / "fab4").iterdir()}


def test_optional_exports_that_fail_are_reported_but_do_not_fail(tmp_path, monkeypatch):
    _stub_cli(monkeypatch, fail=("pcb render", "export glb"), boom=("--layers B.SilkS",))
    msgs = kicad.export_fab(_board(tmp_path, False), tmp_path / "demo.kicad_sch", tmp_path / "fab")
    bad = [m for m in msgs if "optional, not produced" in m]
    assert len(bad) == 3 and any("render" in m for m in bad) and any("glb" in m for m in bad)
    assert any("TimeoutExpired" in m for m in bad)  # a crash of the tool is caught too
    assert all(m.endswith("ok") for m in msgs if m not in bad)
    assert not (tmp_path / "fab" / "pcb.glb").exists() and (tmp_path / "fab" / "pcb_F_Cu.svg").exists()


def test_an_oversized_glb_is_exported_again_without_silkscreen_and_mask(tmp_path, monkeypatch):
    calls = _stub_cli(monkeypatch, glb_bytes=kicad.GLB_MAX_BYTES + 1)
    kicad.export_fab(_board(tmp_path, False), None, tmp_path / "fab")
    glbs = [c for c in calls if c[:3] == ["pcb", "export", "glb"]]
    assert len(glbs) == 2 and "--include-silkscreen" in glbs[0] and "--include-silkscreen" not in glbs[1]


def test_required_export_failure_still_fails_the_stage(tmp_path, monkeypatch):
    _stub_cli(monkeypatch, fail=("export gerbers",))
    msgs = kicad.export_fab(_board(tmp_path, False), None, tmp_path / "fab")
    assert any(m.startswith("pcb export gerbers: FAILED") for m in msgs)


def test_stage_fab_ok_ignores_missing_optional_files(tmp_path, monkeypatch):
    import shutil

    from hwflow.core.design import Design
    from hwflow.pipeline import stages
    proj = tmp_path / "sensor_preamp"
    shutil.copytree("examples/sensor_preamp", proj, ignore=shutil.ignore_patterns("build"))
    d = Design.load(proj / "design.yaml")
    (proj / "build" / "fab").mkdir(parents=True)  # the fab dir that export_fab creates
    msgs = ["pcb export gerbers: ok", "pcb render: optional, not produced: no display"]
    monkeypatch.setattr(stages.kicad, "export_fab", lambda *a: msgs)
    r = stages.stage_fab(d)
    assert r["ok"] is True and r["warnings"] == [msgs[1]] and (proj / "build" / "fab" / "bom.csv").is_file()
    msgs[:] = ["pcb export gerbers: FAILED x"]
    assert stages.stage_fab(d)["ok"] is False
