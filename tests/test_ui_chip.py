"""Chip side of the web UI: discovery, status view, path validation, jobs with the command mocked, parsers."""

import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "ui"))
import chipview  # noqa: E402
import chipviews  # noqa: E402

FIX = ROOT / "tests" / "fixtures" / "ui_chip"

STATUS = {
    "schema": "icflow.status/1", "project": "demo", "pdk": "sky130A", "until": "gds", "project_hash": "x",
    "requirements": {"covered": 1, "failing": 0, "total": 1, "unverified": 0, "unverified_must": 0},
    "verdict": {"ok": True, "reasons": []},
    "stages": [
        {"stage": "check", "status": "pass", "metrics": {"errors": 0}, "artifacts": [], "messages": []},
        {"stage": "sim", "status": "pass", "artifacts": [], "messages": [],
         "metrics": {"tests": {"t1": {"passed": True, "level": "rtl", "message": "PASS"}}, "tests_run": 1, "tests_failed": 0}},
        {"stage": "synth", "status": "skipped", "metrics": {}, "artifacts": [], "messages": ["not run"]},
        {"stage": "sta", "status": "pass", "artifacts": [], "messages": [], "carried": True,
         "metrics": {"setup_slack_ns": 1.5, "hold_slack_ns": -0.1, "max_slew_violations": 0, "setup_slack_corner": "max_ss",
                     "corners": {"max_ss": {"setup_slack_ns": 1.5, "hold_slack_ns": 0.2}}}},
    ],
}
DEMO = "name: demo\ndescription: a demo\ntop: demo\nsources: [rtl/*.v]\npdk: {name: sky130A}\nclocks: [{port: clk, period_ns: 10}]\n"


@pytest.fixture
def ui(tmp_path, monkeypatch):
    root = tmp_path / "examples"
    d = root / "demo"
    (d / "build" / "sky130A").mkdir(parents=True)
    (d / "rtl").mkdir()
    (d / "chip.yaml").write_text(DEMO)
    (d / "rtl" / "demo.v").write_text("module demo; endmodule\n")
    (d / "README.md").write_text("# demo\n")
    (d / "build" / "sky130A" / "status.json").write_text(json.dumps(STATUS))
    (root / "not_a_chip").mkdir()
    (root / "Bad Name").mkdir()
    (root / "Bad Name" / "chip.yaml").write_text(DEMO)
    study = root / "stack"
    (study / "build" / "thermal").mkdir(parents=True)
    (study / "thermal.yaml").write_text("name: stack\n")
    shutil.copy(FIX / "thermal.json", study / "build" / "thermal" / "thermal.json")
    qfn = root / "qfn"                      # a study whose file is not called thermal.yaml (the output folder does not depend on the name)
    (qfn / "build" / "thermal" / "cases" / "fan").mkdir(parents=True)
    (qfn / "study.yaml").write_text("name: qfn\nlayers:\n  - {name: die}\n")
    top = json.loads((FIX / "thermal.json").read_text())
    top["cases"] = [{"name": "still", "verdict": "PASS"}, {"name": "fan", "verdict": "PASS"}]
    top["search"] = [{"case": "still", "target": "die at 105 C", "status": "found", "r_k_w": 0.3}]
    (qfn / "build" / "thermal" / "thermal.json").write_text(json.dumps(top))
    (qfn / "build" / "thermal" / "cases" / "fan" / "thermal.json").write_text(json.dumps({**top, "t_max_c": 62.0, "cases": None, "search": None}))
    (root / "other").mkdir()
    (root / "other" / "study.yaml").write_text("just: notes\n")
    monkeypatch.setenv("HWUI_CHIP_ROOTS", str(root))
    monkeypatch.setattr(chipview, "CACHE", tmp_path / "cache")
    chipview._LOADED.clear()
    chipview.JOBS.clear()
    return d


def test_discovery_only_chip_yaml_and_valid_names(ui):
    assert sorted(chipview.discover()) == ["demo"]
    assert sorted(chipview.discover_studies()) == ["qfn", "stack"]
    names = {p["name"]: p["kind"] for p in chipview.list_projects()}
    assert names == {"demo": "chip", "stack": "study", "qfn": "study"}


@pytest.mark.parametrize("bad", ["../x", "demo/../..", "Demo", "", "a", "x" * 60, "nope"])
def test_project_names_are_validated(ui, bad):
    with pytest.raises((ValueError, KeyError)):
        chipview.project_dir(bad)


def test_pdk_and_stage_validation(ui):
    with pytest.raises(ValueError):
        chipview.check_pdk("evil; rm -rf /")
    with pytest.raises(ValueError):
        chipview.start_job("demo", "build", "sky130A", until="bogus")
    with pytest.raises(ValueError):
        chipview.start_job("demo", "shell", "sky130A")


def test_status_tiles_show_missing_as_missing(ui):
    o = chipview.overview("demo", "sky130A")
    tiles = {t["id"]: t for g in o["status"]["groups"] for t in g["tiles"]}
    assert tiles["setup"]["value"] == 1.5 and tiles["setup"]["state"] == "ok" and "max_ss" in tiles["setup"]["note"]
    assert tiles["hold"]["state"] == "bad"
    assert tiles["cells"]["state"] == "missing" and tiles["cells"]["value"] is None       # synth was skipped: not zero
    assert tiles["tests"]["text"] == "1 of 1"
    assert o["status"]["attention"] == ["Hold slack"]                                       # PASS verdict, a metric outside its limit
    sta = next(s for s in o["pipeline"]["sky130A"]["stages"] if s["stage"] == "sta")
    assert sta["carried"] is True
    assert o["pipeline"]["gf180mcuD"]["present"] is False
    assert o["status"]["corners"][0]["corner"] == "max_ss"


def test_overview_without_build(ui):
    shutil.rmtree(ui / "build")
    o = chipview.overview("demo", "gf180mcuD")
    assert o["status"] is None and o["pdk"] == "gf180mcuD"


def test_source_files_are_confined(ui):
    assert chipview.read_source("demo", "rtl/demo.v")[1].startswith("module demo")
    for bad in ("../x", "/etc/passwd", "build/sky130A/status.json", "rtl/../chip.yaml/../../x", "", "rtl/missing.v"):
        with pytest.raises(PermissionError):
            chipview.read_source("demo", bad)


def test_job_start_with_mocked_command(ui, monkeypatch):
    calls = []

    class P:
        def __init__(self, argv, **kw):
            calls.append((argv, kw))
            kw["stdout"].write(b"[check] PASS\n")
            kw["stdout"].flush()

        def wait(self):
            return 0

    monkeypatch.setattr(chipview.subprocess, "Popen", P)
    done = []
    job = chipview.start_job("demo", "build", "sky130A", "sta", on_exit=done.append)
    for _ in range(100):
        if job.ended:
            break
        import time
        time.sleep(0.02)
    argv, kw = calls[0]
    assert argv[1:4] == ["-m", "icflow.cli", "build"] and argv[-4:] == ["--pdk", "sky130A", "--until", "sta"]
    assert isinstance(argv, list) and kw.get("shell") is None
    d = chipview.job_for("demo", "sky130A")
    assert d["status"] == "passed" and "[check] PASS" in d["log"] and done
    chipview.JOBS[("demo", "sky130A")].ended = None                                        # running again
    with pytest.raises(RuntimeError):
        chipview.start_job("demo", "check", "sky130A")
    job2 = chipview.start_job("demo", "check", "gf180mcuD")                                # another PDK is allowed
    assert job2.pdk == "gf180mcuD"


def test_thermal_job_command_is_in_one_place(ui):
    assert chipview.job_argv(ui, "thermal", "sky130A", None)[3:5] == [*chipview.THERMAL_ARGS, str(ui)]
    assert "--pdk" not in chipview.job_argv(ui, "thermal", chipview.STUDY, None)


def test_study_file_discovery_and_command(ui):
    names = chipview.discover_studies()
    assert "qfn" in names and "stack" in names and "other" not in names
    argv = chipview.job_argv(chipview.project_dir("qfn"), "thermal", chipview.STUDY, None)
    assert argv[3:] == ["thermal", str(names["qfn"] / "study.yaml")]
    assert chipview.job_argv(chipview.project_dir("stack"), "thermal", chipview.STUDY, None)[-1].endswith("thermal.yaml")


def test_thermal_case_selection_is_confined(ui):
    top = chipviews.thermal("qfn", None)
    assert [c["name"] for c in top["cases"]] == ["still", "fan"]
    fan = chipviews.thermal("qfn", None, "fan")
    assert fan["case"] == "fan" and fan["t_max_c"] == 62.0 and len(fan["cases"]) == 2 and fan["search"][0]["status"] == "found"
    assert chipviews.thermal("qfn", None, "still")["case_missing"] is True      # listed, but no maps written
    for bad in ("../x", "..", "fan/../../x", ""):
        if bad:
            with pytest.raises(ValueError):
                chipviews.thermal("qfn", None, bad)


def test_thermal_contract_and_state(ui):
    t = chipviews.thermal("stack", None)
    assert t["state"] == "ready" and t["verdict"] == "FAIL" and len(t["layers"]) == 5
    assert chipviews.thermal("demo", "sky130A")["state"] == "missing"


def test_parse_paths():
    rpt = ("Startpoint: a (rising edge-triggered flip-flop clocked by clk)\nEndpoint: y (output port clocked by clk)\n"
           "Path Group: clk\nPath Type: max\n  1.000000   data arrival time\n 15.000000   data required time\n"
           "                                   14.000000   slack (MET)\n\n"
           "Startpoint: b (input port clocked by clk)\nEndpoint: c (rising edge-triggered flip-flop clocked by clk)\n"
           "Path Group: clk\nPath Type: max\n   -0.500000   slack (VIOLATED)\n")
    rows = chipviews.parse_paths(rpt, "max_ss", "setup")
    assert [(r["start"], r["end"], r["slack"], r["met"]) for r in rows] == [("a", "y", 14.0, True), ("b", "c", -0.5, False)]


def test_parse_vcd_and_file_whitelist(ui):
    vcd = "$timescale 1 ns $end\n$scope module t $end\n$var wire 1 ! clk $end\n$var wire 4 \" cnt [3:0] $end\n$upscope $end\n$enddefinitions $end\n#0\n0!\nb0000 \"\n#5\n1!\nb0011 \"\n#10\n0!\n"
    d = chipviews.parse_vcd(vcd)
    assert [s["name"] for s in d["signals"]] == ["t.clk", "t.cnt[3:0]"] and d["end"] == 10 and d["changes"]["\""][-1] == [5, "0011"]
    with pytest.raises(PermissionError):
        chipviews.vcd_data("demo", "sky130A", "../../etc/passwd")


def test_parse_def_and_density():
    text = ("UNITS DISTANCE MICRONS 1000 ;\nDIEAREA ( 0 0 ) ( 10000 20000 ) ;\nCOMPONENTS 2 ;\n"
            "    - u1 sky130_fd_sc_hd__nand2_1 + PLACED ( 1000 2000 ) N ;\n    - f1 sky130_fd_sc_hd__fill_1 + PLACED ( 3000 3000 ) N ;\nEND COMPONENTS\n"
            "PINS 1 ;\n    - clk + NET clk + DIRECTION INPUT + USE SIGNAL\n      + PORT\n        + LAYER met2 ( 0 0 ) ( 1 1 )\n        + PLACED ( 500 0 ) N ;\nEND PINS\n")
    p = chipviews.parse_def(text)
    assert p["die"] == [0, 0, 10, 20] and p["pins"][0]["name"] == "clk" and len(p["instances"]) == 2
    assert chipviews.density(p["instances"], p["die"])["total"] == 1                         # the filler is left out


def test_hierarchy_from_yosys_json():
    data = {"modules": {"top": {"attributes": {"src": "/project/rtl/t.v:3.1-9.10"}, "ports": {"a": {"direction": "input"}},
                                "cells": {"u1": {"type": "leaf"}, "u2": {"type": "leaf"}, "$x": {"type": "$dff"}}},
                        "leaf": {"attributes": {"src": "/project/rtl/l.v:1.1-2.10"}, "ports": {}, "cells": {}}}}
    h = chipviews.build_hierarchy(data, "top")["modules"]
    assert h["top"]["children"][0]["count"] == 2 and h["top"]["file"] == "rtl/t.v" and h["top"]["flipflops"] == 1


def test_endpoints_over_http(ui):
    import threading
    import urllib.error
    import urllib.request
    from http.server import ThreadingHTTPServer

    import server
    srv = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}/api/chip/projects"

    def get(path):
        try:
            with urllib.request.urlopen(base + path) as r:
                return r.status, r.read().decode()
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode()
    try:
        assert get("")[0] == 200 and "demo" in get("")[1]
        assert get("/demo/overview?pdk=sky130A")[0] == 200
        assert get("/demo/overview?pdk=evil")[0] == 400
        assert get("/..%2Fetc/overview")[0] == 400
        assert get("/nope1/overview")[0] == 404
        assert get("/demo/source?path=../../etc/passwd")[0] == 403
        assert get("/demo/source?path=rtl/demo.v")[1].startswith("module")
        assert get("/demo/waves?pdk=sky130A&file=../x.vcd")[0] == 403
        assert get("/demo/layout/image?pdk=sky130A&g=../../x")[0] == 404
        assert get("/demo/rtl/svg?m=../x")[0] == 404
        assert get("/stack/thermal")[0] == 200
    finally:
        srv.shutdown()
