#!/usr/bin/env python3
"""Mutation check of the testbench: injects deliberate pipeline bugs into temporary copies of rtl/rv32i_pipe.v and
confirms that the testbench catches each one. Nothing is written inside the project.

    chip/examples/rv32i_pipe/tb/mutate.py [-j N] [name ...]

Needs docker and the pinned tool image (like `icflow doctor`). Each mutant is run through the test sets in order and
the first set that fails is reported, with its first FAIL line.
"""
import argparse
import concurrent.futures as cf
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
IMAGE = "hpretl/iic-osic-tools@sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380"

# name, description, old text (must occur exactly once), new text
MUTANTS = [
    ("fwd_priority", "forwarding into D: the older producer (W) beats the younger one (M)",
     "    wire [31:0] d_rs1 = hm1 ? m_res : (hw1 ? w_fwd : (hb1 ? b_val : rf_r1));",
     "    wire [31:0] d_rs1 = hw1 ? w_fwd : (hm1 ? m_res : (hb1 ? b_val : rf_r1));"),
    ("no_flush_x", "a taken branch in X does not flush the fetch queue",
     "    assign flush       = x_redirect | d_redirect;",
     "    assign flush       = d_redirect;"),
    ("wrongpath_enters_x", "the instruction behind a taken branch is not squashed on its way into X",
     "            e_valid <= d_adv & ~x_kill;\n            e_we    <= d_adv & ~x_kill & d_writes;",
     "            e_valid <= d_adv;\n            e_we    <= d_adv & d_writes;"),
    ("store_not_suppressed", "a bubble in X that decodes as a store still drives the data bus",
     "m_wstrb <= (e_valid & e_is_store & ~x_trap) ? st_strb : 4'b0000;",
     "m_wstrb <= (e_is_store & ~x_trap) ? st_strb : 4'b0000;"),
    ("d_adv_ignores_stall", "D advances while the data memory holds M (the freeze does not reach D)",
     "    assign d_adv = d_have & ~ld_use & ~m_stall;",
     "    assign d_adv = d_have & ~ld_use;"),
    ("no_loaduse_m", "no stall for a load one stage ahead (distance 2)",
     "(hx1 ? e_is_load : (hm1 & m_is_load)) | (hx2 ? e_is_load : (hm2 & m_is_load))",
     "(hx1 ? e_is_load : 1'b0) | (hx2 ? e_is_load : 1'b0)"),
    ("no_wb_bypass", "no bypass of the write-back value into the register read in D",
     "    wire [31:0] d_rs1 = hm1 ? m_res : (hw1 ? w_fwd : (hb1 ? b_val : rf_r1));",
     "    wire [31:0] d_rs1 = hm1 ? m_res : (hw1 ? w_fwd : rf_r1);"),
    ("x0_forwarded", "a write to x0 is forwarded (rd != 0 test dropped)",
     "    wire d_writes  = (is_lui | is_auipc | is_jal | is_jalr | is_load | is_opimm | is_opreg) & (rd != 5'd0);",
     "    wire d_writes  = (is_lui | is_auipc | is_jal | is_jalr | is_load | is_opimm | is_opreg);"),
    ("b_no_wb_fwd", "no bypass of the write-back value into operand b / store data read in D",
     "    wire [31:0] d_rs2 = hm2 ? m_res : (hw2 ? w_fwd : (hb2 ? b_val : rf_r2));",
     "    wire [31:0] d_rs2 = hm2 ? m_res : (hw2 ? w_fwd : rf_r2);"),
    ("store_data_no_m_fwd", "store data is not forwarded from M into X",
     "wire [31:0] xr2 = ({32{e_sr_m}} & m_res)",
     "wire [31:0] xr2 = ({32{1'b0}} & m_res)"),
    ("load_fwd_raw", "a load in W is forwarded to D as the unaligned word (w_res) instead of the aligned data",
     "    wire [31:0] w_fwd = w_is_load ? ld_val : w_res;",
     "    wire [31:0] w_fwd = w_res;"),
    ("xb_no_m_fwd", "operand b is not forwarded from M into X",
     "({32{e_sb_m}} & m_res) |", "({32{1'b0}} & m_res) |"),
    ("stale_load_data", "a load that follows a stalled access takes the data of the wrong cycle (aligned from the previous word)",
     "    wire [31:0] ld_sh = dmem_rdata >> {w_res[1:0], 3'b000};",
     "    reg [31:0] prev_rdata; always @(posedge clk) prev_rdata <= dmem_rdata;\n"
     "    wire [31:0] ld_sh = (m_valid & ~m_mem & w_is_load ? prev_rdata : dmem_rdata) >> {w_res[1:0], 3'b000};"),
    ("trap_no_squash", "younger instructions are not squashed after a trap",
     "    wire   x_kill      = x_redirect | x_trap_fire;",
     "    wire   x_kill      = x_redirect;"),
    ("branch_trap_not_taken", "a not-taken branch to a misaligned target traps",
     "(br_taken & e_jmis)", "(e_is_branch & e_jmis)"),
    ("fetch_pend_dropped", "a redirect while an instruction request waits changes the request (protocol) and keeps the stale response",
     "            if (flush & ~held) fa <= flush_tgt;",
     "            if (flush) fa <= flush_tgt;"),
    ("drop_pend_dropped", "the response of a stale request is kept",
     "            drop   <= acc & (flush | pend);",
     "            drop   <= acc & flush;"),
    ("queue_overflow", "the fetch credit allows one entry too many",
     "(occ < 4'd4)", "(occ < 4'd5)"),
    ("reset_keeps_store", "reset does not abandon the data request",
     "            m_valid <= 1'b0; m_we <= 1'b0; m_mem <= 1'b0; m_trap <= 1'b0; m_wstrb <= 4'b0000;",
     "            m_valid <= 1'b0; m_we <= 1'b0; m_trap <= 1'b0;"),
    ("jalr_bit0", "jalr does not clear bit 0 of the target before the misalignment check (uses sum[0])",
     "(e_is_jalr & alu_sum[1])", "(e_is_jalr & (alu_sum[1] | alu_sum[0]))"),
    ("d_jal_over_x", "a jal in D wins over a taken branch in X",
     "    assign flush_tgt   = x_redirect ? (e_is_jalr ? alu_sum[31:2] : e_aux) : d_tgt;",
     "    assign flush_tgt   = d_redirect ? d_tgt : (e_is_jalr ? alu_sum[31:2] : e_aux);"),
]

STAGES = [
    ("ISA tests, memories always ready", ["+sets=1", "+cfgs=1"]),
    ("generated directed, trap and x0 programs, always ready", ["+sets=2", "+cfgs=1", "+sweep=0"]),
    ("built-in directed tests", ["+sets=8", "+cfgs=1"]),
    ("random programs, always ready", ["+sets=4", "+cfgs=1", "+nrand=3"]),
    ("ISA tests, both buses random ready", ["+sets=1", "+cfgs=8"]),
    ("generated programs, both buses random ready and latency", ["+sets=2", "+cfgs=24", "+sweep=0"]),
    ("ISA tests, one bus random at a time, and the data bus with latency and sparse ready", ["+sets=1", "+cfgs=54"]),
    ("reset tests", ["+sets=16"]),
    ("ISA and directed programs with wait states and the periodic sweep", ["+sets=3", "+cfgs=62", "+sweep=1"]),
    ("random programs with wait states", ["+sets=4", "+cfgs=62", "+nrand=4"]),
]


def docker(mount_rw, cmd):
    return ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "IIC_OSIC_TOOLS_QUIET=1",
            "-v", f"{PROJ}:/w:ro", "-v", f"{mount_rw}:/m", "-w", "/w", IMAGE, "--skip", "sh", "-c", cmd]


def run_mutant(m, skip_isa=False):
    name, desc, old, new = m
    src = open(os.path.join(PROJ, "rtl/rv32i_pipe.v")).read()
    if src.count(old) != 1:
        return name, desc, "NOT APPLIED", f"pattern found {src.count(old)} times"
    tmp = tempfile.mkdtemp(prefix=f"mut_{name}_")
    os.chmod(tmp, 0o777)
    try:
        open(os.path.join(tmp, "rv32i_pipe.v"), "w").write(src.replace(old, new))
        for f in os.listdir(os.path.join(PROJ, "rtl")):
            if f.endswith(".v") and f != "rv32i_pipe.v":
                shutil.copy(os.path.join(PROJ, "rtl", f), tmp)
        r = subprocess.run(docker(tmp, "iverilog -g2012 -Itb -o /m/t.vvp tb/tb_rtl.v /m/*.v"), capture_output=True, text=True)
        if r.returncode != 0:
            return name, desc, "COMPILE ERROR", r.stderr.strip().splitlines()[-1] if r.stderr.strip() else ""
        for stage, args in (STAGES[1:] if skip_isa else STAGES):
            r = subprocess.run(docker(tmp, "vvp -n /m/t.vvp +hexdir=/w/fw/hex +failfast " + " ".join(args)),
                               capture_output=True, text=True)
            fails = [ln for ln in r.stdout.splitlines() if ln.startswith("FAIL") and "failfast" not in ln]
            if fails or "PASS" not in r.stdout.splitlines():
                return name, desc, "CAUGHT: " + stage, fails[0] if fails else r.stdout.strip()[-120:]
        return name, desc, "SURVIVED", ""
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-j", type=int, default=4)
    ap.add_argument("--skip-isa", action="store_true", help="leave out the rv32ui stage: shows what the new tests catch alone")
    ap.add_argument("names", nargs="*")
    args = ap.parse_args()
    todo = [m for m in MUTANTS if not args.names or m[0] in args.names]
    survived = 0
    with cf.ThreadPoolExecutor(args.j) as ex:
        for name, desc, verdict, line in ex.map(lambda m: run_mutant(m, args.skip_isa), todo):
            print(f"{name:22s} {verdict}\n    {desc}\n    {line}", flush=True)
            survived += verdict in ("SURVIVED", "NOT APPLIED", "COMPILE ERROR")
    print(f"{len(todo) - survived} of {len(todo)} mutants caught")
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main())
