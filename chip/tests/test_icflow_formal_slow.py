"""The formal stage with the real SymbiYosys: the example properties pass, and mutants of the RTL do not. Slow; no build."""

import pytest
from test_icflow_e2e import copy, requires_tools

from icflow.pipeline.stages import StageContext, check, formal
from icflow.tools.runner import DockerRunner

pytestmark = pytest.mark.slow

# (example, file, original text, mutated text, tasks that must not pass)
MUTANTS = [
    ("counter8", "rtl/counter8.v", "count <= count + 8'd1;", "count <= count + 8'd2;", {"counter8_props"}),
    ("counter8", "rtl/counter8.v", "if (rst)\n            count <= 8'd0;\n        else if (en)",
     "if (en)\n            count <= count + 8'd1;\n        else if (rst)", {"counter8_props"}),
    ("counter8", "rtl/counter8.v", "else if (en)", "else if (1'b1)", {"counter8_props"}),
    ("uart_tx", "rtl/uart_tx.v", "tx      <= shreg[1];", "tx      <= shreg[2];", {"uart_frame_bmc", "uart_frame_prove"}),
    ("uart_tx", "rtl/uart_tx.v", "state <= STOP;", "state <= IDLE;", {"uart_frame_bmc", "uart_frame_prove"}),
    ("uart_tx", "rtl/uart_tx.v", "IDLE: begin\n                    tx <= 1'b1;\n                    if (start) begin",
     "IDLE: begin\n                    tx <= 1'b1;\n                    if (start && data != 8'h55) begin", {"uart_frame_bmc", "uart_frame_prove"}),
]


def run(p):
    ctx = StageContext(p, DockerRunner())
    assert check.run(ctx).status == "pass"
    return formal.run(ctx)


@requires_tools
@pytest.mark.parametrize("name", ["counter8", "uart_tx"])
def test_example_properties_pass(name, tmp_path):
    res = run(copy(name, tmp_path / name))
    assert res.status == "pass", res.messages
    assert all(t["passed"] for t in res.metrics["tasks"].values())
    if name == "uart_tx":
        assert res.metrics["tasks"]["uart_frame_prove"]["status"] == "proved"      # induction converged at the real CLKS_PER_BIT


@requires_tools
@pytest.mark.parametrize("name,rel,old,new,must_not_pass", MUTANTS)
def test_a_broken_design_never_passes(name, rel, old, new, must_not_pass, tmp_path):
    p = copy(name, tmp_path / name)
    text = (p / rel).read_text()
    assert old in text
    (p / rel).write_text(text.replace(old, new, 1))
    res = run(p)
    assert res.status == "fail"
    for t in must_not_pass:
        assert res.metrics["tasks"][t]["passed"] is not True, (t, res.metrics["tasks"][t])
    assert any(v["status"] == "failed" for v in res.metrics["tasks"].values())
