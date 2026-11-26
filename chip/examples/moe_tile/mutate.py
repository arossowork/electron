"""Mutation testing for an icflow project: does its bench notice a deliberate bug in the RTL?

    uv run python chip/examples/moe_tile/mutate.py chip/examples/moe_unit chip/examples/moe_unit/mutations.json
        [--tests t_a,t_b] [--only id1,id2] [--jobs 4] [--timeout 900] [--json result.json] [--dc path/to/dc.sh]

The project is copied (never edited) to build/dev/mutate/<project>/<id>/ under the repository root, ONE mutation is
applied to the copy, and the RTL tests of the project (`level: rtl`, or the ones named by --tests) are compiled and run
with Icarus Verilog exactly as icflow does (`iverilog -g2012 -Wall`, `vvp -n`, the plusargs of chip.yaml, the same
include folders and extra sources), through dc.sh: that script runs a tool of the pinned container on the repository
root, mounted at /ws, so every file the run needs must be under the repository (the copy is). Files that chip.yaml
takes from a sibling folder (`../other/rtl/*.v`) are read from the original folder.

The mutation file is JSON (a list) or a Python file that defines MUTATIONS (a list); each entry:

    {"id": "m1", "file": "rtl/x.v", "find": "exact text", "replace": "other text", "description": "what the bug is",
     "regex": false, "count": 1}

`file` is relative to the project folder, `find` is an exact string (or a regular expression with "regex": true) that
must occur exactly `count` times (default 1: a mutation that no longer applies is an error, not a silent no-op).
Two optional keys for bugs that need more than one text change or a generated file:

    "edits": [{"file": ..., "find": ..., "replace": ..., "count": 1, "regex": false}, ...]   several replacements, all applied
    "post":  [["sh", "{project}/fw/build.sh", "--inside", "{project}"]]       commands run in the copy after the edits

(`edits` replaces the single `file`/`find`/`replace`, which stay a shorthand for one edit.) A `post` command runs
through dc.sh in the tool container, from the repository root; `{project}` is the copy of the project as a container path
(`/ws/build/dev/mutate/...`). It is for files the project generates from its sources (a ROM from firmware): a command
that fails makes the mutation INVALID.

Each mutation ends as
    CAUGHT   a test printed a line that starts with FAIL (or hung, exited non-zero, or printed no PASS: the test fails),
    MISSED   every test passed with the bug in: the bench is too weak,
    INVALID  the mutation did not apply or the mutated RTL does not compile (not a verdict on the bench).
The unmutated project runs first; if it does not pass, nothing is reported. Exit code 0 only if the baseline passes
and every mutation is CAUGHT.
"""

import argparse
import concurrent.futures as cf
import glob
import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DC = HERE / "dc.sh"
WORK = ROOT / "build" / "dev" / "mutate"


class MutationError(Exception):
    pass


def load_mutations(path):
    path = Path(path)
    if path.suffix == ".py":
        ns = {}
        exec(compile(path.read_text(), str(path), "exec"), ns)
        muts = ns["MUTATIONS"]
    else:
        muts = json.loads(path.read_text())
    ids = [m["id"] for m in muts]
    if len(set(ids)) != len(ids):
        raise MutationError("mutation ids are not unique")
    for m in muts:
        for key in ("id", "description"):
            if key not in m:
                raise MutationError(f"mutation {m.get('id', '?')}: missing key {key!r}")
        for e in edits_of(m):
            for key in ("file", "find", "replace"):
                if key not in e:
                    raise MutationError(f"mutation {m['id']}: missing key {key!r}")
    return muts


def edits_of(m):
    """The list of replacements of a mutation: `edits`, or the single file/find/replace of the shorthand."""
    if "edits" in m:
        return m["edits"]
    return [{k: m[k] for k in ("file", "find", "replace", "count", "regex") if k in m}]


def apply_mutation(project, m):
    """Edit the copy at `project` in place; returns the number of replacements."""
    total = 0
    for e in edits_of(m):
        target = project / e["file"]
        if not target.is_file():
            raise MutationError(f"{m['id']}: no file {e['file']}")
        text = target.read_text()
        want = e.get("count", 1)
        if e.get("regex"):
            found = len(re.findall(e["find"], text, flags=re.M))
            if found != want:
                raise MutationError(f"{m['id']}: the pattern matches {found} times, expected {want}")
            new = re.sub(e["find"], e["replace"], text, flags=re.M)
        else:
            found = text.count(e["find"])
            if found != want:
                raise MutationError(f"{m['id']}: the text occurs {found} times, expected {want}")
            new = text.replace(e["find"], e["replace"])
        if new == text:
            raise MutationError(f"{m['id']}: the replacement does not change the file")
        target.write_text(new)
        total += found
    return total


def run_post(m, copy, dc):
    """Run the `post` commands of a mutation in the copy; raises MutationError when one fails."""
    for argv in m.get("post", []):
        argv = [a.replace("{project}", "/ws/" + copy.resolve().relative_to(ROOT).as_posix()) for a in argv]
        run = subprocess.run([str(dc), *argv], capture_output=True, text=True, timeout=300)
        if run.returncode != 0:
            raise MutationError(f"{m['id']}: post command {argv[0]} failed: {(run.stderr or run.stdout).strip()[-200:]}")


class Layout:
    """The files a test needs, resolved against the original project and mapped to a copy of it."""

    def __init__(self, original, copy):
        self.original = original.resolve()
        self.copy = copy.resolve()

    def expand(self, pattern):
        """Files of a chip.yaml path or glob, relative to the original project."""
        hits = sorted(glob.glob(str(self.original / pattern), recursive=True))
        return [Path(h).resolve() for h in hits]

    def mapped(self, p):
        """The same file in the copy if it is inside the project, else the original."""
        try:
            return self.copy / p.relative_to(self.original)
        except ValueError:
            return p

    def rel(self, p):
        return p.relative_to(ROOT).as_posix()


def verdict(returncode, out):
    lines = [ln.strip() for ln in out.splitlines()]
    fails = [ln for ln in lines if ln.startswith("FAIL")]
    if returncode != 0:
        return False, f"exit code {returncode}"
    if fails:
        return False, fails[0]
    if "PASS" not in lines:
        return False, "no PASS line"
    return True, "PASS"


def run_test(layout, cfg, test, dc, tag, timeout):
    """Compile and run one RTL test of the copy. Returns ('pass'|'fail'|'compile', message)."""
    out_dir = WORK / tag / test["name"]
    out_dir.mkdir(parents=True, exist_ok=True)
    srcs = []
    for pat in cfg["sources"] + test.get("extra_sources", []):
        for f in layout.expand(pat):
            f = layout.mapped(f)
            if f not in srcs:
                srcs.append(f)
    bench = layout.mapped(layout.expand(test["bench"])[0])
    folders = [bench.parent, layout.copy] + sorted({f.parent for f in srcs})
    incs = []
    for d in folders:
        if d not in incs:
            incs.append(d)
    vvp = out_dir / "tb.vvp"
    argv = ["iverilog", "-g2012", "-Wall", "-o", layout.rel(vvp)] + [f"-I{layout.rel(d)}" for d in incs]
    argv += [layout.rel(bench)] + [layout.rel(f) for f in srcs]
    comp = subprocess.run([str(dc), *argv], capture_output=True, text=True, timeout=300)
    (out_dir / "compile.log").write_text(comp.stdout + comp.stderr)
    if comp.returncode != 0:
        errs = [ln for ln in (comp.stderr + comp.stdout).splitlines() if "error" in ln.lower() or "syntax" in ln.lower()]
        return "compile", (errs[0] if errs else "compile failed")
    plus = []
    for a in test.get("plusargs", []):
        a = a.replace("{project}", layout.rel(layout.copy)).replace("{workspace}", layout.rel(layout.original.parent))
        plus.append("+" + a)
    try:
        run = subprocess.run([str(dc), "vvp", "-n", layout.rel(vvp), *plus], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return "fail", f"timeout after {timeout} s"
    (out_dir / "run.log").write_text(run.stdout + run.stderr)
    ok, why = verdict(run.returncode, run.stdout)
    return ("pass" if ok else "fail"), why


def run_project(layout, cfg, tests, dc, tag, timeout):
    """All tests, stopping at the first one that does not pass. Returns (status, test name, message)."""
    for test in tests:
        status, msg = run_test(layout, cfg, test, dc, tag, timeout)
        if status != "pass":
            return status, test["name"], msg
    return "pass", "", "PASS"


def prepare(original, tag):
    copy = WORK / tag / "project"
    if copy.exists():
        shutil.rmtree(copy)
    copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(original, copy, ignore=shutil.ignore_patterns("build", "__pycache__"))
    return copy


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("project", type=Path)
    ap.add_argument("mutations", type=Path)
    ap.add_argument("--tests", default="", help="comma list of test names (default: every test with level rtl)")
    ap.add_argument("--only", default="", help="comma list of mutation ids")
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--timeout", type=int, default=900, help="seconds per simulation")
    ap.add_argument("--json", type=Path, help="write the result table as JSON")
    ap.add_argument("--dc", type=Path, default=DC)
    ns = ap.parse_args(argv)

    project = ns.project.resolve()
    cfg = yaml.safe_load((project / "chip.yaml").read_text())
    names = [n for n in ns.tests.split(",") if n]
    tests = [t for t in cfg.get("tests", []) if (t["name"] in names if names else t.get("level", "rtl") == "rtl")]
    if not tests:
        print("no test to run", file=sys.stderr)
        return 2
    muts = load_mutations(ns.mutations)
    only = [n for n in ns.only.split(",") if n]
    if only:
        muts = [m for m in muts if m["id"] in only]
    name = cfg["name"]

    t0 = time.time()
    copy = prepare(project, f"{name}/baseline")
    base = run_project(Layout(project, copy), cfg, tests, ns.dc, f"{name}/baseline", ns.timeout)
    print(f"baseline: {base[0].upper()} ({time.time() - t0:.0f} s) {base[2] if base[0] != 'pass' else ''}")
    if base[0] != "pass":
        print(f"the unmutated project does not pass: test {base[1]}: {base[2]}", file=sys.stderr)
        return 2

    def one(m):
        tag = f"{name}/{m['id']}"
        copy = prepare(project, tag)
        try:
            apply_mutation(copy, m)
            run_post(m, copy, ns.dc)
        except MutationError as e:
            return m, "INVALID", "", str(e)
        status, tname, msg = run_project(Layout(project, copy), cfg, tests, ns.dc, tag, ns.timeout)
        if status == "compile":
            return m, "INVALID", tname, f"does not compile: {msg}"
        if status == "pass":
            return m, "MISSED", "", "every test passed"
        return m, "CAUGHT", tname, msg

    with cf.ThreadPoolExecutor(max_workers=max(1, ns.jobs)) as pool:
        results = list(pool.map(one, muts))

    width = max(len(m["id"]) for m, *_ in results) if results else 4
    print(f"\n{'id':{width}}  {'result':8}  by test / first message")
    for m, res, tname, msg in results:
        print(f"{m['id']:{width}}  {res:8}  {tname + ': ' if tname else ''}{msg[:110]}")
        print(f"{'':{width}}            {m['description']}")
    counts = {k: sum(1 for _, r, *_ in results if r == k) for k in ("CAUGHT", "MISSED", "INVALID")}
    print(f"\n{len(results)} mutations: {counts['CAUGHT']} caught, {counts['MISSED']} missed, {counts['INVALID']} invalid "
          f"({time.time() - t0:.0f} s)")
    if ns.json:
        ns.json.write_text(json.dumps([{"id": m["id"], "result": r, "test": t, "message": msg,
                                        "description": m["description"]} for m, r, t, msg in results], indent=2) + "\n")
    return 0 if counts["MISSED"] == 0 and counts["INVALID"] == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
