"""fpga (optional stage, key `fpga`): the RTL through Yosys `synth_ecp5`, nextpnr-ecp5 and ecppack to a bitstream.
A board is never needed. Metrics: luts, ffs, bram, dsp, io, fits, fmax_mhz, target_mhz, timing_met, bitstream_bytes.
Passes when the design fits, the pins are valid, the bitstream is written and every clock reaches its target.
Everything is written to build/<pdk>/fpga/; the project folder stays read-only."""

from __future__ import annotations

import hashlib
import json

from ... import settings
from ...tools import fpga as tf
from ...tools.runner import Mount, ToolUnavailable
from ..result import ERROR, FAIL, PASS, StageResult

OUT = "fpga"
SEED = "1"                     # nextpnr is deterministic for a fixed seed: the same project gives the same numbers


def target_mhz(project) -> float:
    spec = project.fpga
    return spec.freq_mhz if spec.freq_mhz else 1000.0 / project.clocks[0].period_ns


def run(ctx) -> StageResult:
    project, spec = ctx.project, ctx.project.fpga
    out = project.build_dir / OUT
    out.mkdir(parents=True, exist_ok=True)
    cwd = f"{settings.BUILD_MOUNT}/{OUT}"
    mounts = [Mount(project.dir, settings.PROJECT_MOUNT, read_only=True), Mount(project.build_dir, settings.BUILD_MOUNT)]
    arts = [f"{OUT}/synth.log"]
    files = [f"{settings.PROJECT_MOUNT}/{f}" for f in project.source_files]
    includes = " ".join(f"-I{settings.PROJECT_MOUNT}/{d}" for d in sorted({f.rsplit('/', 1)[0] for f in project.source_files if "/" in f}))
    script = (f"read_verilog -sv {includes} {' '.join(files)}; "
              f"synth_ecp5 -top {project.top} -json {cwd}/design.json")
    try:
        syn = ctx.runner.run(["yosys", "-q", "-l", f"{cwd}/synth.log", "-p", script], cwd, mounts,
                             timeout=settings.DEFAULT_TIMEOUT_S)
    except ToolUnavailable as e:
        return StageResult("fpga", ERROR, messages=[f"tool container unavailable: {e}"])
    synth_log = out / "synth.log"
    log_text = synth_log.read_text(errors="replace") if synth_log.is_file() else syn.stdout + syn.stderr
    if syn.timed_out or syn.returncode != 0:
        why = "timed out" if syn.timed_out else f"failed (exit {syn.returncode})"
        errs = [ln for ln in (syn.stderr + "\n" + syn.stdout + "\n" + log_text).splitlines() if "ERROR" in ln][:4]
        return StageResult("fpga", ERROR, artifacts=arts, messages=[f"fpga: Yosys synth_ecp5 {why}", *errs])
    cells = tf.yosys_cells(log_text)
    arts.append(f"{OUT}/design.json")
    metrics: dict = {"synth_luts": tf.synth_luts(cells), "synth_ffs": cells.get("TRELLIS_FF", 0),
                     "synth_bram": cells.get("DP16KD", 0)}

    if spec.pins:
        ports = tf.top_port_bits((out / "design.json").read_text(), project.top)
        missing, extra = sorted(set(ports) - set(spec.pins)), sorted(set(spec.pins) - set(ports))
        if missing or extra:
            msgs = ([f"fpga: ports without a pin in fpga.pins: {', '.join(missing)}"] if missing else []) + \
                   ([f"fpga: pins of no port of '{project.top}': {', '.join(extra)}"] if extra else [])
            return StageResult("fpga", FAIL, metrics, arts, msgs)
        (out / "pins.lpf").write_text(tf.lpf_text(spec.pins))
        lpf, arts = f"{cwd}/pins.lpf", arts + [f"{OUT}/pins.lpf"]
    else:
        lpf = f"{settings.PROJECT_MOUNT}/{spec.constraints}"

    freq = target_mhz(project)
    argv = ["nextpnr-ecp5", f"--{spec.device}", "--package", spec.package, "--speed", str(spec.speed),
            "--json", f"{cwd}/design.json", "--lpf", lpf, "--textcfg", f"{cwd}/design.config", "--freq", f"{freq:g}",
            "--report", f"{cwd}/report.json", "--seed", SEED, "--timing-allow-fail", "-l", f"{cwd}/nextpnr.log", "-q"]
    try:
        pnr = ctx.runner.run(argv, cwd, mounts, timeout=settings.DEFAULT_TIMEOUT_S)
    except ToolUnavailable as e:
        return StageResult("fpga", ERROR, metrics, arts, [f"tool container unavailable: {e}"])
    arts.append(f"{OUT}/nextpnr.log")
    pnr_log = (out / "nextpnr.log").read_text(errors="replace") if (out / "nextpnr.log").is_file() else pnr.stdout + pnr.stderr
    if pnr.timed_out:
        return StageResult("fpga", ERROR, metrics, arts, [f"fpga: nextpnr did not finish within {settings.DEFAULT_TIMEOUT_S} s"])
    report_file = out / "report.json"
    if pnr.returncode != 0 or not report_file.is_file():
        errs = tf.error_lines(pnr_log + "\n" + pnr.stderr)
        metrics["fits"] = 0
        # an ERROR line means nextpnr refused the design (too big, a bad pin or package); no line means it crashed
        return StageResult("fpga", FAIL if errs else ERROR, metrics, arts,
                           [f"fpga: nextpnr-ecp5 stopped (exit {pnr.returncode}); the design does not fit or the "
                            f"constraints are wrong (log: build/{project.pdk.name}/{OUT}/nextpnr.log)",
                            f"fpga: synthesis needs about {metrics['synth_luts']} LUT4, {metrics['synth_ffs']} flip-flops, "
                            f"{metrics['synth_bram']} block RAM", *errs])
    arts.append(f"{OUT}/report.json")
    metrics.update(tf.report_metrics(json.loads(report_file.read_text())))
    try:
        pack = ctx.runner.run(["ecppack", f"{cwd}/design.config", f"{cwd}/design.bit"], cwd, mounts,
                              timeout=settings.DEFAULT_TIMEOUT_S)
    except ToolUnavailable as e:
        return StageResult("fpga", ERROR, metrics, arts, [f"tool container unavailable: {e}"])
    bit = out / "design.bit"
    if pack.returncode != 0 or not bit.is_file() or bit.stat().st_size == 0:
        return StageResult("fpga", ERROR, metrics, arts, ["fpga: ecppack did not write a bitstream", *pack.stderr.splitlines()[-3:]])
    metrics["bitstream_bytes"] = bit.stat().st_size
    (out / "result.json").write_text(json.dumps(
        {"device": spec.device, "package": spec.package, "speed": spec.speed, "seed": SEED, "bitstream_sha256":
         hashlib.sha256(bit.read_bytes()).hexdigest(), "synth_cells": cells}, indent=1, sort_keys=True) + "\n")
    arts += [f"{OUT}/design.config", f"{OUT}/design.bit", f"{OUT}/result.json"]
    msgs: list[str] = []
    status = PASS
    if not metrics["fits"]:
        status = FAIL
        msgs.append("fpga: the design uses more of a resource than the device has")
    if not metrics["timing_met"]:
        status = FAIL
        msgs.append(f"fpga: timing not met: {metrics['fmax_mhz']:g} MHz reached, {metrics['target_mhz']:g} MHz needed")
    return StageResult("fpga", status, metrics, arts, msgs)
