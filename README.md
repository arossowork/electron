# electron

Two autonomous design flows that run inside Claude Code: one for printed circuit boards (`hwflow`), one for digital chips (`icflow`).

- The agent (Claude Code, on your Claude subscription through the `claude` CLI) reads requirements, edits source files, runs the build, reads a short report, and decides the next step.
- The engines do every deterministic step and never call an LLM. They give a PASS or FAIL verdict, and nothing is done until the tool says so.
- `hwflow`: a product conversation to a verified, routed KiCad PCB, with SPICE, Monte Carlo, post-layout extraction and firmware headers.
- `icflow`: RTL to a checked GDSII on two open PDKs (sky130A and gf180mcuD), with every tool in one pinned Docker image.
- Evaluation, session and UI tooling around the agent: simulated product person, deterministic scorer, baselines, local web UI.

How it is built and why: [docs/architecture.md](docs/architecture.md).

## The two flows

| | `hwflow` (PCB) | `icflow` (chip) |
|---|---|---|
| input | a product brief, then `design.yaml` and `requirements.yaml` | `chip.yaml`, `requirements.yaml`, RTL and testbenches |
| stages | `check, sch, sim, layout, post, fab` | `check, sim, formal, fpga, synth, pnr, sta, thermal, spice, signoff, equiv, gds` (`formal`, `fpga`, `thermal`, `spice` and `equiv` only when `chip.yaml` asks) |
| output | KiCad schematic and board, DRC report, Gerbers, BOM, firmware headers | checked GDSII, `manifest.json` with hashes and tool versions, optional Tiny Tapeout submission folder |
| external tools | KiCad, ngspice, KiCadRoutingTools, Freerouting | Yosys, LibreLane, OpenROAD, Icarus Verilog, Verilator, SymbiYosys, Magic, KLayout, Netgen, nextpnr (one Docker image, pinned by digest) |
| agent skill | `/hw-design` with subagents `.claude/agents/hw-*.md` and `fw-firmware.md` | see "Chip-design skill" below |
| reference | [docs/design-yaml.md](docs/design-yaml.md), [docs/layout-flow.md](docs/layout-flow.md), [docs/import-graph.md](docs/import-graph.md) | [docs/chip-yaml.md](docs/chip-yaml.md), [docs/chip-flow.md](docs/chip-flow.md) |
| code | `src/hwflow/` | `chip/src/icflow/` |

### What both flows share

```mermaid
flowchart LR
    S["One YAML source<br/>+ requirements"] --> B["Deterministic stages"]
    B --> V["PASS / FAIL verdict"]
    B --> T["trace: every requirement<br/>verified, failing or unverified"]
    B --> R["REPORT.md<br/>short, for the agent"]
    B --> J["status.json<br/>full data"]
    R --> A["Agent decides:<br/>fix, go back a stage, or ask"]
    A -->|edits sources| S
```

The agent edits sources and notes. It never edits `build/`: the tool regenerates it. A requirement is done only when `trace` shows it verified and `build` gives PASS. A decision that needs the product person (cost against performance, a changed spec) goes to them as a question.

### Web UI, chip side

`uv run python ui/server.py` serves a PCB/Chip switch. The chip side shows the stage pipeline per PDK, the requirement trace, timing paths, the RTL hierarchy and Yosys schematics, a layout viewer with layer groups and maps, waveforms, the thermal result, background jobs, and an `/ic-design` chat. It reads `build/<pdk>/` and never writes into it.

| | |
|---|---|
| ![Overview of a chip project, light theme](docs/screenshots/ic-overview-light.png) | ![Overview, dark theme](docs/screenshots/ic-overview-dark.png) |
| ![The PCB side and the chip side in one UI](docs/screenshots/ic-coherence-pcb-chip.png) | ![Requirements and trace](docs/screenshots/ic-requirements.png) |
| ![Layout viewer](docs/screenshots/ic-layout.png) | ![Placement map](docs/screenshots/ic-placement.png) |
| ![IR drop map](docs/screenshots/ic-ir-drop.png) | ![Timing paths](docs/screenshots/ic-timing.png) |
| ![RTL hierarchy](docs/screenshots/ic-rtl.png) | ![Waveforms](docs/screenshots/ic-waves.png) |
| ![Thermal result](docs/screenshots/ic-thermal.png) | ![Thermal result, die stack](docs/screenshots/ic-thermal-stack.png) |

Also in `docs/screenshots/`: `ic-pcb.png` (PCB side) and `ic-narrow.png` (narrow window).
| | |
|---|---|
| ![Thermal study, power-on transient](docs/screenshots/ic-thermal-transient.png) | ![Thermal study, cases and cooler search](docs/screenshots/ic-thermal-cases.png) |

## Setup

PCB flow, on macOS (`scripts/setup.sh`):

```
scripts/setup.sh
```

The script installs ngspice, OpenJDK, and uv with Homebrew, copies KiCad 10 into `~/Applications` (no `sudo` needed), downloads the Freerouting jar, clones KiCadRoutingTools into `tools/`, and runs the tests. Make sure that `ANTHROPIC_API_KEY` is not set, so that `claude` uses your subscription login. `docs/docker.md` describes an all-in-one Linux image for the PCB flow.

Chip flow (needs Docker; the image is 16.7 GB):

```
docker pull hpretl/iic-osic-tools@sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380
uv run icflow doctor
```

`doctor` prints the exact pull command when the image is missing. The digest is pinned in `chip/src/icflow/settings.py`.

## Quick start

PCB, from the shell (`uv run hwflow --help` lists every command):

```
uv run hwflow check projects/<name>              # static and library checks
uv run hwflow build projects/<name> --until sim  # schematic, ERC, SPICE
uv run hwflow build projects/<name> --auto       # all stages, layout with several attempts
uv run hwflow trace projects/<name>              # requirement verification matrix
uv run hwflow lib show <lib:symbol>              # pin numbers: never guess them
```

Chip (`uv run icflow --help`):

```
uv run icflow check chip/examples/counter8                    # no external tool
uv run icflow build chip/examples/counter8                    # all stages; exit 0 only on PASS
uv run icflow build chip/examples/counter8 --pdk gf180mcuD
uv run icflow build chip/examples/rv32i_core --until sta      # stop after static timing
uv run icflow trace chip/examples/counter8
uv run icflow equiv-selftest chip/examples/uart_tx            # mutants of the netlist must all be rejected
uv run icflow thermal chip/examples/thermal_qfn/study.yaml    # package temperature study, no chip build (the ngspice cross-check needs Docker)
```

A full chip build takes from minutes (`counter8`) to about an hour (`rv32i_core`, see its README). `docs/chip-flow.md` lists the stages and gates.

## Three ways to run it

1. In Claude Code, interactive: open the repository and type `/hw-design new my-product` (PCB). The agent asks you questions with selectable options.
2. In the browser: run `uv run python ui/server.py` and open http://127.0.0.1:8765. You can install it as an app (PWA). Each message starts a `claude -p` session in the background. Questions appear as forms, and the report, the requirements, the conflicts, the PCB, and the 3D view refresh after each step.
3. Unattended: `scripts/hw-run.sh my-product opus`. It loops until the design is done or until the agent needs a product decision.

These three are for the PCB flow, which the skill and scripts support. For the chip flow, see below. A hosted multi-tenant platform (`services/platform`, `web/`, `deploy/`) is a separate component in development: `docs/platform-dev.md`, `docs/platform-k8s.md`.

### Chip-design skill

The chip flow has its own orchestrator skill, `/ic-design` (`.claude/skills/ic-design/SKILL.md`), and six subagents (`.claude/agents/ic-*.md`: requirements, architect, rtl, verify, physical, reviewer). It runs requirements, a contract note with a golden model, RTL and testbenches, formal and mutation testing, timing closure on each PDK, and an independent review. Open the repository in Claude Code and type `/ic-design new my-chip`, or `/ic-design continue chip/examples/uart_tx`. Without the skill, run `icflow` by hand as in "Quick start". The local web UI has chip pages and a chip chat (`ui/chipview.py`). The repository holds the skill's instructions, not a recorded `/ic-design` run; `docs/architecture.md`, section 5.1, describes the stages.

## How the PCB flow works

| stage | who | output |
|---|---|---|
| 1 requirements and conflicts | `hw-requirements` subagent and the product person | `requirements.yaml`, `conflicts.md` |
| 1b HW/SW partition | `hw-partition` | `partition.md`, `interface.yaml` |
| 2 architecture and budgets | `hw-architect` | `architecture.md`, `floorplan:` in `design.yaml` |
| 3 part selection | `hw-parts` (JLCPCB index, datasheets) | `notes/parts.md`, part data in `design.yaml` |
| 4 schematic and SPICE | `hw-circuit` with `hwflow build --until sim` | `design.yaml`, KiCad schematic, ERC, measures, Monte Carlo, derating |
| 5 design review | `hw-reviewer` | findings, fixed in `design.yaml` |
| 6 optimization | `hwflow optimize` | values and part choices against weighted criteria |
| 7 layout | `hw-layout` with placer, KiCadRoutingTools (Freerouting as fallback), KiCad DRC | `.kicad_pcb`, DRC report |
| 8 post-layout and sign-off | `hwflow post`, `trace` | IR drop, decoupling, crosstalk, return path, re-simulation with copper parasitics, `SUMMARY.md`, Gerbers |
| 9 firmware | `fw-firmware` | host-tested modules against the HW/SW contract, beside layout |

After every build, `build/REPORT.md` gives a short verdict, and the agent reads only that file to decide its next fix. When the layout diagnosis says `layout blocked, go back to <stage>`, the loop returns to that stage (parts, circuit or architecture): more layout cycles cannot fix it.

## Results at a glance

Every number below is written in the file named next to it. This repository holds no `build/` folders, so nothing here comes from a build you can open; it comes from READMEs, notes and test code that record the builds.

**Chip examples that pass on both PDKs** (verdict PASS, all requirements verified, DRC, LVS, antenna and XOR all 0). Source: each example's README. Only `rv32i_core` was built with the current flow, which blocks on max-slew and max-capacitance in every corner (0 / 0 violations on both PDKs). The other rows were built with an earlier flow that reported those violations without blocking on them (for example 2559 max-slew violations for `rv32i_pipe` on sky130A), so their PASS is a verdict of that earlier flow.

| example | period of the build | cells after synthesis, sky130A / gf180mcuD | source |
|---|---|---|---|
| `rv32i_core` (multi-cycle RV32I) | 45 ns on both | 4918 / 7948 | `chip/examples/rv32i_core/README.md`, "Results" |
| `rv32i_pipe` (6-stage RV32I) | 32 ns on both | 6449 / 9185 | `chip/examples/rv32i_pipe/README.md`, "Results" |
| `moe_unit` (compute unit) | 62 ns on both | 4789 / 6215 | `docs/moe-tile.md`, 11.1 |
| `moe_ctrl` (control die) | 68 ns on both | 11808 / 18885 | `chip/examples/moe_ctrl/README.md`, "Results" |
| `counter8`, `uart_tx` | 20 ns | not recorded in a README | asserted to build to PASS on both PDKs by `chip/tests/test_icflow_e2e.py` (slow test) |

Not a pass on both: `moe_tile` passes on gf180mcuD (72 ns, 30843 cells) and fails signoff on sky130A with 11 antenna violations (`chip/examples/moe_tile/README.md`, "Results"). The shortest period that closed for `rv32i_core` is 23 ns on sky130A and 45 ns on gf180mcuD; `rv32i_pipe` closes at 15.5 ns on sky130A up to the `sta` stage only (`chip/examples/rv32i_pipe/README.md`, "Clock"). CPI measured on the riscv-tests ISA programs: 2.06 for the core and 1.167 for the pipeline (`chip/examples/rv32i_pipe/README.md`).

**PCB.** The stored baseline run of a thermostat (`evals/baselines/home-thermostat-2026-10-19/metrics.json`): verdict PASS, 21 of 21 requirements verified, SPICE 163/163 before and after layout, 4 layers, BOM 27.94 USD per unit at 10 units, 222.8 M tokens. See `docs/architecture.md`, section 8.1, for the caveat on its DRC result and for a second run that did not finish.

**Verification.**

| item | number | source |
|---|---|---|
| tests collected | 1774 (1658 fast, 116 slow; of these 786 in `chip/tests`, 734 fast) | `uv run pytest --collect-only -q`, and with `-m "not slow"`, in this tree |
| mutations of the MoE blocks, all caught | 128 of 128 (34 unit, 52 tile, 32 control die, 10 system) | `docs/moe-tile.md`, 11.6, from each example README |
| mutants of `rv32i_pipe`, all caught | 21 (a 22nd was judged equivalent) | `chip/examples/rv32i_pipe/README.md`, "Mutation check" |
| netlist mutants rejected by the equivalence check | 12 of 12 on each of 8 netlists | `docs/chip-flow.md`, "The method is only accepted with mutants" |
| riscv-tests programs run on each RV32I core | 40 of `rv32ui` | `chip/examples/rv32i_core/README.md`, "Verification" |

## Testing

There are four layers.

1. Deterministic engine tests, which never call an LLM: `uv run pytest -q -m "not slow"` (fast tier) and `uv run pytest -q` (everything, before a merge). A test that needs KiCad, ngspice, a router or Docker skips when the tool is missing. They include a full build of `examples/sensor_preamp`, which must give zero ERC and DRC errors and full routing, and slow builds of the chip examples on both PDKs. `docs/testing.md` lists every test file and the known gaps.
2. Component benchmarks for the placer and router: `scripts/layout_bench.py`, and a corpus of 15 cut-out boards and 20 open-hardware boards (`docs/testing.md`, "Layout corpus").
3. Agent evaluations: `uv run python evals/harness.py run --models sonnet,opus --trials 3`. Each fixture in `evals/fixtures/` has a brief, a hidden specification that a simulated product person (a separate `claude -p` session) answers from, planted conflicts, and expected requirements. The scorer is deterministic. It rebuilds the agent's design with `hwflow` and scores ERC, DRC, routing, simulation and post-layout pass rates, requirement coverage, planted conflicts that the agent found, area, and cost (100 points).
4. Baseline tracking: `evals/harness.py baseline <run>` saves a baseline, and `evals/harness.py compare <run>` reports IMPROVED, same, or REGRESSION per fixture and model. The tolerance is the larger of 5 points and twice the trial spread. Use `evals/harness.py score <run>` to re-score saved runs after a scorer change, without new agent calls.

## Limits

The SPICE models of the PCB flow are behavioral models with datasheet parameters, unless you add vendor models. Post-layout extraction treats the ground pour as ideal and uses closed-form microstrip formulas, not a field solver. The placer and router make a routable first layout, but they do not replace a review of switching power stages or RF layouts. On a corpus of 20 open-hardware boards, `hwflow` leaves nets open on 9 where a human routed all of them (`docs/testing.md`).

The chip flow covers digital designs with one clock on two open PDKs at 130 nm and 180 nm. No chip was taped out. The Tiny Tapeout profile re-implements part of the precheck, so a pass means the format and that re-implementation, not acceptance by Tiny Tapeout. SPICE simulation of the worst paths is 28 % to 62 % faster than static timing on the four project and PDK pairs measured, because the cell netlists have no internal parasitics; the stage reports the offset and does not replace STA. The RISC-V cores are small and stop on unsupported instructions. The thermal stage is conduction only, its ngspice check solves the same discretised network (it checks the numerics, not the physics), and it was not compared with HotSpot or 3D-ICE. The MoE demonstrator is a tiny model at 14 to 16 MHz; its product study is arithmetic on estimates and states what it does not prove; its package thermal study finds the hottest memory die at 115 C in the nominal case, above the 105 C limit (`docs/moe-product.md`, "Thermal study"). Most chip example builds recorded in the READMEs predate the slew and capacitance gate and are to be rebuilt. `docs/architecture.md`, section 9, lists all limits with their sources.

The agent is not deterministic. The engines are. The repository holds one stored agent run as a baseline and one run that did not finish; it does not hold a statistical result across the evaluation fixtures.

## Where to read next

- [docs/architecture.md](docs/architecture.md): the idea, the system map, the control loop, the engines, the agent layer, verification, case studies, limits.
- PCB: [docs/design-yaml.md](docs/design-yaml.md), [docs/layout-flow.md](docs/layout-flow.md), [docs/hwsw-codesign.md](docs/hwsw-codesign.md), [docs/import-graph.md](docs/import-graph.md).
- Chip: [docs/chip-yaml.md](docs/chip-yaml.md), [docs/chip-flow.md](docs/chip-flow.md), [docs/moe-tile.md](docs/moe-tile.md), [docs/moe-product.md](docs/moe-product.md).
- Agent cost and tests: [docs/token-economy.md](docs/token-economy.md), [docs/testing.md](docs/testing.md), [evals/README.md](evals/README.md).
- Contributors and agents working in the repository: [CLAUDE.md](CLAUDE.md).
