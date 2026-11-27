"""Design views of the chip side of the UI: timing paths, placement and IR-drop maps, VCD waveforms, the RTL hierarchy and
schematics (Yosys), layer renders of the GDS (KLayout), thermal results.

They read what icflow left in `build/<pdk>/` and render on request in the pinned tool container. The renders go to
ui/.cache, keyed by the input, never into `build/`. A render runs once per input: a second request while it runs, or
after it finished, does not start another one. Nothing here is built from request data except a project name and a PDK
that `chipview` has already checked, and a file key that is matched against a fixed pattern."""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

import chipview as cv

TOO_LARGE_GDS = 400 * 1024 * 1024
RTL_FULL_CELLS = 600           # a module with more cells than this is drawn at the hierarchy level only
RTL_HIER_MAX = 80              # more submodule instances than this: not drawn
MAX_RPT_BYTES = 12 * 1024 * 1024
MAX_VCD_BYTES = 40 * 1024 * 1024
MAX_VCD_SIGNALS = 300
MAX_VCD_CHANGES = 400_000
RUNS: dict[str, dict] = {}     # key -> {status: running|done|failed, error}
LOCK = threading.Lock()


def _run_dir(d: Path, pdk: str) -> Path:
    return d / "build" / pdk / "runs" / "icflow"


# ---------------------------------------------------------------- timing paths

_START = re.compile(r"^Startpoint:\s*(\S+)(?:\s*\((.*)\))?")
_END = re.compile(r"^Endpoint:\s*(\S+)(?:\s*\((.*)\))?")
_SLACK = re.compile(r"^\s*(-?\d+\.\d+)\s+slack \((MET|VIOLATED)\)")


def parse_paths(text: str, corner: str, kind: str, limit: int = 6) -> list[dict]:
    """Paths of an OpenSTA report_checks text: start point, end point, slack. `kind` is setup (max) or hold (min)."""
    rows = []
    for block in re.split(r"\n(?=Startpoint:)", text):
        if not block.startswith("Startpoint:"):
            continue
        lines = block.splitlines()
        s, e = _START.match(lines[0]), next((_END.match(x) for x in lines[:4] if x.startswith("Endpoint:")), None)
        slack = next((_SLACK.match(x) for x in lines if _SLACK.match(x)), None)
        if not (s and e and slack):
            continue
        arrival = next((float(m.group(1)) for x in lines if (m := re.match(r"^\s*(-?\d+\.\d+)\s+data arrival time", x))), None)
        required = next((float(m.group(1)) for x in lines if (m := re.match(r"^\s*(-?\d+\.\d+)\s+data required time", x))), None)
        group = next((x.split(":", 1)[1].strip() for x in lines if x.startswith("Path Group:")), "")
        rows.append({"corner": corner, "kind": kind, "start": s.group(1), "start_kind": s.group(2) or "", "end": e.group(1),
                     "end_kind": e.group(2) or "", "group": group, "slack": float(slack.group(1)), "met": slack.group(2) == "MET",
                     "arrival": arrival, "required": required, "text": "\n".join(lines[:90])})
        if len(rows) >= limit:
            break
    return rows


def timing_paths(name: str, pdk: str, per_file: int = 4) -> dict:
    d = cv.project_dir(name)
    cv.check_pdk(pdk)
    run = _run_dir(d, pdk)
    dirs = sorted(run.glob("*-openroad-stapostpnr"))
    if not dirs:
        return {"state": "missing", "reason": "the build holds no post-route STA reports (runs/icflow/*-openroad-stapostpnr)"}
    rows, corners = [], []
    for cdir in sorted(p for p in dirs[-1].iterdir() if p.is_dir()):
        corners.append(cdir.name)
        for fname, kind in (("max.rpt", "setup"), ("min.rpt", "hold")):
            f = cdir / fname
            if f.is_file() and f.stat().st_size <= MAX_RPT_BYTES:
                rows += parse_paths(f.read_text(errors="replace"), cdir.name, kind, per_file)
    if not rows:
        return {"state": "missing", "reason": "the STA reports hold no path"}
    return cv.clean({"state": "ready", "source": f"build/{pdk}/runs/icflow/{dirs[-1].name}", "corners": corners, "rows": rows})


# ---------------------------------------------------------------- placement and IR-drop maps

def _find(d: Path, pdk: str, pattern: str) -> Path | None:
    hits = sorted((_run_dir(d, pdk)).glob(pattern))
    return hits[0] if hits else None


def parse_def(text: str) -> dict:
    """Die area, pins and the placed instances of a DEF (units from UNITS DISTANCE MICRONS)."""
    u = re.search(r"UNITS DISTANCE MICRONS (\d+)", text)
    unit = float(u.group(1)) if u else 1000.0
    die = re.search(r"DIEAREA\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)\s*\(\s*(-?\d+)\s+(-?\d+)\s*\)", text)
    out: dict = {"die": [float(die.group(i)) / unit for i in range(1, 5)] if die else None, "pins": [], "instances": []}
    pins = re.search(r"^PINS \d+ ;(.*?)^END PINS", text, re.S | re.M)
    for blk in re.split(r"\n\s*- ", pins.group(1))[1:] if pins else []:
        if "+ SPECIAL" in blk:
            continue
        nm = re.match(r"(\S+)", blk)
        dr = re.search(r"\+ DIRECTION (\w+)", blk)
        ly = re.search(r"\+ LAYER (\S+)", blk)
        pl = re.search(r"\+ (?:PLACED|FIXED) \(\s*(-?\d+)\s+(-?\d+)\s*\)", blk)
        if nm and pl:
            out["pins"].append({"name": nm.group(1), "dir": (dr.group(1) if dr else "").lower(), "layer": ly.group(1) if ly else "",
                                "x": int(pl.group(1)) / unit, "y": int(pl.group(2)) / unit})
    comp = re.search(r"^COMPONENTS \d+ ;(.*?)^END COMPONENTS", text, re.S | re.M)
    for m in re.finditer(r"- (\S+) (\S+) .*?\+ (?:PLACED|FIXED) \(\s*(-?\d+)\s+(-?\d+)\s*\)", comp.group(1) if comp else "") if comp else ():
        out["instances"].append((m.group(2), int(m.group(3)) / unit, int(m.group(4)) / unit))
    return out


_FILL = re.compile(r"(fill|decap|tap|diode|phy_|endcap)", re.I)


def density(inst: list, die: list, n: int = 32) -> dict:
    """Logic instances per bin (fillers, decaps and tap cells left out): where the placer put the cells."""
    w, h = die[2] - die[0], die[3] - die[1]
    nx = n
    ny = max(1, round(n * h / w)) if w > 0 else n
    bins = [0] * (nx * ny)
    for typ, x, y in inst:
        if _FILL.search(typ):
            continue
        i = min(nx - 1, max(0, int((x - die[0]) / w * nx))) if w > 0 else 0
        j = min(ny - 1, max(0, int((y - die[1]) / h * ny))) if h > 0 else 0
        bins[j * nx + i] += 1
    return {"nx": nx, "ny": ny, "bins": bins, "max": max(bins) if bins else 0, "total": sum(bins)}


def ir_points(csv_text: str, cap: int = 6000) -> dict:
    pts = []
    for ln in csv_text.splitlines()[1:]:
        p = ln.split(",")
        if len(p) >= 6:
            try:
                pts.append([float(p[3]), float(p[4]), float(p[5])])
            except ValueError:
                pass
    step = max(1, len(pts) // cap)
    shown = pts[::step]
    vs = [p[2] for p in pts]
    return {"points": shown, "n": len(pts), "vmin": min(vs) if vs else None, "vmax": max(vs) if vs else None}


def maps(name: str, pdk: str) -> dict:
    """Pins, placement density and IR-drop points from the DEF and the IR-drop CSV files of the flow run. Each part
    is absent (None) when the build does not hold its source."""
    d = cv.project_dir(name)
    cv.check_pdk(pdk)
    deff = _find(d, pdk, "final/def/*.def")
    if deff is None or deff.stat().st_size > 400 * 1024 * 1024:
        return {"state": "missing", "reason": "the build holds no final DEF (runs/icflow/final/def)" if deff is None else "the DEF is too large to read here"}
    p = parse_def(deff.read_text(errors="replace"))
    if not p["die"]:
        return {"state": "missing", "reason": "the DEF has no DIEAREA"}
    out = {"state": "ready", "die": p["die"], "pins": p["pins"][:400], "pin_count": len(p["pins"]),
           "density": density(p["instances"], p["die"]) if p["instances"] else None, "ir": {}, "sources": {"def": str(deff.relative_to(d))}}
    ird = _find(d, pdk, "*-openroad-irdropreport")
    for f in sorted(ird.glob("net-*.csv")) if ird else []:
        if f.stat().st_size < 60 * 1024 * 1024:
            out["ir"][f.stem[4:]] = ir_points(f.read_text(errors="replace"))
    return cv.clean(out)


# ---------------------------------------------------------------- waveforms (VCD)

def vcd_files(name: str, pdk: str) -> list[dict]:
    d = cv.project_dir(name)
    cv.check_pdk(pdk)
    base = d / "build" / pdk
    out = []
    for root, dirs, files in os.walk(base):
        dirs[:] = [x for x in dirs if x not in ("runs", "equiv")]
        for f in sorted(files):
            if f.endswith(".vcd"):
                p = Path(root) / f
                rel = p.relative_to(base).as_posix()
                out.append({"path": rel, "bytes": p.stat().st_size, "label": rel.split("/")[1] if rel.startswith("formal/") and "/" in rel else rel,
                            "kind": "formal cover trace" if rel.startswith("formal/") else "simulation"})
    return out[:40]


def sim_logs(name: str, pdk: str) -> list[dict]:
    d = cv.project_dir(name)
    cv.check_pdk(pdk)
    out = []
    for p in sorted((d / "build" / pdk / "sim").glob("*/run.log")) if (d / "build" / pdk / "sim").is_dir() else []:
        out.append({"test": p.parent.name, "text": p.read_text(errors="replace")[-6000:]})
    return out


def parse_vcd(text: str) -> dict:
    """Signals and value changes of a VCD (scalars and vectors; reals are skipped)."""
    ts = re.search(r"\$timescale\s+(\S+)\s*(\S*)\s*\$end", text)
    scope: list[str] = []
    sigs: dict[str, dict] = {}
    body_at = 0
    for m in re.finditer(r"\$(scope|upscope|var|enddefinitions)\b(.*?)\$end", text, re.S):
        kind, rest = m.group(1), m.group(2).split()
        if kind == "scope" and len(rest) >= 2:
            scope.append(rest[1])
        elif kind == "upscope" and scope:
            scope.pop()
        elif kind == "var" and len(rest) >= 4 and rest[0] in ("wire", "reg", "integer", "logic", "bit", "parameter") and len(sigs) < MAX_VCD_SIGNALS:
            sid = rest[2]
            sigs.setdefault(sid, {"id": sid, "name": ".".join(scope + [rest[3] + ("" if len(rest) == 4 or rest[4] == "$end" else rest[4])]), "width": int(rest[1])})
        elif kind == "enddefinitions":
            body_at = m.end()
            break
    changes: dict[str, list] = {k: [] for k in sigs}
    t, n, end = 0, 0, 0
    for ln in text[body_at:].splitlines():
        ln = ln.strip()
        if not ln:
            continue
        c = ln[0]
        if c == "#":
            try:
                t = int(ln[1:])
                end = max(end, t)
            except ValueError:
                pass
        elif c in "01xzXZ" and ln[1:] in changes:
            changes[ln[1:]].append([t, c.lower()])
            n += 1
        elif c in "bB" and " " in ln:
            v, sid = ln[1:].split(None, 1)
            if sid in changes:
                changes[sid].append([t, v.lower()])
                n += 1
        if n > MAX_VCD_CHANGES:
            break
    return {"timescale": (ts.group(1) + (ts.group(2) or "")) if ts else "", "end": end, "truncated": n > MAX_VCD_CHANGES,
            "signals": [s for s in sigs.values()], "changes": changes}


def vcd_data(name: str, pdk: str, rel: str) -> dict:
    allowed = {f["path"] for f in vcd_files(name, pdk)}
    if rel not in allowed:
        raise PermissionError("not allowed")
    p = cv.project_dir(name) / "build" / pdk / rel
    if p.stat().st_size > MAX_VCD_BYTES:
        return {"state": "too-large", "reason": f"the trace is {p.stat().st_size // 1_000_000} MB; over the {MAX_VCD_BYTES // 1_000_000} MB the page can draw"}
    return {"state": "ready", **parse_vcd(p.read_text(errors="replace"))}


# ---------------------------------------------------------------- containers: one render per input

def _docker(argv_tail: list[str], mounts: list[tuple[Path, str, bool]], timeout: int = 900, runner=None):
    cmd = ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}", "-e", "IIC_OSIC_TOOLS_QUIET=1"]
    for host, cont, ro in mounts:
        cmd += ["-v", f"{Path(host).resolve()}:{cont}" + (":ro" if ro else "")]
    return (runner or subprocess.run)([*cmd, "-w", "/out", cv.IMAGE, "--skip", *argv_tail], capture_output=True, text=True, timeout=timeout)


def _once(key: str, work, runner_state=RUNS) -> dict:
    """Run `work()` in a thread unless it already runs; record done or failed with a one-line error."""
    with LOCK:
        if runner_state.get(key, {}).get("status") == "running":
            return {"state": "rendering"}
        runner_state[key] = {"status": "running", "started": time.time()}

    def go():
        try:
            work()
            runner_state[key] = {"status": "done"}
        except Exception as e:  # noqa: BLE001 - a render problem is a state of the page, not a crash
            runner_state[key] = {"status": "failed", "error": f"{type(e).__name__}: {e}"[:300]}

    threading.Thread(target=go, daemon=True).start()
    return {"state": "rendering"}


def _fail_line(p) -> str:
    lines = (p.stderr or p.stdout or "failed").strip().splitlines() or ["failed"]
    return " ".join(x.strip() for x in lines[-3:])[:300]


# ---------------------------------------------------------------- layout: layer-group renders with KLayout

LAYER_GROUPS = {
    "sky130A": [("cells", "Cells and local interconnect", ["64/20", "65/20", "65/44", "66/20", "66/44", "67/20", "67/44"]),
                ("met1", "Metal 1", ["68/20", "68/16"]), ("met2", "Metal 2", ["69/20", "69/16"]), ("met3", "Metal 3", ["70/20", "70/16"]),
                ("met4", "Metal 4", ["71/20", "71/16"]), ("met5", "Metal 5", ["72/20", "72/16"]),
                ("vias", "Vias", ["68/44", "69/44", "70/44", "71/44"])],
    "gf180mcuD": [("cells", "Cells and contacts", ["21/0", "22/0", "30/0", "31/0", "32/0", "33/0"]),
                  ("met1", "Metal 1", ["34/0"]), ("met2", "Metal 2", ["36/0"]), ("met3", "Metal 3", ["42/0"]), ("met4", "Metal 4", ["46/0"]),
                  ("met5", "Metal 5", ["81/0"]), ("vias", "Vias", ["35/0", "38/0", "40/0", "41/0", "82/0"])],
}
RENDER_VERSION = "2"
RENDER_PY = '''import pya, json, os
# klayout -rd gds=... -rd lyp=... -rd outdir=... -rd groups=<json> defines gds, lyp, outdir and groups
lv = pya.LayoutView()
lv.load_layout(gds, True)
lv.load_layer_props(lyp)
ly = lv.active_cellview().layout()
bb = ly.top_cell().dbbox()
lv.max_hier()
for k, v in (("background-color", "#ffffff"), ("grid-visible", "false"), ("grid-show-ruler", "false")):
    try:
        lv.set_config(k, v)
    except Exception:
        pass
pad = max(bb.width(), bb.height()) * 0.02
box = pya.DBox(bb.left - pad, bb.bottom - pad, bb.right + pad, bb.top + pad)
W = 2400
H = max(200, int(round(W * box.height() / box.width())))
if H > 3200:
    H = 3200
    W = int(round(H * box.width() / box.height()))
meta = {"bbox": [bb.left, bb.bottom, bb.right, bb.top], "box": [box.left, box.bottom, box.right, box.top], "width_px": W, "height_px": H, "groups": []}
def show(keys):
    it = lv.begin_layers()
    while not it.at_end():
        p = it.current().dup()
        p.visible = (keys is None) or (p.source.split("@")[0] in keys)
        lv.set_layer_properties(it, p)
        it.next()
todo = [("all", None)] + [(g[0], set(g[2])) for g in json.loads(groups)]
for gid, keys in todo:
    if keys is not None:
        have = set()
        for key in keys:
            l, d = key.split("/")
            idx = ly.find_layer(int(l), int(d))
            if idx is not None and not ly.top_cell().bbox_per_layer(idx).empty():
                have.add(key)
        if not have:
            continue
    show(keys)
    lv.zoom_box(box)
    lv.save_image(os.path.join(outdir, gid + ".png"), W, H)
    meta["groups"].append(gid)
open(os.path.join(outdir, "meta.json"), "w").write(json.dumps(meta))
'''


def _gds(d: Path, pdk: str) -> Path | None:
    g = sorted((d / "build" / pdk / "out").glob("*.gds"))
    return g[0] if g else None


def layout_dir(name: str, pdk: str, gds: Path) -> Path:
    s = gds.stat()
    tag = hashlib.sha256(f"{RENDER_VERSION}:{gds.name}:{s.st_size}:{s.st_mtime_ns}:{pdk}".encode()).hexdigest()[:12]
    return cv.CACHE / "layout" / f"{name}-{pdk}-{tag}"


def layout_view(name: str, pdk: str) -> dict:
    """State of the layout tab: the flow's own image at once, the layer renders when they exist or can be made."""
    d = cv.project_dir(name)
    cv.check_pdk(pdk)
    out = d / "build" / pdk / "out"
    flow = sorted(out.glob("*.png"))
    gds = _gds(d, pdk)
    res: dict = {"gds": gds.name if gds else None, "gds_bytes": gds.stat().st_size if gds else None, "images": [], "meta": None}
    if flow:
        res["images"].append({"id": "flow", "label": "Flow render", "bytes": flow[0].stat().st_size, "scaled": False})
    if not gds:
        res.update(state="ready" if flow else "no-gds", layers="no-gds", reason="" if flow else "the build holds no GDS yet (stage gds has not passed)")
        return res
    ldir = layout_dir(name, pdk, gds)
    meta = ldir / "meta.json"
    key = f"layout/{ldir.name}"
    if meta.is_file():
        m = json.loads(meta.read_text())
        labels = {"all": "All layers", **{g[0]: g[1] for g in LAYER_GROUPS.get(pdk, [])}}
        res["images"] += [{"id": g, "label": labels.get(g, g), "bytes": (ldir / f"{g}.png").stat().st_size, "scaled": True}
                          for g in m["groups"] if (ldir / f"{g}.png").is_file()]
        res.update(state="ready", layers="ready", meta={k: m[k] for k in ("bbox", "box", "width_px", "height_px")})
        return res
    st = RUNS.get(key, {})
    if st.get("status") == "running":
        res.update(state="ready" if flow else "rendering", layers="rendering")
    elif gds.stat().st_size > TOO_LARGE_GDS:
        res.update(state="ready" if flow else "too-large", layers="too-large", reason=f"the GDS is {gds.stat().st_size // 1_000_000} MB; layer renders are limited to {TOO_LARGE_GDS // 1_000_000} MB")
    else:
        dk = cv.docker_state()
        res.update(state="ready" if flow else "not-rendered", layers="not-rendered", can_render=dk["ok"], reason=dk["reason"], error=st.get("error", ""))
    return res


def layout_image(name: str, pdk: str, gid: str) -> Path | None:
    d = cv.project_dir(name)
    cv.check_pdk(pdk)
    if not re.fullmatch(r"[a-z0-9]{1,8}", gid or ""):
        return None
    if gid == "flow":
        f = sorted((d / "build" / pdk / "out").glob("*.png"))
        return f[0] if f else None
    gds = _gds(d, pdk)
    p = layout_dir(name, pdk, gds) / f"{gid}.png" if gds else None
    return p if p and p.is_file() else None


def start_layout_render(name: str, pdk: str, runner=None) -> dict:
    d = cv.project_dir(name)
    cv.check_pdk(pdk)
    gds = _gds(d, pdk)
    if gds is None:
        raise ValueError("no GDS in this build")
    if gds.stat().st_size > TOO_LARGE_GDS:
        raise ValueError("the GDS is too large to render here")
    dk = cv.docker_state()
    if not dk["ok"]:
        raise RuntimeError(dk["reason"])
    ldir = layout_dir(name, pdk, gds)
    if (ldir / "meta.json").is_file():
        return {"state": "ready"}

    def work():
        tmp = ldir.with_name(ldir.name + ".tmp")
        tmp.mkdir(parents=True, exist_ok=True)
        (tmp / "render.py").write_text(RENDER_PY)
        lyp = "/foss/pdks/{0}/libs.tech/klayout/tech/{1}".format(pdk, "sky130A.lyp" if pdk == "sky130A" else "gf180mcu.lyp")
        p = _docker(["klayout", "-b", "-r", "/out/render.py", "-rd", f"gds=/in/{gds.name}", "-rd", f"lyp={lyp}", "-rd", "outdir=/out",
                     "-rd", "groups=" + json.dumps(LAYER_GROUPS.get(pdk, []))], [(gds.parent, "/in", True), (tmp, "/out", False)], 1800, runner)
        if p.returncode != 0 or not (tmp / "meta.json").is_file():
            raise RuntimeError(_fail_line(p))
        (tmp / "render.py").unlink()
        if ldir.exists():
            import shutil
            shutil.rmtree(ldir)
        tmp.rename(ldir)

    return _once(f"layout/{ldir.name}", work)


# ---------------------------------------------------------------- RTL: hierarchy and schematics with Yosys

def _rtl_inputs(project) -> list[str]:
    return list(project.source_files)


def rtl_dir(name: str, project) -> Path:
    h = hashlib.sha256(("rtl2:" + project.top + cv.IMAGE).encode())
    for f in _rtl_inputs(project):
        p = project.dir / f
        h.update(f.encode())
        h.update(p.read_bytes() if p.is_file() else b"")
    return cv.CACHE / "rtl" / f"{name}-{h.hexdigest()[:12]}"


def _rel(f: str) -> str:
    """A source path as Yosys saw it in the container, as the project-relative path of the sources list."""
    return f[len("/project/"):] if f.startswith("/project/") else "../" + f[len("/workspace/"):] if f.startswith("/workspace/") else f


def _display(modname: str) -> tuple[str, bool]:
    m = re.match(r"^\$paramod(?:\$[0-9a-f]+)?\\(.+?)(?:\\.*)?$", modname)
    return (m.group(1), True) if m else (modname.lstrip("\\"), False)


def build_hierarchy(data: dict, top: str) -> dict:
    """Module table of a Yosys JSON: source location, ports, cell counts and the instances of other modules."""
    mods = data["modules"]
    out = {}
    for i, (mn, m) in enumerate(sorted(mods.items(), key=lambda kv: kv[0])):
        src = (m.get("attributes") or {}).get("src", "")
        sm = re.match(r"(.+?):(\d+)\.\d+-(\d+)\.\d+", src.split("|")[0])
        kinds: dict[str, int] = {}
        kids: dict[str, list] = {}
        for cn, c in (m.get("cells") or {}).items():
            if c["type"] in mods:
                kids.setdefault(c["type"], []).append(cn.lstrip("\\"))
            else:
                kinds[c["type"]] = kinds.get(c["type"], 0) + 1
        disp, param = _display(mn)
        ports = m.get("ports") or {}
        out[mn] = {"id": f"m_{i}", "name": disp + (" (parameterised)" if param else ""), "raw": mn, "file": _rel(sm.group(1)) if sm else "",
                   "line0": int(sm.group(2)) if sm else None, "line1": int(sm.group(3)) if sm else None,
                   "cells": sum(kinds.values()) + sum(len(v) for v in kids.values()), "word_cells": sum(kinds.values()),
                   "flipflops": sum(v for k, v in kinds.items() if k.startswith("$dff") or k.startswith("$adff") or k.startswith("$sdff")),
                   "inputs": sum(1 for p in ports.values() if p["direction"] == "input"), "outputs": sum(1 for p in ports.values() if p["direction"] != "input"),
                   "types": dict(sorted(kinds.items(), key=lambda kv: -kv[1])[:8]),
                   "children": [{"module": k, "count": len(v), "instances": v[:6]} for k, v in sorted(kids.items())]}
    return {"top": top, "modules": out}


def rtl_view(name: str) -> dict:
    project, _ = cv.load(name, None)
    if project is None:
        return {"state": "no-project", "reason": "chip.yaml does not load, so the sources are not known"}
    rd = rtl_dir(name, project)
    if (rd / "index.json").is_file():
        return {"state": "ready", **json.loads((rd / "index.json").read_text()), "top_name": project.top}
    st = RUNS.get(f"rtl/{rd.name}", {})
    if st.get("status") == "running":
        return {"state": "rendering"}
    dk = cv.docker_state()
    return {"state": "not-rendered", "can_render": dk["ok"], "reason": dk["reason"], "error": st.get("error", ""), "files": len(project.source_files)}


def rtl_svg(name: str, key: str) -> Path | None:
    project, _ = cv.load(name, None)
    if project is None or not re.fullmatch(r"m_\d{1,4}", key or ""):
        return None
    p = rtl_dir(name, project) / f"{key}.svg"
    return p if p.is_file() else None


def start_rtl(name: str, runner=None) -> dict:
    project, issues = cv.load(name, None)
    if project is None:
        raise ValueError("chip.yaml does not load")
    dk = cv.docker_state()
    if not dk["ok"]:
        raise RuntimeError(dk["reason"])
    rd = rtl_dir(name, project)
    if (rd / "index.json").is_file():
        return {"state": "ready"}
    from icflow.core import paths as ic_paths
    files = [ic_paths.container_path(f) for f in _rtl_inputs(project)]
    external = any(ic_paths.is_external(f) for f in _rtl_inputs(project))
    mounts_in = [(project.dir, "/project", True)] + ([(project.dir.parent, "/workspace", True)] if external else [])

    def yosys(tmp: Path, script: str):
        (tmp / "rtl.ys").write_text(script)
        p = _docker(["yosys", "-q", "-s", "/out/rtl.ys"], mounts_in + [(tmp, "/out", False)], 900, runner)
        if p.returncode != 0:
            raise RuntimeError(_fail_line(p))

    def work():
        tmp = rd.with_name(rd.name + ".tmp")
        tmp.mkdir(parents=True, exist_ok=True)
        # the flow's own include search path: the folders of the sources
        incs = " ".join(sorted({"-I" + os.path.dirname(f) for f in files}))
        head = f"read_verilog -sv {incs} {' '.join(files)}\nhierarchy -check -top {project.top}\nproc\nopt_clean\n"
        yosys(tmp, head + "write_json /out/d.json\n")
        data = json.loads((tmp / "d.json").read_text())
        hier = build_hierarchy(data, project.top)
        for mn, m in hier["modules"].items():
            m["drawn"], m["svg"], m["note"] = "none", None, ""
            if m["cells"] == 0:
                m["note"] = "empty module"
            elif m["word_cells"] + sum(len(c["instances"]) for c in m["children"]) <= RTL_FULL_CELLS or m["cells"] <= RTL_FULL_CELLS:
                m["drawn"] = "full"
            elif m["children"] and sum(c["count"] for c in m["children"]) <= RTL_HIER_MAX:
                m["drawn"] = "hierarchy"
                m["note"] = f"{m['word_cells']} word-level cells: drawn at the hierarchy level (instances and ports), not every gate"
            else:
                m["note"] = f"too large to draw: {m['cells']} cells"
        # names with $ and \ go to Yosys as selections with ? for the backslash: no quoting problem in the script
        shows = ""
        for mn, m in hier["modules"].items():
            sel = mn.replace("\\", "?")
            if m["drawn"] == "full":
                shows += f"show -format svg -viewer none -prefix /out/{m['id']} -notitle {sel}\n"
            elif m["drawn"] == "hierarchy":
                cells = " ".join(f"{sel}/c:{c.lstrip(chr(92))}" for ch in m["children"] for c in _all_instances(data, mn, ch["module"]))
                shows += f"show -format svg -viewer none -prefix /out/{m['id']} -notitle {cells}\n"
        yosys(tmp, head + shows)
        for m in hier["modules"].values():
            if m["drawn"] != "none":
                if (tmp / f"{m['id']}.svg").is_file():
                    m["svg"] = f"{m['id']}.svg"
                else:
                    m["drawn"], m["note"] = "none", m["note"] or "Yosys drew nothing for this module"
        for ext in ("d.json", "rtl.ys"):
            (tmp / ext).unlink(missing_ok=True)
        for f in tmp.glob("*.dot"):
            f.unlink()
        (tmp / "index.json").write_text(json.dumps(hier))
        if rd.exists():
            import shutil
            shutil.rmtree(rd)
        tmp.rename(rd)

    return _once(f"rtl/{rd.name}", work)


def _all_instances(data: dict, mod: str, child: str) -> list[str]:
    return [cn for cn, c in data["modules"][mod]["cells"].items() if c["type"] == child]


# ---------------------------------------------------------------- thermal results (contract of the thermal stage)

def thermal_path(name: str, pdk: str | None) -> Path:
    d = cv.project_dir(name)
    if (d / "chip.yaml").is_file():
        return d / "build" / (cv.check_pdk(pdk) or cv.default_pdk(name)) / "thermal" / "thermal.json"
    return d / "build" / "thermal" / "thermal.json"


def _read_thermal(p: Path) -> dict:
    try:
        data = json.loads(p.read_text())
    except (ValueError, OSError):
        return {"state": "error", "reason": f"{p.name} is not valid JSON"}
    if not isinstance(data, dict) or data.get("schema") != 1:
        return {"state": "error", "reason": f"thermal.json has schema {data.get('schema') if isinstance(data, dict) else '?'}; this page reads schema 1"}
    data["state"] = "ready"
    data["mtime"] = p.stat().st_mtime
    return data


def thermal(name: str, pdk: str | None, case: str | None = None) -> dict:
    """thermal.json of the build. With `case`, the maps of that case (build/thermal/cases/<case>/thermal.json) under the summary
    of the whole study (cases, search, tables, description), so the page can switch case without losing the table of all cases."""
    p = thermal_path(name, pdk)
    if not p.is_file():
        return {"state": "missing", "reason": "no thermal.json in this build; run the thermal analysis"}
    top = _read_thermal(p)
    if top["state"] != "ready" or not case:
        return cv.clean(top)
    known = [c.get("name") for c in top.get("cases") or [] if isinstance(c, dict)]
    if case not in known:
        raise ValueError(f"unknown case '{case}' (cases: {', '.join(map(str, known))})")
    cp = p.parent / "cases" / case / "thermal.json"       # `case` is one of the names of the file itself, never a path
    if cp.parent.resolve().parent != (p.parent / "cases").resolve() or not cp.is_file():
        return cv.clean({**top, "case": case, "case_missing": True})
    one = _read_thermal(cp)
    if one["state"] != "ready":
        return cv.clean(one)
    for k in ("cases", "search", "tables", "description"):
        if k in top:
            one[k] = top[k]
    one["case"] = case
    return cv.clean(one)
