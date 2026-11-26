"""Verilator with the real tools, on the small examples: an RTL test and a gate-level test with the PDK cell models. Slow."""

import pytest
from conftest import edit_yaml
from test_icflow_e2e import copy, requires_tools, status

from icflow.cli import main

pytestmark = pytest.mark.slow


def add_test(p, **t):
    edit_yaml(p / "chip.yaml", lambda d: d["tests"].append({"kind": "sim", "simulator": "verilator", **t}))


@requires_tools
def test_uart_tx_rtl_test_runs_on_verilator(tmp_path):
    p = copy("uart_tx", tmp_path / "uart_tx")
    add_test(p, name="uart_tx_rtl_verilator", bench="tb/tb_uart_tx.v", level="rtl", verifies=["R1"])
    main(["build", str(p), "--until", "sim"])
    sim = {s["stage"]: s for s in status(p, "sky130A")["stages"]}["sim"]
    assert sim["status"] == "pass", sim["messages"]
    assert sim["metrics"]["tests"]["uart_tx_rtl_verilator"]["passed"] and sim["metrics"]["tests"]["uart_tx_rtl"]["passed"]


@requires_tools
def test_gate_level_test_runs_on_verilator_with_the_gf180_cell_models(tmp_path):
    p = copy("counter8", tmp_path / "counter8")
    add_test(p, name="counter8_gate_verilator", bench="tb/tb_counter8.v", level="gate", verifies=["R6"])
    main(["build", str(p), "--pdk", "gf180mcuD", "--until", "signoff"])
    sig = {s["stage"]: s for s in status(p, "gf180mcuD")["stages"]}["signoff"]
    assert sig["status"] == "pass", sig["messages"]
    assert sig["metrics"]["tests"]["counter8_gate_verilator"]["passed"] and sig["metrics"]["tests"]["counter8_gate"]["passed"]
