"""System measurements of the moe-tile demonstrator: the control die and four real tiles (tb/tb_moe_system.v).

    uv run python chip/examples/moe_ctrl/measure_system.py [--tokens 32] [--warm 4] [--jobs 4]
        [--allocs b2,b4,b8,mixed] [--patterns uniform,skewed] [--pf 0,1] [--out result.md] [--raw stats.json]

For every (allocation, router pattern, pf_en) it runs the system bench with +stats=1 on a token list of `--tokens` tokens
(the golden token stream: its first 8 tokens are the golden tokens), compares the run with the golden model as the
committed tests do (the expected output and the per-tile counters of the golden cache simulator are generated into
build/dev/sys_measure/ for this token count), and prints markdown tables from the STAT lines of the bench. The window of
the measurement starts when the die takes token `--warm` (the first tokens fill the caches) and ends with the last output
byte, so the CONFIG phase and the cold start are not in the per-token numbers. The simulation runs in the tool container
through chip/examples/moe_tile/dc.sh (Icarus Verilog), about 4000 cycles per second.

Meaning of the columns (cycles per token unless said otherwise):
  cycles          the window divided by the tokens in it
  embed           die waits for the ROW of tile 0 (EMBED sent, the tile reads the row from its slow memory)
  die             die's own work: the unit commands (RMS norm, router, gate, weighting, residual), top-2, output, and the
                  hand-over of the descriptors of the two ACT messages
  collect         from the second ACT sent to the second RES received, split by what the tile that answers LAST does in
                  every cycle: sm = its slow-memory loader has cs_n low, compute = its unit is busy, other = firmware,
                  link and everything else (the tile's own sequencing)
  hit rate        act_hit / (act_hit + act_miss) over the four tiles in the window (the whole run is the golden's)
  words           slow-memory words read per token (records, embedding rows, index table)
  link bytes      bytes over the 8 links per token, die to tiles and tiles to die
"""

import argparse
import concurrent.futures as cf
import json
import re
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import gen_ctrl_vectors as gen  # noqa: E402

DC = ROOT / "chip" / "examples" / "moe_tile" / "dc.sh"
WORK = ROOT / "build" / "dev" / "sys_measure"
GOLD = gen.GOLDEN
SRC = ["chip/examples/moe_ctrl/rtl/*.v", "chip/examples/moe_tile/rtl/*.v", "chip/examples/rv32i_core/rtl/*.v",
       "chip/examples/moe_unit/rtl/*.v"]


def rel(p):
    return Path(p).resolve().relative_to(ROOT).as_posix()


def make_data(tokens, allocs, patterns, pfs):
    """Tokens, expected output and per-run counters of the golden model for `tokens` tokens (build/dev/sys_measure)."""
    WORK.mkdir(parents=True, exist_ok=True)
    toks = gen.mm.gen_tokens(gen.SEED, tokens)
    (WORK / f"tokens{tokens}.hex").write_text(gen.mm.hex_lines(toks))
    for alloc in allocs:
        for pattern in patterns:
            m = gen.mm.Model(gen.SEED, alloc, pattern)
            for pf in pfs:
                run = m.run(toks, prefetch=bool(pf))
                if pf == pfs[0]:
                    (WORK / f"expect{tokens}_{alloc}_{pattern}.hex").write_text(
                        gen.mm.hex_lines([v for r in run["tokens"] for v in r["x"]]))
                (WORK / f"cnt{tokens}_{alloc}_{pattern}_pf{pf}.hex").write_text(
                    gen.hex32(gen.counter_words(run["cache"].summary())))


def compile_bench():
    vvp = WORK / "sys.vvp"
    argv = ["iverilog", "-g2012", "-Wall", "-o", rel(vvp), "-Ichip/examples/moe_ctrl/tb", "-Ichip/examples/moe_ctrl/rtl",
            "chip/examples/moe_ctrl/tb/tb_moe_system.v"]
    for pat in SRC:
        argv += [rel(f) for f in sorted(ROOT.glob(pat))]
    r = subprocess.run([str(DC), *argv], capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        raise SystemExit("compile failed:\n" + (r.stdout + r.stderr)[-2000:])
    return vvp


def run_one(vvp, tokens, warm, alloc, pattern, pf, extra):
    args = [f"+gdir={rel(GOLD)}", f"+datadir={rel(HERE / 'data')}", f"+alloc={alloc}", f"+pattern={pattern}", f"+pf={pf}",
            f"+tokens={rel(WORK / f'tokens{tokens}.hex')}", f"+expect={rel(WORK / f'expect{tokens}_{alloc}_{pattern}.hex')}",
            f"+counters={rel(WORK / f'cnt{tokens}_{alloc}_{pattern}_pf{pf}.hex')}", "+stats=1", f"+warm={warm}", *extra]
    t0 = time.time()
    r = subprocess.run([str(DC), "vvp", "-n", rel(vvp), *args], capture_output=True, text=True, timeout=7200)
    (WORK / f"run_{alloc}_{pattern}_pf{pf}.log").write_text(r.stdout + r.stderr)
    lines = r.stdout.splitlines()
    ok = any(ln.strip() == "PASS" for ln in lines) and not any(ln.startswith("FAIL") for ln in lines)
    return {"alloc": alloc, "pattern": pattern, "pf": pf, "ok": ok, "seconds": round(time.time() - t0, 1),
            "fail": next((ln for ln in lines if ln.startswith("FAIL")), None), "stat": parse(lines)}


def parse(lines):
    d = {"tokens": [], "layers": [], "tiles": {}, "packets": {}}
    for ln in lines:
        if not ln.startswith("STAT "):
            continue
        parts = ln.split()
        kv = {k: int(v) if re.fullmatch(r"-?\d+", v) else v for k, v in (p.split("=", 1) for p in parts if "=" in p)}
        kind = parts[1]
        if kind == "token":
            d["tokens"].append(kv["cycles"])
        elif kind == "layer":
            d["layers"].append(kv)
        elif kind == "tile":
            d["tiles"][int(parts[2])] = kv
        elif kind == "packets":
            d["packets"][int(parts[2])] = kv
        else:
            d[kind] = kv
    return d


def summarize(res):
    s = res["stat"]
    w = s["cycles"]["window_tokens"]
    b = s["buckets"]
    tiles = s["tiles"]
    hit = sum(t["act_hit"] for t in tiles.values())
    miss = sum(t["act_miss"] for t in tiles.values())
    words = sum(t["words"] for t in tiles.values())
    to_b = sum(t["to_tile_bytes"] for t in tiles.values())
    from_b = sum(t["from_tile_bytes"] for t in tiles.values())
    row = {
        "cycles": s["cycles"]["window"] / w,
        "embed": b["embed"] / w,
        "die": (b["die"] + b["dispatch"] + b["idle"]) / w,
        "collect": b["collect"] / w,
        "sm": b["collect_sm"] / w, "compute": b["collect_compute"] / w, "other": b["collect_other"] / w,
        "hit": hit / (hit + miss) if hit + miss else float("nan"),
        "words": words / w, "to_bytes": to_b / w, "from_bytes": from_b / w,
        "act": sum(p["ACT"] for p in s["packets"].values()) / w,
        "pref": sum(p["PREFETCH"] for p in s["packets"].values()) / w,
        "pf_load": sum(t["pf_load"] for t in tiles.values()) / w,
        "busiest_sm": max(t["sm_cycles"] for t in tiles.values()) / w,
        "busiest_unit": max(t["unit_busy_cycles"] for t in tiles.values()) / w,
        "per_token_first": s["tokens"][0] if s["tokens"] else 0,
    }
    row["check"] = row["embed"] + row["die"] + row["collect"] - row["cycles"]
    return row


def tables(results, tokens, warm):
    rows = {(r["alloc"], r["pattern"], r["pf"]): summarize(r) for r in results if r["ok"]}
    keys = sorted(rows, key=lambda k: (k[1], k[2], ["b2", "b4", "b8", "mixed"].index(k[0])))
    out = []
    out.append(f"System measurements: {tokens} tokens of the golden token stream, window from token {warm} on "
               f"({tokens - warm} tokens), cycles per token at the 10 ns testbench clock (cycles, not time).\n")
    out.append("| router | pf | alloc | cycles/token | embed | die | collect | of which sm load | tile compute | tile other | hit rate | words/token | link bytes/token to tiles | from tiles |")
    out.append("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for k in keys:
        r = rows[k]
        out.append(f"| {k[1]} | {k[2]} | {k[0]} | {r['cycles']:.0f} | {r['embed']:.0f} | {r['die']:.0f} | {r['collect']:.0f} | {r['sm']:.0f} | "
                   f"{r['compute']:.0f} | {r['other']:.0f} | {r['hit']:.3f} | {r['words']:.0f} | {r['to_bytes']:.0f} | {r['from_bytes']:.0f} |")
    out.append("")
    out.append("| router | pf | alloc | ACT/token | PREFETCH/token | pf loads/token | busiest tile: sm cycles/token | busiest tile: unit cycles/token | cold token 0 (cycles) |")
    out.append("|---|---|---|---|---|---|---|---|---|")
    for k in keys:
        r = rows[k]
        out.append(f"| {k[1]} | {k[2]} | {k[0]} | {r['act']:.1f} | {r['pref']:.1f} | {r['pf_load']:.2f} | {r['busiest_sm']:.0f} | {r['busiest_unit']:.0f} | {r['per_token_first']} |")
    bad = [r for r in results if not r["ok"]]
    if bad:
        out.append("\nFAILED: " + ", ".join(f"{r['alloc']}_{r['pattern']}_pf{r['pf']} ({r['fail']})" for r in bad))
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--tokens", type=int, default=32)
    ap.add_argument("--warm", type=int, default=4)
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--allocs", default="b2,b4,b8,mixed")
    ap.add_argument("--patterns", default="uniform,skewed")
    ap.add_argument("--pf", default="0,1")
    ap.add_argument("--extra", default="", help="more plusargs for the bench, space separated (for example gap=3)")
    ap.add_argument("--out", type=Path)
    ap.add_argument("--raw", type=Path, help="write the parsed STAT data as JSON")
    ns = ap.parse_args(argv)
    allocs, patterns, pfs = ns.allocs.split(","), ns.patterns.split(","), [int(x) for x in ns.pf.split(",")]
    make_data(ns.tokens, allocs, patterns, pfs)
    vvp = compile_bench()
    extra = [("+" + e) for e in ns.extra.split()]
    jobs = [(a, p, pf) for p in patterns for pf in pfs for a in allocs]
    t0 = time.time()
    with cf.ThreadPoolExecutor(ns.jobs) as ex:
        futs = [ex.submit(run_one, vvp, ns.tokens, ns.warm, a, p, pf, extra) for a, p, pf in jobs]
        results = [f.result() for f in futs]
    text = tables(results, ns.tokens, ns.warm)
    print(text)
    print(f"\n({len(results)} runs, {time.time() - t0:.0f} s, {ns.jobs} jobs)")
    if ns.out:
        ns.out.write_text(text + "\n")
    if ns.raw:
        ns.raw.write_text(json.dumps(results, indent=1))
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
