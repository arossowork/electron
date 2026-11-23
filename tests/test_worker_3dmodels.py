"""3D models of the worker image: the keep list covers what the repository's footprints reference, the prune script
selects by mode and size, and the engine hands kicad-cli the folder and the KiCad 10 model path (no KiCad needed)."""
from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from hwflow.layout.board import kicad, pcb

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "deploy" / "images" / "3dmodels-common.txt"
PRUNE = ROOT / "deploy" / "images" / "prune-3dmodels.sh"
# folders that KiCad 10 no longer ships (a footprint that names one shows without a model)
ABSENT_IN_KICAD10 = {"Connector_Wire", "Rotary_Encoder", "TerminalBlock"}


def listed() -> set[str]:
    return {ln.split("#")[0].strip() for ln in LIST.read_text().splitlines() if ln.split("#")[0].strip()}


def tracked_footprints() -> list[Path]:
    out = subprocess.run(["git", "ls-files", "-z", "--", "*.kicad_mod"], cwd=ROOT, capture_output=True, text=True)
    return [ROOT / p for p in out.stdout.split("\0") if p]


def test_keep_list_covers_the_folders_the_tracked_footprints_reference():
    fps = tracked_footprints()
    if not fps:
        pytest.skip("not a git checkout")
    used = {m.group(1) for f in fps for m in re.finditer(r"([^/\\\"\s]+)\.3dshapes[/\\]", f.read_text(errors="replace"))}
    assert used, "the overlay library references 3D models"
    missing = used - listed() - ABSENT_IN_KICAD10
    assert not missing, f"add to deploy/images/3dmodels-common.txt: {sorted(missing)}"


def test_keep_list_covers_the_stock_footprints_the_designs_use():
    import yaml
    from hwflow.core.settings import get_settings
    share = get_settings().paths.kicad_share
    designs = subprocess.run(["git", "ls-files", "-z", "--", "design.yaml", "*/design.yaml"], cwd=ROOT,
                             capture_output=True, text=True).stdout.split("\0")
    if not share or not any(designs):
        pytest.skip("needs a KiCad install and a git checkout")
    used = set()
    for y in filter(None, designs):
        for c in ((yaml.safe_load((ROOT / y).read_text()) or {}).get("components") or {}).values():
            fp = c.get("footprint", "") if isinstance(c, dict) else ""
            f = Path(share) / "footprints" / (fp.split(":")[0] + ".pretty") / (fp.split(":", 1)[-1] + ".kicad_mod")
            if ":" in fp and f.is_file():
                used |= {m.group(1) for m in re.finditer(r"([^/\\\"\s]+)\.3dshapes[/\\]", f.read_text(errors="replace"))}
    missing = used - listed() - ABSENT_IN_KICAD10
    assert used and not missing, f"add to deploy/images/3dmodels-common.txt: {sorted(missing)}"


@pytest.mark.skipif(shutil.which("sh") is None or shutil.which("tar") is None, reason="needs sh and GNU or BSD tar")
def test_prune_script_modes_and_size_cap(tmp_path):
    src = tmp_path / "3dmodels"
    for folder, name, kb in [("Resistor_SMD", "R_0603.step", 10), ("Resistor_SMD", "R_big.step", 900),
                             ("Resistor_SMD", "R_old.wrl", 1), ("Display", "OLED.step", 10)]:
        d = src / f"{folder}.3dshapes"
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_bytes(b"x" * kb * 1024)
    keep = tmp_path / "keep.txt"
    keep.write_text("# comment\nResistor_SMD  # trailing comment\nNoSuchFolder\n")

    def run(mode, *extra):
        dest = tmp_path / f"out_{mode}"
        r = subprocess.run(["sh", str(PRUNE), mode, str(src), str(dest), str(keep), *extra], capture_output=True, text=True)
        assert r.returncode == 0, r.stderr
        return {str(p.relative_to(dest)) for p in dest.rglob("*") if p.is_file()}, r

    files, r = run("common")
    assert files == {"Resistor_SMD.3dshapes/R_0603.step"}  # no big file, no VRML, no unlisted folder
    assert "NoSuchFolder.3dshapes" in r.stderr and "1 files" in r.stdout
    assert "Resistor_SMD.3dshapes/R_big.step" in run("common", "1000")[0]
    assert len(run("all")[0]) == 4
    assert run("none")[0] == set()
    bad = subprocess.run(["sh", str(PRUNE), "some", str(src), str(tmp_path / "x")], capture_output=True, text=True)
    assert bad.returncode == 2 and "unknown mode" in bad.stderr


def test_footprint_model_paths_move_to_kicad10_step():
    assert pcb._model_path("${KICAD6_3DMODEL_DIR}/Fuse.3dshapes/F.wrl") == "${KICAD10_3DMODEL_DIR}/Fuse.3dshapes/F.step"
    assert pcb._model_path("${KICAD9_3DMODEL_DIR}/A.3dshapes/B.step") == "${KICAD10_3DMODEL_DIR}/A.3dshapes/B.step"
    assert pcb._model_path("${KIPRJMOD}/models/part.wrl") == "${KIPRJMOD}/models/part.wrl"  # a project's own model


def test_kicad_cli_gets_the_model_folder_from_the_share(tmp_path, monkeypatch):
    class P:
        kicad_share = str(tmp_path)

    class S:
        paths = P()
    monkeypatch.setattr(kicad, "get_settings", lambda: S())
    monkeypatch.delenv("KICAD10_3DMODEL_DIR", raising=False)
    assert "KICAD10_3DMODEL_DIR" not in kicad._env()  # no 3dmodels/ folder in the share: nothing to add
    (tmp_path / "3dmodels").mkdir()
    assert kicad._env()["KICAD10_3DMODEL_DIR"] == str(tmp_path / "3dmodels")
    monkeypatch.setenv("KICAD10_3DMODEL_DIR", "/elsewhere")
    assert kicad._env()["KICAD10_3DMODEL_DIR"] == "/elsewhere"  # the environment wins
