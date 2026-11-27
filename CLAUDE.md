# electron: autonomous electronics design with Claude Code

This repository turns a product conversation into a verified, routed PCB. Claude Code is the agent runtime, so the work runs on the user's Claude subscription. The Python tool `hwflow` does every deterministic step and never calls an LLM.

## Layout

- `src/hwflow/`: the EDA engine, no LLM and no cloud imports. Packages: `core` (design model, libraries, settings), `pipeline` (stage specs, runner, report, trace), `layout` (placer, router bridge, checks, diagnosis), `fw` (firmware headers and host tests), plus `buildplan`, `artifacts`, `runs` (the contracts shared with the platform).
- `harness/`: the local agent harness (`claude -p` sessions, limits, product-person simulator support).
- `services/platform/`: `hwplatform`, the hosted platform (API, Temporal workflows and workers, agent worker, outbox relay, Postgres migrations, S3). `web/`: its React SPA. `deploy/`: compose, Helm chart, worker image. See `docs/platform-dev.md`, `docs/platform-k8s.md`, `docs/runbook.md`, `docs/adr/0001-platform-contracts.md`.
- `docs/design-yaml.md`: the design file reference. Read it before you write a `design.yaml`.
- `docs/testing.md`: the test suite (tiers, runtimes, files by area, the layout corpus `tests/fixtures/layout_corpus/`, evals, gaps).
- `.claude/skills/hw-design/`: the orchestrator skill (`/hw-design`).
- `.claude/agents/`: specialist subagents (requirements, architect, parts, circuit, layout, reviewer).
- `projects/<name>/`: one folder per product. `examples/` holds reference designs.
- `evals/`: the evaluation harness (fixtures, product-person simulator, scorer, baseline).
- `ui/`: the old local web UI (deprecated, replaced by `web/`; kept until its last features are ported).
- `tools/`: Freerouting jar and KiCadRoutingTools (gitignored). KiCad is in `~/Applications/KiCad`.

## Rules

- You edit `design.yaml`, `requirements.yaml`, and the markdown notes. You never edit files in `build/`, because `hwflow` regenerates them.
- You take pin numbers from `uv run hwflow lib show <lib_id>` and pad numbers from `uv run hwflow lib pads <fp_id>`. You never guess them.
- A number in a design decision has a source: a datasheet, a calculation in `notes/`, or a simulation.
- A requirement is done only when `hwflow trace` shows it verified and `hwflow build` gives a PASS verdict.
- A layout verdict `layout blocked, go back to <stage>` sends the loop back to that stage (parts, circuit or architecture). More layout cycles cannot fix it.
- You never read credential files or variables (`~/.claude/.credentials.json`, `.env`, API keys, OAuth tokens, `HWFLOW_*` remote tokens). Commands and the platform get them from the environment; if one is missing, say so and stop.
- If a fix needs a product decision (cost against performance, a changed spec), you ask the product person. You do not decide alone.

## Commands

```
uv run hwflow lib sym <words>          # search KiCad symbols
uv run hwflow lib show <lib:sym>       # pins: number, name, electrical type
uv run hwflow lib fp <words>           # search footprints
uv run hwflow lib pads <lib:fp>        # pads of a footprint
uv run hwflow parts <category> k=v --text "<words>"   # JLCPCB in-stock search
uv run hwflow check <proj>             # static and library checks
uv run hwflow build <proj> [--until sim] [--mc 50] [--reuse]
uv run hwflow build <proj> --remote    # on the hosted platform instead of inline (`run status|wait --remote` too)
uv run hwflow build <proj> ... --detach   # in the background; then:
uv run hwflow run wait <proj> [run_id]    # 0 PASS, 1 FAIL/failed, 2 still running (call again); `run status` for a snapshot
uv run hwflow build <proj> --retry-layout   # only when the product person overrides a blocked layout (docs/layout-diagnosis.md)
uv run hwflow optimize <proj> [--apply]
uv run hwflow trace <proj>             # requirement verification matrix
uv run hwflow fw test <proj>           # firmware host tests (gcc): headers, framework + fw/, run
uv run hwflow nets <proj> [net...]     # routed copper per net: widths, length, necks, layers, vias
uv run hwflow fw <proj> [--scaffold]   # firmware headers from design.yaml and interface.yaml; 0 errors required
uv run hwflow report <proj>            # rewrite build/REPORT.md
uv run pytest -q -m "not slow"         # fast tier (minutes); the full suite (about 20 min) before a merge
uv run pytest -q                       # deterministic tests, full suite
uv run hwflow cutout <proj> --out <dir> --region <name|x0,y0,x1,y1>   # placed sub-circuit as a small project (layout corpus)
uv run python scripts/layout_corpus.py summary --jobs 6   # route the layout corpus: case, expected, actual, time
```

`HWFLOW_FLOW=legacy` runs the old annealing-only placement. It is a temporary escape hatch, not a tuning knob.

`build/REPORT.md` is the short feedback after each run. `build/status.json` holds the full data and the `score` card that the evaluations use.

## Chip flow (`icflow`)

`chip/` (package `icflow`, uv workspace member) is the digital chip sibling of hwflow: RTL to a checked GDSII on `sky130A` or `gf180mcuD`, with the tools in one pinned Docker image. It imports hwflow; hwflow never imports it. Reference: `docs/chip-yaml.md`, flow: `docs/chip-flow.md`. Examples: `chip/examples/`.

```
uv run icflow doctor                       # docker and the pinned image (docker pull command if missing)
uv run icflow check <proj> [--pdk p]       # static checks, no tool
uv run icflow build <proj> [--until stage] [--pdk p]   # check sim synth pnr sta signoff gds; exit 0 only on PASS
uv run icflow trace <proj> [--pdk p]       # requirement verification matrix
uv run icflow report <proj> [--pdk p]      # rewrite build/<pdk>/REPORT.md
uv run pytest -q chip/tests -m "not slow"  # fast tier; `-m slow` runs real builds (about 15 min, needs docker)
```

`target: {profile: tinytapeout, tiles: ...}` in `chip.yaml` builds to the Tiny Tapeout format (no `die:`; `docs/chip-flow.md`, "Target profile tinytapeout"); a pass means "meets the format and icflow's re-implemented precheck items", not "accepted by Tiny Tapeout". Examples: `chip/examples/tt_counter`, `tt_uart`. A larger standalone block with riscv-tests: `chip/examples/rv32i_core` (a from-scratch RV32I core, README inside).

The orchestrator skill is `.claude/skills/ic-design/` (`/ic-design new <name>`, `/ic-design continue <project>`): requirements, contract note and golden model, RTL and benches, verification depth (formal, equivalence, mutation testing), physical closure on each PDK, review, report. Its subagents are `.claude/agents/ic-*.md`: `ic-requirements`, `ic-architect` (contract note and golden model), `ic-rtl` (RTL and benches), `ic-verify` (formal, equivalence, mutation, requirement coverage), `ic-physical` (timing closure and sign-off loop), `ic-reviewer` (independent adversarial review). New chip projects go in `chip/projects/<name>/` (a convention of the skill; `icflow` takes any folder). Mutation testing is `chip/examples/moe_tile/mutate.py`, not an `icflow` command.

Thermal analysis: `thermal:` in `chip.yaml` adds a stage after `sta` (junction temperature from the `sta` power, ngspice RC cross-check); `uv run icflow thermal <chip project>` runs it on an existing build, `uv run icflow thermal <study.yaml>` solves a package study (`chip/examples/thermal_qfn`, `moe_product/thermal.yaml`); `docs/chip-flow.md`, "Optional stage: thermal analysis".

You edit `chip.yaml`, `requirements.yaml`, the RTL and the testbenches. You never edit `build/`: `icflow` regenerates it. A requirement is done only when `icflow trace` shows it verified and `icflow build` gives PASS. `sta` blocks on setup, hold, max-slew and max-capacitance in every analysed corner (max-fanout is a warning); a test with `timing: sdf` simulates the routed netlist with the post-extraction SDF (`docs/chip-flow.md`, "What blocks the verdict" and "Timing simulation").
