"""SymbiYosys (`sby`) for the formal stage: the `.sby` file of a task and the reading of its result.

The result comes from the exit code of `sby` (PASS 0, FAIL 2, UNKNOWN 4, TIMEOUT 8, ERROR 16) and from its log. Nothing is
decided from a missing file: an exit code that is not one of these is an error, never a pass."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

ENGINE = "smtbmc yices"           # yices is the only SMT solver of the pinned image that sby can use (no boolector, z3)
EXIT = {0: "PASS", 2: "FAIL", 4: "UNKNOWN", 8: "TIMEOUT", 16: "ERROR"}


def sby_text(task, top: str, files: list[str], includes: list[str]) -> str:
    """The `.sby` file. Files are read by Yosys with `-formal` (so `FORMAL` is defined and `assert` works) and `-sv`."""
    inc = "".join(f" -I{d}" for d in includes)
    script = [f"read_verilog -formal -sv{inc} {f}" for f in files]
    script += [f"chparam -set {k} {v} {top}" for k, v in sorted(task.parameters.items())]
    script.append(f"prep -top {top}")
    return "\n".join(["[options]", f"mode {task.mode}", f"depth {task.depth}", "", "[engines]", f"{ENGINE}", "",
                      "[script]", *script]) + "\n"


@dataclass
class Result:
    status: str                    # proved | bounded | covered | failed | unverified | error
    detail: str = ""
    messages: list[str] = field(default_factory=list)

    @property
    def passed(self):
        return {"proved": True, "bounded": True, "covered": True, "failed": False}.get(self.status)


_FAILED = re.compile(r"failed assertion \S+ at (\S+) step (\d+)")


def classify(task, returncode: int, log: str, timed_out: bool = False) -> Result:
    """The verdict of one task. Only an exit code 0 gives a positive result; `bounded` is a bmc run that the project asked
    for (a claim up to `depth` steps), never the result of a `prove` run that did not converge."""
    if timed_out or returncode == 8:
        return Result("unverified", f"timed out ({task.mode}, depth {task.depth}); nothing is proved",
                      ["increase timeout_s or lower depth; the task is not verified"])
    if returncode == 0:
        if "DONE (PASS" not in log:
            return Result("error", "sby exited 0 without a PASS line in its log")
        if task.mode == "prove":
            if "successful proof" not in log:
                return Result("error", "sby passed a prove task without a proof line in its log")
            return Result("proved", f"proved by induction (base case to depth {task.depth})")
        if task.mode == "bmc":
            return Result("bounded", f"no violation up to depth {task.depth} (a bounded check, not a proof)")
        return Result("covered", "every cover statement is reachable")
    if returncode == 2:
        if task.mode == "cover":
            where = sorted(set(m for m in re.findall(r"summary:\s+\S+ at (\S+)\s*$", log, re.M)))
            return Result("failed", f"cover statement not reached within depth {task.depth}",
                          [f"unreached cover at {w}" for w in where[:5]] or ["a cover statement is unreachable"])
        hits = _FAILED.findall(log)
        what = f"assertion at {hits[0][0]} fails at step {hits[0][1]}" if hits else "an assertion fails"
        return Result("failed", what, [f"counterexample: {m}" for m in re.findall(r"counterexample trace \[\w+\]: (\S+)", log)[:2]])
    if returncode == 4:
        base_ok = re.search(r"returned pass for basecase", log) is not None
        ind_bad = re.search(r"returned FAIL for induction", log) is not None
        if base_ok and ind_bad:
            hits = _FAILED.findall(log)
            return Result("unverified", f"bounded to depth {task.depth}, but the induction did not converge: not a proof",
                          ["add the invariants that make the property inductive, or ask for mode bmc if a bounded claim is what you need"]
                          + ([f"induction fails at {hits[0][0]}"] if hits else []))
        return Result("unverified", "sby could not decide (UNKNOWN)")
    last = [ln for ln in log.splitlines() if "ERROR" in ln][:3]
    return Result("error", f"sby stopped with exit {returncode} ({EXIT.get(returncode, 'unknown code')})", last)
