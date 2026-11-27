# Architecture

This document explains how the repository is built and why. It covers two deterministic engines (`hwflow` for printed circuit boards, `icflow` for digital chips), the Claude Code layer that drives them, and the harnesses that test both. Every number cites the file it comes from. Where the repository cannot show a claim, the text says so. Section 9 lists the limits.

Contents: 1 the idea, 2 system map, 3 control loop, 4 the engines, 5 the agent layer, 6 the harnesses, 7 verification, 8 case studies, 9 limits, 10 repository map.

## 1. The idea in one page

The repository separates two jobs.

- **The model proposes and edits sources.** Claude Code reads a short report, decides the next step, and edits plain-text files: `requirements.yaml`, `design.yaml` (boards), `chip.yaml`, RTL and testbenches (chips), and markdown notes.
- **Deterministic tools judge.** `hwflow` and `icflow` run the same tools on the same inputs and produce a verdict. They never call an LLM and (for `icflow`) never use the network (`docs/chip-flow.md`, first paragraph; `CLAUDE.md`).

Three rules follow from that split.

1. **Nothing is done on the model's word.** A requirement is done only when `trace` shows it verified and `build` gives PASS (`CLAUDE.md`, "Rules"; `.claude/skills/hw-design/SKILL.md`). The model cannot edit `build/`: the tool regenerates it.
2. **Numbers have sources.** A number in a design decision comes from a datasheet, a calculation in `notes/`, or a simulation (`CLAUDE.md`). Pin and pad numbers come from library lookups (`hwflow lib show`, `hwflow lib pads`), not from memory.
3. **A decision that belongs to a person goes to that person.** If a fix needs a cost-against-performance choice or a changed specification, the agent writes a question to the product person (`inbox/questions.json`). It does not decide alone (`CLAUDE.md`; SKILL.md, "Talking to the product person").

Why this split. A language model is good at proposing a circuit, a testbench or an RTL fix, and bad at knowing whether the proposal is right. Simulators, DRC engines, static timing and equivalence checkers know whether it is right, and they do so repeatably. Putting the judge outside the model also keeps the model's context small: the agent reads a short `REPORT.md`, not tool logs (section 3).

Both engines share one scheme, written down once so that the rest of this document can refer to it.

| element | `hwflow` (PCB) | `icflow` (chip) |
|---|---|---|
| single source | `design.yaml` + `requirements.yaml` | `chip.yaml` + `requirements.yaml` + RTL |
| deterministic stages | `check, sch, sim, layout, post, fab` | `check, sim, formal, fpga, synth, pnr, sta, thermal, spice, signoff, equiv, gds` |
| requirement traceability | `hwflow trace` | `icflow trace` |
| verdict | PASS or FAIL, exit code 0 or 1 | PASS or FAIL, exit code 0 or 1 |
| short feedback for the agent | `build/REPORT.md` | `build/<pdk>/REPORT.md` |
| full data | `build/status.json` | `build/<pdk>/status.json` |

The two engines are separate packages. They share a convention, not an engine: `icflow` imports one helper from `hwflow` (`hwflow.artifacts.sha256_file`, in `chip/src/icflow/pipeline/status.py` and two other files), and `hwflow` never imports `icflow` (`chip/src/icflow/__init__.py`). The trace row fields and the verdict rule are re-implemented in `icflow` to match (`chip/src/icflow/pipeline/trace.py`, `engine.py`).

## 2. System map

```mermaid
flowchart TB
    PP["Product person<br/>(or simulated one in evals)"]
    subgraph RT["Claude Code runtime"]
        ORCH["Orchestrator session<br/>skill /hw-design"]
        SUB["Specialist subagents<br/>hw-requirements, hw-architect, hw-parts,<br/>hw-circuit, hw-reviewer, hw-layout,<br/>hw-partition, fw-firmware"]
    end
    subgraph HX["Harnesses"]
        HH["hwharness<br/>claude -p sessions, inbox,<br/>approvals, conflicts"]
        EV["evals/<br/>fixtures, scorer, baselines"]
        UI["ui/ local web UI"]
    end
    subgraph HW["hwflow (src/hwflow)"]
        HWS["check, sch, sim, layout, post, fab"]
    end
    subgraph IC["icflow (chip/src/icflow)"]
        ICS["check, sim, formal, fpga, synth, pnr,<br/>sta, thermal, spice, signoff, equiv, gds"]
    end
    subgraph T1["PCB tools"]
        K["KiCad, ngspice,<br/>KiCadRoutingTools, Freerouting"]
    end
    subgraph T2["Pinned Docker image"]
        D["Yosys, LibreLane, OpenROAD,<br/>Icarus, Verilator, SymbiYosys,<br/>Magic, KLayout, Netgen, nextpnr"]
    end
    ART["Artefacts<br/>build/REPORT.md, build/status.json,<br/>Gerbers, .kicad_pcb, GDSII, manifest"]

    PP <-->|questions, answers| HH
    UI --> HH
    EV --> HH
    HH -->|starts| ORCH
    ORCH --> SUB
    ORCH -->|edits sources, runs build| HWS
    SUB -->|edits sources, runs build| HWS
    ORCH -->|edits sources, runs build| ICS
    HWS --> K
    ICS --> D
    HWS --> ART
    ICS --> ART
    ART -->|short report| ORCH
```

What each box is:

- **Product person.** A human, or in evaluations a simulated one (a separate `claude -p` session that answers from a hidden specification; `evals/README.md`).
- **Orchestrator and subagents.** A Claude Code session runs the skill `/hw-design` (`.claude/skills/hw-design/SKILL.md`) and delegates stages to subagents defined in `.claude/agents/*.md`. Section 5 describes them.
- **Harnesses.** `harness/` (package `hwharness`) starts `claude -p` sessions and implements the product-person protocol. `evals/` scores agent runs. `ui/server.py` is a local web UI that starts the same sessions. Section 6 describes them.
- **Engines.** `hwflow` runs on the host with KiCad, ngspice and a router. `icflow` runs every tool inside one Docker image pinned by digest (`chip/src/icflow/settings.py`; `docs/chip-flow.md`, "Install").
- **Artefacts.** Everything under `build/` is generated and is never edited by hand.

A hosted platform (`services/platform`, `web/`, `deploy/`, `docs/platform-k8s.md`, `docs/adr/0001-platform-contracts.md`) runs the same engine and harness behind an API with Temporal workflows. It is outside the scope of this document, which covers the engines, the agent layer and the harnesses that run locally.

## 3. The control loop

```mermaid
flowchart TD
    A["Edit sources<br/>design.yaml / chip.yaml / RTL / notes"] --> B["Run build<br/>(deterministic tools)"]
    B --> C["Read REPORT.md<br/>verdict + failing items"]
    C --> D{"Verdict?"}
    D -->|PASS and trace verified| E["Done"]
    D -->|FAIL, fixable here| A
    D -->|"BLOCKED: go back to stage X"| F["Return to stage X<br/>parts, circuit, architecture"]
    F --> A
    D -->|"needs a product decision"| G["Write inbox/questions.json<br/>end turn, wait"]
    G -->|answers.md| A
    D -->|"3 builds on one failing measure"| H["Re-allocate a derived limit,<br/>change the circuit once,<br/>or ask with the numbers"]
    H --> A
```

### What the agent may and may not edit

| the agent edits | the agent never edits |
|---|---|
| `design.yaml`, `requirements.yaml`, markdown notes (`hwflow`) | anything under `build/` |
| `chip.yaml`, `requirements.yaml`, RTL, testbenches (`icflow`) | a measure limit that fails (it fixes the cause; a wrong limit means a wrong requirement, which the product person decides) |
| firmware under `fw/` and `interface.yaml` (the HW/SW contract) | a requirement's priority, acceptance or number without a recorded product decision |

Sources: `CLAUDE.md`, "Rules"; `.claude/skills/hw-design/SKILL.md`, "Loop discipline". The last rule is enforced by tools, not only by instruction: `hwflow approve --requirements` records the requirements baseline, and from then on `hwflow check` fails on a `must` requirement that changed without a matching inbox question (`harness/src/hwharness/protocol.py`, `_requirements`; `docs/design-yaml.md`, approval).

### Short reports keep the context small

Each build ends with a short `REPORT.md` that contains the verdict and the failing items. `status.json` holds the full data. The skill tells the agent to read only the report and to use `--json` output (`hwflow.summary/1`, `hwflow.trace/1` schemas) when it needs structure. `hwflow build --brief` prints only the report lines that changed since the last build (`docs/token-economy.md`, "hwflow flags"). The effect of the whole context discipline is measured in `docs/token-economy.md` and `docs/backlog-result.md`; section 5 gives the numbers.

### How a blocked stage sends the loop back

Some failures cannot be fixed at the stage where they appear. After a failing layout build, `hwflow` runs a layout diagnosis (`src/hwflow/layout/diagnose.py`, `docs/layout-diagnosis.md`). It attributes every DRC error and unrouted item to the parts it touches, checks whether the same parts fail in at least 75 % of the independent placer seeds, and checks the physics at those parts (escape from a pad row, board fill). If the failure persists across seeds, the verdict is `layout blocked, go back to <stage>`:

- stage 3 (parts) for a package or part choice,
- stage 4 (circuit) for net widths or currents,
- stage 2 (architecture) for board size, layers or part count, which goes to the product person with the numbers.

More layout cycles cannot fix such a failure, and the rule in `CLAUDE.md` says so. `hwflow build --retry-layout` runs a blocked layout again only when the product person overrides the verdict.

The same idea exists before layout. `hwflow floorplan` and `hwflow check` run geometric proofs (`escape`, `barrier`, `cut`, `corridor`, `padiso`) that no placement or router could satisfy; each failure names the stage that fixes it (`docs/layout-diagnosis.md`, "Proofs before and after layout"). In `icflow` the equivalent is the stop at the first stage that is not `pass`, with a message that names what failed and where the log is (`docs/chip-flow.md`, "Stages").

### Bounded effort

The skill sets stage time budgets in minutes (requirements 10, partition 8, architecture 20, parts 30, circuit 40, review 25, optimise 15, floorplan 5, layout 45, sign-off 30, firmware 45 beside layout; `SKILL.md`, "Stage time budgets"), measured by `hwflow time` and `hwflow budget`. The evidence for the numbers is `docs/stage-budget.md`. A budget stops polish only. It never waives a gate. Other caps: at most 3 builds per failing measure, and at most 6 iterations per stage before the agent writes what it tried and asks.

## 4. The deterministic engines

### 4.1 `hwflow`: product conversation to a routed PCB

**Single source.** `projects/<name>/design.yaml` holds parts, nets, SPICE testbenches, board, floorplan, isolation groups and optimisation criteria. `requirements.yaml` holds measurable requirements with priority and acceptance. The reference is `docs/design-yaml.md` (505 lines).

**Stages.** `hwflow build` runs `check, sch, sim, layout, post, fab` (`uv run hwflow build --help`). A stage is skipped when its inputs hash is unchanged; once one stage runs, all later ones run; `--rebuild` forces all (`docs/token-economy.md`, "hwflow flags", item 27).

| stage | what it does | what blocks the verdict |
|---|---|---|
| `check` | static checks of netlist, libraries, limits, budgets, feasibility proofs, approval baseline | errors (for example pin or pad mismatch, abs-max exceeded, failed proof) |
| `sch` | writes the KiCad schematic, runs ERC | ERC errors |
| `sim` | SPICE (ngspice): testbench measures tagged with requirements, Monte Carlo, temperature extremes, derating | a failing measure; Monte Carlo yield below the requirement |
| `layout` | placement, routing, repair, KiCad DRC, layout diagnosis | DRC errors, unrouted nets, placement violations, isolation and creepage rules |
| `post` | extraction from the routed board (IR drop, decoupling distance, crosstalk, return path), then SPICE again with copper parasitics | a measure that passes before layout and fails after |
| `fab` | fabrication files: Gerbers, BOM and component position files (`build/fab/positions.csv`, `cpl.csv`, JLCPCB columns) | missing outputs |

`hwflow optimize` searches values and part choices against weighted criteria, `hwflow fw` generates firmware headers from `design.yaml` and the HW/SW contract `interface.yaml` (it must report 0 errors; `docs/hwsw-codesign.md`). The stage names are from the `--until` choices of `hwflow build`; the table's right column summarises `docs/design-yaml.md`, `docs/layout-flow.md` and `docs/token-economy.md`.

**The layout flow.** One flow, described stage by stage in `docs/layout-flow.md` (646 lines): a macro stage, analytic global placement with RUDY congestion feedback, legalisation, local moves, a short anneal, pin access, routing with KiCadRoutingTools (Freerouting as fallback) and a repair loop. A placement legality gate and a routability prediction stop hopeless attempts before routing. `layout --auto` runs several seeded attempts, keeps the best, and stops early when the first attempt is structurally far from routable.

**Traceability.** `hwflow trace` lists every requirement as verified, failing or unverified. A measure carries a `req:` tag; layout checks and firmware host tests can also prove a requirement. Simulation or a plan never promotes a requirement to verified (`tests/test_trace.py`). Requirements that no tool can prove (a hipot test, a certificate) carry manual evidence records (`hwflow evidence`) that bind the design hash, so any later edit makes them stale (`SKILL.md`, "Sign-off").

**Reproducibility.** A stage cache keys on parsed content (`design.yaml` without comments and whitespace; requirements without prose fields) and the engine code. The layout cache includes the router environment and the router driver code, after an incident where a stale cache hid a fix (`docs/replay-v3-result.md`). A cold build and a cached build give equal results (`tests/test_cold_equals_cached.py`). Router versions and Freerouting are pinned in the Docker image (`docs/docker.md`).

**Packages and import rules.** `docs/import-graph.md` is the contract; `uv run lint-imports` enforces it and runs in CI.

```mermaid
flowchart TB
    P["pipeline<br/>stages, cache, runner, status, report, trace"]
    V["verify<br/>postlayout, em, checks, blocks"]
    L["layout<br/>diagnose > checks, feasibility > route > place > board"]
    S["sim<br/>spice, simrobust, optimize, budgets"]
    H["schematic<br/>KiCad schematic writer"]
    C["core<br/>design, units, libs, parts, floorplan, geometry"]
    F["fw<br/>HW/SW contract to headers"]
    P --> V --> L --> S
    L --> H
    S --> C
    H --> C
    F --> C
```

The rules (`docs/import-graph.md`, "Contracts"): layers are `pipeline > verify > layout > sim | schematic > core`; `sim` and `schematic` do not import each other; `fw` imports only `core`; nothing imports `cli`; `hwflow` never imports `hwharness`, `hwplatform`, `ui` or `evals`; and the contract modules the platform uses (`artifacts`, `ids`, `runs`) are stdlib-only. The document records that there are no `ignore_imports`: a layer violation is fixed by moving shared code down. The agent harness reaches into the engine only through hooks registered via `hwflow.pipeline.hooks` (`CLAUDE.md`, "Layout").

### 4.2 `icflow`: RTL to checked GDSII on open PDKs

**Single source.** `chip.yaml` (clock, die, PDK, tests, limits, optional stages, target profile) next to `requirements.yaml`, RTL and testbenches. The reference is `docs/chip-yaml.md` (244 lines); the flow is `docs/chip-flow.md` (419 lines).

**Tools and reproducibility.** Every tool runs in one Docker image pinned by digest (`hpretl/iic-osic-tools@sha256:bc8a36ad...`, in `chip/src/icflow/settings.py`; the full digest is in `docs/chip-flow.md`, "Install"). It holds Yosys 0.71, LibreLane v3.1.0.dev6, Icarus Verilog 14, Verilator 5.054, OpenROAD, Magic, Netgen, KLayout 0.30.14, SymbiYosys, nextpnr and the PDKs `sky130A` and `gf180mcuD`. A build mounts the project read-only and writes only under `build/<pdk>/`. `out/manifest.json` records the sha256 of the GDSII, the PDK, the cell library, the image digest, the tool versions and the project hash (`docs/chip-flow.md`, "Outputs").

```mermaid
flowchart LR
    check --> sim --> formal --> fpga --> synth --> pnr --> sta --> thermal --> spice --> signoff --> equiv --> gds
```

`formal`, `fpga`, `thermal`, `spice` and `equiv` are optional and run only when `chip.yaml` asks for them. The run stops at the first stage that is not `pass`. A stage ends in `pass`, `fail` (the tool ran and the design violates something) or `error` (the tool crashed, timed out or left an output out), and the two are kept apart.

| stage | what runs | what blocks the verdict |
|---|---|---|
| `check` | schema, files, one clock, links to requirements, profile rules | any error |
| `sim` | RTL tests in Icarus Verilog or Verilator | a test that does not print `PASS`, or prints `FAIL` |
| `formal` | SymbiYosys on the RTL (`prove`, `bmc`, `cover`) | a failed task; an induction that did not converge is `unverified`, never a proof |
| `fpga` | Yosys + nextpnr-ecp5 + ecppack | does not fit, does not route, misses the clock target |
| `synth` | lint, Yosys synthesis through LibreLane, netlist checks | checker failures |
| `pnr` | floorplan, placement, clock tree, routing, parasitic extraction | power grid violation; flow failure |
| `sta` | OpenSTA in every corner of the PDK after extraction | negative setup or hold slack, max-slew or max-capacitance violations in any corner, IR drop above the limit (default 5 %) |
| `thermal` | die and package temperature from the `sta` power: own finite-volume conduction solver, cross-checked against the same network in ngspice | hottest cell above `max_junction_c` (default 105 C) or above the hottest timing-corner temperature; the two methods differ by more than 0.5 % of the rise; cross-check not run |
| `spice` | worst STA paths simulated in ngspice with the PDK models | the configured limit on the SPICE-versus-STA error |
| `signoff` | GDS stream-out, XOR, DRC (Magic and KLayout), LVS, antenna, then gate-level tests, including timing simulation with the post-extraction SDF | any DRC, LVS, XOR or antenna violation; a gate-level test that fails |
| `equiv` | RTL = synthesised netlist = final netlist, by two independent methods | `failed` or `unverified` |
| `gds` | copy of the GDS, render, manifest | missing or empty GDS |

The gates are listed in `docs/chip-flow.md`, "What blocks the verdict". Three design choices deserve a note.

- **Blocking in every corner.** The nine corners of the PDK are analysed, and the gates use the worst of the tool's aggregate and of the per-corner table, so a tool that under-reports an aggregate cannot hide a corner. LibreLane's own checkers did not stop the flow for slew and capacitance by default (their corner lists default to a wildcard that matches nothing); `icflow` sets them to `*` and also gates after `sta` (`docs/chip-flow.md`, "Why LibreLane's own checkers did not stop the flow").
- **Timing simulation reads the SDF itself.** Icarus Verilog does not match the `TIMINGCHECK` entries of the SDF and skips the `$setuphold` of the sky130 flop models. `icflow` reads the setup, hold, width and period checks from the SDF and writes its own checker modules, so a violation fails the test (`docs/chip-flow.md`, "Timing simulation").
- **Proofs are not accepted without mutants.** The equivalence check is only accepted because `icflow equiv-selftest` makes mutants of a true netlist (inverted, stuck, swapped) and fails unless every one is rejected. Method A alone gave a false PASS on a mutant, which is why the check chains a second method, a cut miter (`docs/chip-flow.md`, "Optional stage: equivalence check").

**Thermal analysis.** A project with a `thermal:` key gets a stage after `sta`. The standalone command `icflow thermal <study.yaml>` solves a package with no chip (a stack of dies, a lid, a heat sink); `icflow thermal <project>` reruns only this stage on an existing build (`uv run icflow thermal --help`). Two methods compute the temperature: a finite-volume solver for 3D heat conduction (`chip/src/icflow/thermal/solver.py`, checked in the fast tier against closed-form cases: a 1D slab, series resistance, an RC step response, energy balance to 1e-6, grid refinement), and the same discretised network assembled by separate code and solved in ngspice. The stage fails when the two disagree beyond 0.5 % of the rise, and an unrun cross-check is `unverified`, not a pass (`docs/chip-flow.md`, "Optional stage: thermal analysis"). Its limits are in section 9. Examples: `chip/examples/thermal_qfn/study.yaml` and `chip/examples/moe_product/thermal.yaml`; on `uart_tx` and `rv32i_pipe` the rise is 0.08 K and 0.85 K because the designs dissipate 0.17 mW and 11.5 mW (`docs/chip-flow.md`, "Measured on the examples").

**Target profile.** A profile is data plus hooks (`icflow.core.profiles.Profile`). The core flow has no Tiny Tapeout special case. The `tinytapeout` profile re-implements the port contract and the `pin-check`, `power-pin-check`, `forbidden-layers`, `top-cell-name` and `cell-name-chars` checks of the Tiny Tapeout precheck, and writes a submission-shaped folder. Its doc states what a pass means: the project meets the format and icflow's re-implementation, not "accepted by Tiny Tapeout" (`docs/chip-flow.md`, "Target profile tinytapeout").

**Carried stages.** `icflow build --until <stage>` keeps the results of later stages from the previous build only when the project hash is equal and every stage that ran again has the same status and metrics. Those stages are marked `carried: true` and the report says so; otherwise the later stages show as not run and the verdict is FAIL (`docs/chip-flow.md`, "`--until` and the previous build").

**Packages.** `icflow` has four layers from the top: `cli`, `pipeline`, `tools`, `core` (`chip/src/icflow/__init__.py`). Wrappers for each external tool are in `tools/` (`librelane.py`, `sby.py`, `equiv.py`, `sdf.py`, `spicepath.py`, `irdrop.py`, ...), stage logic is in `pipeline/stages/`, and the data table of per-PDK repair settings, with the measurement behind each number in a comment, is `settings.PDKS`. Unlike `hwflow`, this layering is stated in the module docstring; this document found no import-linter contract for `icflow` in `pyproject.toml`.

## 5. The agent layer

### 5.1 Skills and subagents

`/hw-design` (`.claude/skills/hw-design/SKILL.md`, 153 lines) is the orchestrator for the PCB flow. It runs this chain: requirements (1), HW/SW partition (1b), architecture (2), parts (3), circuit (4), review (5), optimise (6), floorplan (6b), layout (7) and firmware (9) in parallel, sign-off (8). It records `stage:` and `status:` in `projects/<name>/state.md` at every transition, so a session that resumes knows where it stopped.

The specialist subagents are `.claude/agents/*.md`. Model, effort and turn limit are in each file's header.

| subagent | role | model / effort | max turns |
|---|---|---|---|
| `hw-requirements` | interviews the product person, writes measurable requirements, finds conflicts with numbers | opus / medium | 30 |
| `hw-partition` | decides hardware or firmware per function, writes `interface.yaml` | sonnet / medium | 40 |
| `hw-architect` | block diagram, power tree, budgets with arithmetic, `floorplan:` | opus / medium | 60 |
| `hw-parts` | in-stock parts with KiCad symbol and footprint, datasheet notes | sonnet / medium | 220 |
| `hw-circuit` | captures the schematic, writes SPICE testbenches tied to requirements, iterates builds | opus / medium | 200 |
| `hw-reviewer` | independent adversarial review of the design against datasheets (read-only) | opus / high | 70 |
| `hw-layout` | runs `build --until layout --auto`, fixes layout and post-layout issues | sonnet / medium | 80 |
| `fw-firmware` | firmware modules and host tests against the contract and the as-built design | sonnet / medium | 80 |

Why these tiers. `docs/token-economy.md`, section 2, records the reason per agent: parts search and layout knob-turning are many tool calls with little reasoning and their results are checked by deterministic tools, so they run on the cheaper model. Requirements, architecture and circuit are judgement-heavy with short contexts or the hardest reasoning, so they run on Opus. The reviewer has the highest value per token and runs at `high` effort.

The chip flow has its own orchestrator skill and subagents.

`/ic-design` (`.claude/skills/ic-design/SKILL.md`, 213 lines) is the orchestrator for the chip flow, with arguments `new <name>`, `continue <project>` and `close <project>` (the physical stage only). It runs seven stages, each judged by `icflow` or by a test, and keeps `stage:` and `status:` in `state.md` as `/hw-design` does.

| # | stage | subagent | model / effort | max turns | judged by |
|---|---|---|---|---|---|
| 1 | requirements, with a verification method each | `ic-requirements` | opus / medium | 30 | `icflow check` |
| 2 | contract note and bit-exact golden model | `ic-architect` | opus / medium | 60 | `icflow check`; the model's own tests |
| 3 | RTL and self-checking testbenches | `ic-rtl` | opus / medium | 200 | `icflow build --until sim` |
| 4 | verification depth: formal, equivalence, mutation testing | `ic-verify` | sonnet / medium | 120 | `--until formal`, the mutation script, `icflow trace` |
| 5 | physical: timing closure and sign-off on each target PDK | `ic-physical` | sonnet / medium | 120 | `icflow build --pdk <p>`, `equiv-selftest` |
| 6 | independent review | `ic-reviewer` | opus / high | 70 | reads everything; runs `check` and `trace` |
| 7 | report and trace | the lead | | | `icflow trace`, `icflow report` |

The skill states these rules for the chip flow, which mirror the PCB rules.

- A requirement is done only when `icflow trace` shows it verified and `icflow build` gives PASS on every target PDK; `--until` before `gds` is never a PASS.
- The agent never weakens a check to pass: no wider `limits` bound, no `prove` task turned into `bmc`, no removed test or mutation, no relaxed acceptance text.
- Product questions are explicit: the target clock against area, the PDK, the die size, a relaxed or dropped requirement, a bounded proof where a full proof was asked.
- Stage 5 has a table of failing metrics, what to change first (RTL on the critical path before the period), and what never to do. The loop caps at 3 full builds on the same failing metric and 6 iterations in the stage.
- Cost rules separate free runs (`check`, `--until sim`, `--until formal`, mutation runs on one block, `--until synth`) from full place-and-route (30 to 70 minutes for the tile example), and say to run the second PDK only after the first passes.

The skill also records gaps against the PCB flow: `icflow` has no approval guard like `hwflow approve` (a changed `acceptance` is not detected, so the agent keeps the rule itself and logs every requirement change in `state.md`), no `hwflow budget` equivalent for stage time, and no `--detach` for long builds. The repository holds the instructions of this skill, not a recorded `/ic-design` run, so nothing in this section is a measured result.

The local web UI has a chip side next to the PCB side, with a PCB/Chip switch (`ui/chipview.py`, `ui/chipviews.py`, `ui/static/chip.js`, `ui/static/chipviews.js`, routes under `/api/chip/` in `ui/server.py`). It reads what `icflow` wrote under `build/<pdk>/` and never writes into `build/`. Views, from the file headers and the code: the stage pipeline per PDK, requirement trace, timing paths, RTL hierarchy and Yosys schematics, a layout viewer with layer groups and maps (placement, IR drop), waveforms from VCD files, the thermal result, background jobs, and a chat that starts `claude -p` with `/ic-design`. Renders run in the pinned container and are cached under `ui/.cache`. Screenshots are in `docs/screenshots/ic-*.png` and linked from `README.md`. The UI has no browser test (`docs/testing.md`, "Known gaps").

### 5.2 Keeping context small and cost bounded

`docs/token-economy.md` measures where the tokens go in a headless run. The main finding: a resumed session resends the conversation on every request, so cost is turns times context, and almost all of it is cache reads (97.7 % of 222.8 M tokens in the baseline run, `evals/baselines/home-thermostat-2026-10-19/metrics.json`). The measures taken:

- **Lean session flags.** `hwharness.agent.designer_args()` starts `claude -p` with `--setting-sources project,local --strict-mcp-config` and an explicit tool list. This cut the fixed prefix from 18.5k to 9.3k tokens on every request (`docs/token-economy.md`, section 1, measured with `/context`).
- **Auto-compact window of 400k** instead of 1M, so a long resume chain stays bounded.
- **Reports instead of logs.** Short `REPORT.md`, `build --brief`, JSON summaries, and a rule not to re-read the report a build already printed.
- **Datasheet notes.** The agent fetches a datasheet once and writes the facts to `notes/datasheets/<mpn>.md`; later stages and the reviewer read the note.
- **Cheaper models for mechanical work**, as in the table above.
- **Measurement.** The harness records tokens by model and by agent per trial (`tokens`, `tokens_by_model` in `meta.json` and `score.json`), and `scripts/usage_tally.py` reports them.

Measured effect on one design, with the caveat that both runs are single trials of a non-deterministic agent: the baseline run used 222.8 M tokens; the later `home-thermostat-3` run, on a harder product with the backlog changes applied, used 80.5 M tokens (`docs/replay-v3-result.md`, "Cost and time"). That run did not finish (section 8), so the two numbers are not a like-for-like comparison.

### 5.3 Parallel work and independent review

- **Parallel agents.** Parts selection runs one `hw-parts` agent per block group in a single message. Layout and firmware run in parallel after the contract and pinout freeze (`SKILL.md`, stages 3 and 9). One writer owns each file: while a subagent owns `design.yaml`, the lead sends it changes instead of editing.
- **Worktrees.** Development of the repository itself uses git worktrees, one per task (`scripts/new-worktree.sh`; the `ic-main` branch of this tree is one). Long layout runs in earlier work ran in separate worktrees, with the timing sources named in `docs/stage-budget.md`.
- **Independent review.** `hw-reviewer` is read-only and adversarial. It runs in several modes: parts (datasheets, models, BOM), the stage-5 review of the captured design (a delta since the parts review plus layout-relevant items), delta mode after a late change, and sign-off (a delta of what changed plus as-built layout items). Reviews run alone in their message so that the findings are not left idle behind a long agent (`SKILL.md`, "Loop discipline"). The sign-off gate requires zero `must` findings after the delta review of fixes.

## 6. The harnesses

### 6.1 Session harness and the product-person protocol

`harness/src/hwharness/` (about 800 lines) holds:

- `agent.py`: starts `claude -p` sessions with the flags above, resumes a session by id, and logs per-turn token use.
- `protocol.py`: the product-person protocol. `hwflow approve` records layers, board size and BOM cost in `build/approved.json`; `hwflow check` then fails a change of layers, a size change above `approval.size_mm` (default 0.5 mm) or a cost rise above `approval.cost_pct` (default 5 %) unless `conflicts.md` or an inbox question records it. It also keeps the requirements baseline and checks that a changed `must` requirement cites an answered question.
- `hooks.py`: registers into the engine through `hwflow.pipeline.hooks`. The engine does not import the harness (contract 1 in `docs/import-graph.md`; `tests/test_hooks.py` checks that the engine runs without `hwharness`).

The inbox protocol, from the skill: in headless mode the agent writes `inbox/questions.json` with options and a recommended option first, sets `state.md` to `waiting-for-answers`, and ends its turn. Answers arrive in `inbox/answers.md`. Every answer is written into `requirements.yaml` with its source (`source: "PM round 2, q3"`). A decision only the product person can take is a question, not a block: `blocked` is for a failed gate that no answer fixes.

Three callers use the same session code: `evals/harness.py`, `ui/server.py` and `scripts/hw-run.sh` (`docs/token-economy.md`, intro).

### 6.2 Evaluation harness

`evals/` measures the agent, which is not deterministic, with a scorer that is. `evals/README.md` is the reference.

```mermaid
flowchart LR
    FX["fixture<br/>brief + hidden spec +<br/>planted conflicts + limits"] --> RUN["harness.py run<br/>claude -p sessions"]
    PM["simulated product person<br/>answers from the hidden spec"] <--> RUN
    RUN --> OUT["agent's project folder"]
    OUT --> SC["harness.py score<br/>rebuilds with hwflow,<br/>no LLM, no agent build"]
    SC --> CARD["100-point card"]
    CARD --> CMP["harness.py compare<br/>vs baseline, tolerance"]
```

- **Fixtures** (`evals/fixtures/`: `battery_logger.yaml`, `led_driver.yaml`, `usb_preamp.yaml`). Each has a brief the agent sees, a `hidden_spec` only the simulated product person knows, `planted_conflicts` with keyword groups, `expected_requirements`, and area and cost limits. `mode: from_requirements` skips the interview.
- **Simulated product person.** A separate `claude -p` session (default model sonnet, `--effort low`) that answers only from the hidden spec and keeps every number as a hard limit unless a preference rule allows relaxing it.
- **Scorer.** `harness.py score` rebuilds each design with `hwflow` from a clean state; it never uses the agent's own build and never asks an LLM. The card has 100 points: design exists 5, ERC clean 10, DRC clean 10, routed 10, SPICE pass share 15, post-layout pass share 10, requirement coverage 10, requirements verified 10, planted conflicts found 15, area and cost 2.5 each (`evals/README.md`, "Score").
- **Baselines and regression.** `harness.py baseline <run>` saves a baseline; `compare` reports IMPROVED, same or REGRESSION per fixture and model with a tolerance of the larger of 5 points and twice the trial spread. `score` can re-score saved runs after a scorer change without new agent calls. The stored baseline is `evals/baselines/home-thermostat-2026-10-19/` (project, final report, `metrics.json`, per-turn usage).
- **Parity.** `harness/tests/test_evals_cards.py` checks that the local scorer and the platform scorer give identical cards on the stored baseline.

The repository does not contain a committed eval run with scores across the three fixtures. The baseline folder holds one design run; running the evaluation needs a Claude subscription and was not repeated for this document.

### 6.3 Component-level benchmarks

Changes to the placer or router are measured on components, not by re-running a whole agent (the layout bench in `scripts/layout_bench.py`, with recorded results `docs/layout-bench-baseline.json` and `docs/layout-bench-0abe26c.json`; `docs/layout-perf-result.md`). A layout corpus holds 15 small projects cut from real placed boards (`hwflow cutout`) and 20 open-hardware boards imported from KiCad with licences recorded in `tests/fixtures/layout_corpus/NOTICE`. Each case records the outcome measured on main in `expected.yaml`, and the slow tier fails when a case is worse than recorded (`docs/testing.md`, "Layout corpus"). The corpus is honest about weak spots: on the open-hardware set `hwflow` leaves nets open on 9 of 20 boards where the human routed all of them (`docs/testing.md`, "Open-hardware boards").

### 6.4 Test tiers

Numbers from `uv run pytest --collect-only -q` in this tree (`pyproject.toml` sets `testpaths = ["tests", "harness/tests", "chip/tests"]`):

| tier | command | tests | needs |
|---|---|---|---|
| fast | `uv run pytest -q -m "not slow"` | 1658 (734 in `chip/tests`) | nothing external; tests that need KiCad, ngspice, a router, or Docker skip when the tool is absent |
| slow | `uv run pytest -q -m slow` | 116 (52 in `chip/tests`) | real builds: KiCad, ngspice, router, and for `chip/tests` Docker with the pinned image |
| full | `uv run pytest -q` | 1774 (786 in `chip/tests`) | all of the above; run before a merge |

`docs/testing.md` records the timing of the engine tiers (fast about 7 minutes, slow about 50 minutes, measured when the file was written with 518 and 37 tests, so its counts are older than the collected counts above). The hosted platform has its own suite in `services/platform/tests` (`docs/testing.md`, "Platform service") that the root command does not run.

CI (`.github/workflows/ci.yml`) runs `ruff`, `lint-imports` and the fast tier, with KiCad 10 and ngspice installed. The router and Freerouting are not on the runner, so router tests skip there; `docs/testing.md`, "Known gaps", lists this and other gaps (only one real design is built end to end by the suite; the web UI has server-logic tests only).

## 7. Verification philosophy

Each practice below has a concrete instance in the repository.

**Contract first.** A note fixes the interfaces and the numeric formats before any RTL or firmware exists, and the hardware, the firmware and the golden model all follow it bit for bit. Example: `docs/moe-tile.md` is "the contract for the demonstrator" with sections marked **fixed** or **to be recorded**; the control die's port list is written in one place (section 9 of that note) and a test checks the RTL ports against it (`chip/tests/test_moe_ctrl_example.py`, "port list of the note"). The same pattern holds for the HW/SW boundary in boards (`interface.yaml`, checked by `hwflow fw`).

**Golden models, bit-exact with the RTL.** `chip/examples/moe_tile/model/` is a Python model of the tiny mixture-of-experts network, with its cache simulator. The benches compare the RTL and the routed netlist against tapes generated from it. A fast test regenerates the tapes and compares (`chip/tests/test_moe_tile_example.py`). For the RISC-V pipeline, a behavioural reference model of RV32I, written from the ISA, checks every retirement through an RVFI trace port at RTL level (`chip/examples/rv32i_pipe/README.md`, "Verification").

**Requirement trace.** `trace` lists each requirement as verified, failing or unverified, and PASS needs every `must` verified. A formal property that is only bounded is never reported as proved (`docs/chip-flow.md`, "Optional stage: formal properties").

**Mutation testing of the tests.** A bench that passes proves little unless it fails on a broken design. The MoE examples carry mutation lists, and a generic script (`chip/examples/moe_tile/mutate.py`) applies one deliberate bug to a copy and runs the tests until one fails. Counts from `docs/moe-tile.md`, section 11.6, which cites each example's README:

| block | mutations | caught | list |
|---|---|---|---|
| compute unit `moe_unit` | 34 | 34 | `chip/examples/moe_unit/mutations.json` |
| tile `moe_tile` | 52 | 52 | `chip/examples/moe_tile/mutations.json` |
| control die `moe_ctrl` | 32 | 32 | `chip/examples/moe_ctrl/mutations.json` |
| control die, system bugs | 10 | 10 | `chip/examples/moe_ctrl/system_mutations.json` |
| total | 128 | 128 | |

Plus 21 mutants of `rv32i_pipe`, all caught, with one further mutant that survived and was judged equivalent by reading the RTL (`chip/examples/rv32i_pipe/README.md`, "Mutation check"). The counts are the authors' records; the result files are not committed (the note says so for the tile). The lists themselves are, so a reader can rerun them.

The mutation work found real gaps in the benches. Examples recorded in the notes: the first tile list had one escape (`sh2_read_from_slot_0`) because the model's experts have the same shift in almost every record, so the wrong slot gave the right answer; the fix was directed images with different shifts per record (`chip/examples/moe_tile/README.md`, "Mutation testing"). Three of ten system bugs of the control die are missed by the die's own 21 benches and caught only by the system bench with real tiles (`docs/moe-tile.md`, 11.6). Four of the new tile mutations are caught only by the mixed-precision or the image-switching tapes.

**Two PDKs as a genericity check.** The same project builds on `sky130A` (130 nm) and `gf180mcuD` (180 nm). The repair settings found on one design were checked on four others (`docs/chip-flow.md`, "Limits of this version"), and the end-to-end tests parametrise over both PDKs (`chip/tests/test_icflow_e2e.py`). Several flow defects only appeared on one PDK: the unreset address counter of `moe_unit` made the first reply byte unknown only on the `gf180mcuD` netlist (`docs/moe-tile.md`, 11.8), and OpenROAD aborts on `gf180mcuD` with the Tiny Tapeout profile when the wire capacitance is raised (`docs/chip-flow.md`, "Tiny Tapeout on gf180mcuD").

**Examples of the flow catching real problems.** The notes record these; each file is named.

| what was caught | by what | where recorded |
|---|---|---|
| 2659 max-slew and 3 max-cap violations on `rv32i_core` (`sky130A`), invisible to the first flow because the checkers matched no corner | gating on every corner after extraction; repair settings tied to the slow corner | `docs/chip-flow.md`, "Why max-slew and max-cap violations appeared" |
| a hand estimate contradicted: the package study of the product note gives 115 C for the hottest memory die at nominal power with the 0.37 K/W cooler of the note, above the 105 C limit; the note had used a 15 K placeholder for the rise inside the stack, the model gives about 25 K | the thermal solver on `chip/examples/moe_product/thermal.yaml` | `docs/moe-product.md`, "Thermal study" |
| a false PASS of the equivalence check on a mutant with a gate output stuck at 1 | the mutant self-test; a second method (cut miter) added | `docs/chip-flow.md`, "Why two methods" |
| a start-up fault visible only on the `gf180mcuD` gate-level netlist (an unreset address counter) | the tile's gate-level test | `docs/moe-tile.md`, 11.8; `chip/examples/moe_tile/README.md`, "Gate level and unknowns" |
| the tile fails signoff on `sky130A`: 11 nets with antenna violations after detailed routing | signoff antenna check | `chip/examples/moe_tile/README.md`, "Results" |
| SPICE is 28 % to 62 % faster than STA on the same paths on all four project and PDK pairs, with a systematic cause | the SPICE-versus-STA stage | `docs/chip-flow.md`, "Optional stage: SPICE against STA" |
| the DRC verdict "0 errors" of the first thermostat baseline depended on whether `fp-lib-table` sat next to the board; KiCad reported two keep-out errors (BT1 and U2) when it did not | an independent keep-out check in `hwflow` | `docs/layout-perf-result.md`, "Finding: the baseline's DRC verdict depends on `fp-lib-table`" |
| a stale route cache that hid a router fix | the cache key now includes the router environment and driver code | `docs/replay-v3-result.md`, "What the run found and fixed in hwflow" |
| a first formal task at shallow depth cannot see a fault 40 cycles into a frame | `prove` that fails induction is `unverified`, and a deeper `bmc` task finds it | `docs/chip-flow.md`, "The properties of the examples" |

## 8. Case studies

### 8.1 A PCB: the thermostat baseline run

The stored baseline is one complete `/hw-design` run through the web UI: Opus orchestrator, subagents on the tiers above, six product-person rounds, 2026-10-19/20 (`evals/baselines/home-thermostat-2026-10-19/README.md`, `metrics.json`).

| measure | value | source |
|---|---|---|
| verdict | PASS, 21 of 21 requirements verified | `metrics.json`, `outcome` |
| SPICE | 163/163 measures, before and after layout | same |
| Monte Carlo | 100 runs, 99 to 100 % yield | same |
| layout | 0 DRC errors, 0 unrouted, 4 layers, two 62 x 40 mm boards on a 130 x 40 mm panel | README; `metrics.json` |
| BOM | 27.94 USD per unit at 10 units | `metrics.json` |
| tokens | 222.8 M, 97.7 % cache reads (Opus 104.8 M, Sonnet 118.0 M) | `metrics.json`, README |
| wall time | first to last message 10.4 h, including pauses; sum of agent turns 6.3 h | README |

Two caveats the repository itself records. First, the "0 DRC errors" came partly from a tool behaviour: the keep-out areas that BT1 and U2 sit inside were not reported when `fp-lib-table` was next to the board; checked alone, KiCad 10.0.7 reports `items_not_allowed` for both (`docs/layout-perf-result.md`, "Finding"). The baseline folder was not edited. Second, the baseline ran with code that changed during the run (`evals/baselines/home-thermostat-2026-10-19/README.md`, "Code state").

A second run on a harder product (`home-thermostat-3`, one 88 x 46 mm board in an Italian 503 wall box, 6 mm mains isolation) did not finish. It stopped in layout after 9 builds with 7 to 8 unrouted nets, 12 DRC errors and a failing mains-isolation requirement, on the "stop when stuck" rule, and it found five engine problems that were then worked on (`docs/replay-v3-result.md`). The `SUMMARY.md` in that project folder records a later round-8 pass (35 of 35 requirements, 0 unrouted, 0 DRC errors, post-layout SPICE 109/109), but the folder's `state.md` is older and this repository holds no `build/` folder, so that pass cannot be reproduced from what is committed. It is not used as evidence here.

`examples/sensor_preamp` is the small reference design. The test `tests/test_pipeline.py` builds it end to end and asserts `erc_errors == 0`, `drc_errors == 0` and `unrouted == 0` (it needs KiCad, ngspice and a router, and is skipped when they are absent).

### 8.2 Two RISC-V cores, from scratch

`rv32i_core` is a multi-cycle RV32I core; `rv32i_pipe` is a six-stage pipeline with a four-entry fetch queue, forwarding, and a Kogge-Stone adder. Both are written from scratch, trap and stop on unsupported instructions (a deliberate simplification: no CSRs, no `mtvec`), and are hardened as standalone blocks. Verification uses the 40 `rv32ui` programs of riscv-tests in three bus modes plus directed tests; the pipeline adds an RVFI-style comparison against a reference model, six bus configurations, and a mutation check.

Results from `chip/examples/rv32i_core/README.md`, "Results" (build at 45 ns, `die.utilization` 0.5, PASS and 9 of 9 requirements verified on both PDKs):

| | sky130A | gf180mcuD |
|---|---|---|
| shortest passing period measured | 23 ns (about 43 MHz) | 45 ns (about 22 MHz) |
| setup / hold slack at 45 ns, worst corner | 18.24 ns / 0.068 ns | 0.19 ns / 0.230 ns |
| max-slew / max-cap violations, every corner | 0 / 0 | 0 / 0 |
| cells after synthesis | 4918 | 7948 |
| flip-flops | 1058 | 1058 |
| DRC / LVS / antenna / XOR | 0 / 0 / 0 / 0 | 0 / 0 / 0 / 0 |

CPI measured on the ISA programs: 2.06 for the core, 1.167 for the pipeline (`chip/examples/rv32i_pipe/README.md`, "Results"). The pipeline builds to PASS on both PDKs at 32 ns (with the earlier flow that reported but did not block on max-slew and max-capacitance: its table lists 2559 and 387 slew violations; the `gf180mcuD` build was not re-run with the current flow), and closes at 15.5 ns on `sky130A` up to the `sta` stage only (the sign-off stages were not run at that period); on `gf180mcuD` a 15.5 ns build fails by 6.6 ns. The README for the pipe records that it is limited by buffer chains that the flow inserts on weak-driver nets, not by gate depth, and that restructuring round R3 was tried and reverted because it gave no gain.

Two documents disagree on the `rv32i_core` numbers. The pipe README's comparison table quotes the core at 30 ns and 50 ns (an older flow), the core README quotes 23 ns and 45 ns (the current flow). This document uses the core README, which is newer and states the reason for the change.

### 8.3 A mixture-of-experts inference demonstrator, and a product study

**What is measured.** `docs/moe-tile.md` defines a tiled mixture-of-experts accelerator at tiny scale: a compute unit (`moe_unit`, bit-serial weights at 2, 4 or 8 bits), a tile (an `rv32i_core` as controller running firmware that manages a two-slot cache of flip-flops, a slow-memory loader and link engines), and a control die (router, top-2 selection, dispatch, collection). All three are hardened on `sky130A` and `gf180mcuD` at clocks of 14 to 16 MHz. Section 11 of the note holds the measurements, taken from `chip/examples/moe_tile/measurements/*.json`.

| block | PDK | period | verdict | cells | flip-flops |
|---|---|---|---|---|---|
| compute unit P=8 | sky130A | 62 ns | PASS | 4789 | 582 |
| compute unit P=8 | gf180mcuD | 62 ns | PASS | 6215 | 582 |
| tile | gf180mcuD | 72 ns | PASS (11 of 11 requirements) | 30843 | 5875 |
| tile | sky130A | 72 ns | not a pass: 11 nets with antenna violations at signoff | 17578 | 5875 |
| control die | sky130A | 68 ns | PASS | 11808 | 3545 |
| control die | gf180mcuD | 68 ns | PASS | 18885 | 3545 |

Source: `docs/moe-tile.md`, 11.1. The same section records that all PASS rows have 0 DRC, 0 LVS, 0 antenna and 0 XOR, and that 29 of 30 allowed full builds were used. The demonstrator also measures system behaviour: cycles per token, cache hit rates for four policies (LRU, LFU and variants), and a mixed-precision allocation (11.3 to 11.5). One finding the note states: no cache policy of those tried beats LRU beyond noise on this tiny model, and prefetch costs more cycles and 32 to 64 % more slow-memory words in every pair (12.7).

An important caveat is in the note itself (11, "Flow version"): these builds were made with an earlier `icflow` that reported but did not gate max-slew and max-capacitance, and the sky130A builds show thousands of slew violations. A later flow that gates them "would probably need a longer period (not measured)". The PASS verdicts of 11.1 are therefore verdicts of the earlier flow, and they are not comparable with the `rv32i_core` numbers above, which come from the current flow.

**What is an estimate.** Section 12 of `docs/moe-tile.md` and the whole of `docs/moe-product.md` are arithmetic on stated inputs. The note says it plainly: "Nothing here was built or simulated in hardware. It is arithmetic on stated inputs." Every input carries a tag (`USER`, `PRIMARY`, `THIRD-PARTY`, `ESTIMATE`, `MEASURED-ON-DEMONSTRATOR`), and the tables are generated by `chip/examples/moe_product/model/product_model.py`, which a test compares against the note (`chip/tests/test_moe_product_model.py`).

| result | value | tag and where |
|---|---|---|
| decode speed | 660 token/s nominal, limited by HBM bandwidth | model output, `docs/moe-product.md`, section 0; inputs are `USER`, `PRIMARY` and `ESTIMATE` |
| unit cost | 3,547 USD at mid prices, 47 USD over the 3,500 USD budget | same; prices are `ESTIMATE` and a user range |
| HBM capacity | 180 GB holds 172.5 GB of backbone at 2.5 bits, 6.5 GB left | arithmetic, same |

A thermal study of the package (`docs/moe-product.md`, "Thermal study"; `chip/examples/moe_product/thermal.yaml`) runs the flow's conduction solver and its ngspice cross-check on the logic die, five 12-high memory stacks, interposer, lid and heat sink. At nominal power (150.5 W) with the note's cooler of 0.37 K/W and a 35 C ambient, the hottest memory die is 115.4 C, so the study does not pass the 105 C limit (nor 95 C). The note reads the cooler resistance that would just meet 105 C as 0.297 K/W. In the worst bracket (218 W) the hottest memory die is 171.2 C and the note finds no air heat sink that meets it. This contradicts the earlier hand estimate in the same note, which used a 15 K rise inside the stack. The inputs are mostly estimates: only the lateral sizes and the powers come from the note's own sections; layer thicknesses, the conductivity between dies (1.5 W/(m K), bracketed 0.5 to 5), the power split inside a stack and the interface materials are tagged `ESTIMATE (study)`. The result is therefore a statement about the model and its stated inputs, not a prediction for a built product.

The product study states what it does not prove (`docs/moe-product.md`, section 15): no quality result for this model at 2.5 bits exists; the licensed HBM3E PHY is unknown (area, power, timing); 1 GHz and 129 times the sky130 density are estimates and no clock above 16 MHz was built; HBM3E random-access behaviour rests on a modelling paper, not a measurement; and one-off costs (licences, masks) are not known. Section 12.7 of the tile note adds that the demonstrator cannot show the speed or power of a product. The demonstrator shows that the architecture's contract, cache and firmware are consistent and that the blocks close on open PDKs. It does not show the product's performance.

## 9. Limits and what is not claimed

Be direct about these. They are all recorded in the repository.

**Both flows**

- **No fabrication.** No board from this flow is shown as built and tested, and no chip was taped out. The first-article risk list in a board's `SUMMARY.md` names what simulation cannot prove.
- **The agent is not deterministic and is not a guarantee.** The engines are deterministic. The agent's runs vary between trials, which is why the evaluation uses a tolerance and several trials (`evals/README.md`). The repository holds one stored run and its metrics, not a statistical result across fixtures. One of two thermostat runs in the repository did not finish (section 8.1).
- **Cost numbers are a proxy.** On a subscription login `cost_usd` is not billed; it is an effort measure (`evals/README.md`). Token figures come from the harness logs.

**PCB flow**

- SPICE models are behavioural, with datasheet parameters, unless a vendor model is added. The sign-off rule asks for vendor models where they exist and lists the parts that still use generic ones (`SKILL.md`, stage 8; `README.md`, "Limits").
- Post-layout extraction treats the ground pour as ideal and uses closed-form microstrip formulas, not a field solver. An optional openEMS stage exists as a prototype (`docs/em-openems-spike.md`).
- The placer and router make a routable first layout. They do not replace a review of switching power stages or RF layout. On the open-hardware corpus, `hwflow` leaves nets open on 9 of 20 boards that a human routed completely (`docs/testing.md`).
- The test suite builds one real design end to end (`docs/testing.md`, "Known gaps"). No test runs the agent flow in CI; only evaluations do.
- `projects/` holds run outputs from several development runs. They are inputs to the layout corpus and examples of agent output; they are not products.

**Chip flow**

- **Open PDKs at 130 nm and 180 nm, digital only, one clock.** No macros, pads or IO placement control, no analog (`docs/chip-flow.md`, "Limits of this version").
- **No tape-out.** Nothing was submitted to a shuttle. The Tiny Tapeout profile re-implements part of the precheck; a pass means the format and icflow's re-implementation, not acceptance. The precheck items not covered are listed in `docs/chip-flow.md`, "Precheck items NOT covered" (for example Magic DRC with the precheck's own script, the KLayout FEOL and BEOL decks, and the Verilog syntax check of the powered netlist).
- **STA versus SPICE.** On all four project and PDK pairs measured, SPICE is faster than OpenSTA by 28 % to 62 %. The cause is the cell netlists: they carry no parasitics inside the cells, while the liberty tables were characterised on extracted cells. The stage reports the offset and its spread. It does not replace STA, and `docs/chip-flow.md` states that the limit on the error "is an open decision". Full-chip SPICE is not feasible with this flow.
- **Timing simulation limits.** It runs on Icarus Verilog only. `icflow` supplies its own setup, hold, width and period checks, with no conditional (`COND`) checks, and on `gf180mcuD` some `xor2` delays keep the model value (`docs/chip-flow.md`, "Timing simulation").
- **Formal.** The properties of `counter8` and `uart_tx` are proved or bounded as stated. `riscv-formal` for `rv32i_core` was evaluated and not implemented: it needs an RVFI port, about 100 jobs, and a solver that the image lacks. A hand-written bounded check had not finished step 10 after about 9 minutes (`docs/chip-flow.md`, "riscv-formal ... evaluated, not implemented").
- **Thermal analysis is conduction only.** No airflow and no radiation: the cooler is a convection coefficient or a resistance you give. The power is one `sta` corner at default switching activity, shared equally among the instances of a group. Leakage rising with temperature is not fed back, so a die near its limit is reported too cool. The interconnect is one effective layer; bond wires, board traces and leads are not modelled. The ngspice check solves the same discretised network, so it checks the numerical solution (assembly, boundaries, solver), not the physical model or its inputs. No comparison with HotSpot, 3D-ICE, PACT or Elmer was done. The inputs of the product study are mostly estimates (`docs/chip-flow.md`, "Model limits"; `docs/moe-product.md`, "Thermal study").
- **Static IR drop only.** It does not cover dynamic droop, other corners, the package or the board (`docs/chip-flow.md`, "IR drop blocks the verdict").
- **Repair settings are tuned on one design** (`rv32i_core`) and checked on four others. They are not a proof for every design; the gates after `sta` are what catches a design they do not fit.
- **The `rv32i` cores are small and simplified.** No CSRs, interrupts, M, A or C extensions; traps stop the core. They are demonstrators of the flow, not products.
- **MoE demonstrator.** It is a tiny model (16 expert records, 4 per tile) at 130 nm and 180 nm and 14 to 16 MHz. The tile does not close on `sky130A` (antenna). Its builds predate the slew and capacitance gate and have not been repeated (`docs/moe-tile.md`, section 11.8); the same holds for most chip example builds recorded in the READMEs, which are to be rebuilt with the current flow. The product study is arithmetic on estimates and a user's price ranges; it does not demonstrate quality at 2.5 bits, the HBM PHY, or timing at 5 nm (section 8.3).

## 10. Map of the repository and where to read next

```
src/hwflow/            PCB engine (layers in docs/import-graph.md)
chip/src/icflow/       chip engine: cli, pipeline/stages, tools, core, profiles/tinytapeout
chip/examples/         counter8, uart_tx, tt_counter, tt_uart, rv32i_core, rv32i_pipe,
                       moe_unit (+ _p32, _p128), moe_tile, moe_ctrl, moe_product
chip/tests/            icflow and example tests
examples/              sensor_preamp, the small reference PCB design
projects/              PCB run outputs (agent-written sources and notes)
library/, blocks/      shared symbol, footprint and layout block libraries
.claude/skills/        /hw-design and the chip-design skill
.claude/agents/        PCB and firmware subagents and the chip subagents
harness/               hwharness: claude -p sessions, product-person protocol, hooks
evals/                 fixtures, scorer, baselines, synthetic benches
ui/                    local web UI
scripts/               setup, unattended run, benchmarks, worktree helper
tests/                 engine tests
services/, web/, deploy/   hosted platform (API, workflows, web client, charts)
docs/                  all notes
```

Where to read next:

| question | document |
|---|---|
| How do I write a `design.yaml`? | `docs/design-yaml.md` |
| How does the board layout work? | `docs/layout-flow.md`, `docs/layout-diagnosis.md` |
| How is a function split between hardware and firmware? | `docs/hwsw-codesign.md` |
| What are the package contracts? | `docs/import-graph.md` |
| How do I write a `chip.yaml`, and what does each chip stage check? | `docs/chip-yaml.md`, `docs/chip-flow.md` |
| What was measured on the RISC-V cores? | `chip/examples/rv32i_core/README.md`, `chip/examples/rv32i_pipe/README.md` |
| What was measured on the MoE demonstrator, and what is estimated? | `docs/moe-tile.md` (sections 11 and 12), `docs/moe-product.md` |
| How is the agent run and what does it cost? | `docs/token-economy.md`, `docs/stage-budget.md`, `docs/backlog-result.md` |
| How is the repository tested? | `docs/testing.md`, `evals/README.md` |
| How do I run the web UI, or the hosted platform? | `docs/web.md`, `docs/platform-dev.md`, `docs/platform-k8s.md` |
| Why were the platform contracts chosen? | `docs/adr/0001-platform-contracts.md` |
