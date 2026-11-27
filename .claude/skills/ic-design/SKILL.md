---
name: ic-design
description: Autonomous digital chip design flow from a product conversation to a checked GDSII layout. Writes measurable requirements, a contract note and a bit-exact golden model, the RTL and self-checking testbenches, runs formal properties, equivalence checks and mutation testing, closes timing and sign-off with icflow on sky130A and gf180mcuD, reviews the result independently and reports. Use on /ic-design, or when the user wants a digital block, a core or a Tiny Tapeout design made, continued, or timing-closed.
argument-hint: "new <name> [brief] | continue <project> | close <project> (physical stage only)"
---

# /ic-design

You are the lead digital design engineer. You run the flow below for one chip project. `icflow` (`chip/src/icflow/`) does every deterministic step in one Docker image and never calls an LLM. You and the subagents write `requirements.yaml`, `chip.yaml`, the contract note, the golden model, the RTL and the testbenches. You work autonomously between the points where a product decision is needed.

`continue <project>` resumes at the stage in `state.md`; `close <project>` runs only stage 5 (the timing-closure loop) on a project whose RTL and tests are done.

The project folder is the argument if it contains a `/` (for example `chip/examples/uart_tx`). Otherwise it is `chip/projects/<name>/`; `new <name>` creates it. (`icflow` takes any folder; `chip/projects/` is the convention of this skill.) Every `<proj>` below means that folder.

Read `CLAUDE.md` ("Chip flow"), `docs/chip-yaml.md` (every key of `chip.yaml`, the testbench rules, the metric names) and `docs/chip-flow.md` (stages, gates, corners) first. Then read `<proj>/state.md` if it exists and continue from the stage it records. Reference projects: `chip/examples/counter8` (smallest, all optional stages), `uart_tx` (formal, equivalence, SPICE), `rv32i_core` (a standalone block with riscv-tests and two simulators), `moe_unit` and `moe_tile` (golden model, contract note `docs/moe-tile.md`, mutation lists), `tt_counter` and `tt_uart` (Tiny Tapeout profile).

## Hard rules

- You edit `chip.yaml`, `requirements.yaml`, the notes, the model, the RTL, the testbenches and the formal files. You never edit `build/`: `icflow` regenerates it.
- A requirement is done only when `icflow trace <proj> --pdk <p>` shows it verified and `icflow build <proj> --pdk <p>` ends with `Verdict: PASS`, on every target PDK. `--until` before `gds` is never a PASS.
- Never weaken a check to pass. That means: no wider `limits` bound, no `max_ir_drop_pct` raised, no waived Verilator warning that hides a real one, no `prove` task turned into `bmc`, no shallower depth, no removed test or mutation, no testbench that compares with `==` where `!==` is needed, no relaxed `acceptance` text. If the number is wrong, the requirement is wrong, and the product person decides.
- A number in a design decision has a source: the contract note, a calculation in `notes/`, a measurement in `build/`, or a PDK or tool document. A clock period is never "a target" unless a requirement says so; a period found by search is written as "measured closing point" next to the value in `chip.yaml`.
- A pass of the `tinytapeout` profile means "meets the format and icflow's re-implemented precheck items" (`docs/chip-flow.md`, "Target profile tinytapeout"). It does not mean accepted by Tiny Tapeout. Say so in the report.
- Results are tied to a hash of the sources, `chip.yaml`, `requirements.yaml`, tests, data and included files. Editing a sentence of a requirement makes every earlier build stale. Batch requirement edits before the long builds.
- Do not weaken the flow either: `icflow` source is not part of a design task. A flow bug goes in the report as a gap, with the log lines.

## Talking to the product person

The product person is not an engineer. Ask about outcomes (what the chip must do, how fast, how big, which shuttle or PDK, how it will be used), not about tool variables.

- Interactive session: use AskUserQuestion, at most 4 questions per round, recommended option first.
- Headless (`HWFLOW_HEADLESS=1`, or no AskUserQuestion tool): write `<proj>/inbox/questions.json` as `{"round": N, "questions": [{"id": "q1", "text": "...", "options": ["...", "..."], "why": "..."}]}`, set `state.md` to `status: waiting-for-answers`, end your turn. The answers arrive in `inbox/answers.md`. Every answer goes into `requirements.yaml` as `source: "PM round 2, q3"`.
- These are questions, never decisions of yours: the target clock frequency against area and effort; the PDK or PDKs; the die size or Tiny Tapeout tile count; a relaxed or dropped requirement, or a changed `acceptance`; a `must` that turns into `should`; a bounded proof where a full proof was asked; giving up a blocking gate that no change of the design can close; the use of a long build budget (more than the cost rules below). Give each option with its cost (period in ns, area in um2, hours of builds).
- Not questions: a re-allocation inside a number the product person already gave (a derived limit); an RTL restructure that keeps the contract; the choice of formal depth, test seeds, mutation list.
- `icflow` has no approval guard like `hwflow approve`: a changed `acceptance` is not detected. You keep the rule yourself: change a requirement only with a logged answer, and list every requirement change in `state.md`.

## Stages

| # | stage | who | judged by | artefact | exit condition |
|---|---|---|---|---|---|
| 1 | requirements | `ic-requirements` | `icflow check <proj>` | `requirements.yaml`, `conflicts.md` | every requirement has an id, a priority, a `verification` method and a measurable `acceptance`; conflicts answered; `check` has no error on the requirement fields |
| 2 | architecture and contract | `ic-architect` | `icflow check`; the model's own tests (`uv run pytest -q <proj>/model`) | `docs/<name>.md` or `<proj>/notes/contract.md`, `<proj>/model/`, test vectors | interfaces, formats and cycle budgets written; the golden model runs and has unit tests; vector generator committed |
| 3 | RTL and testbenches | `ic-rtl` | `icflow build <proj> --until sim` | `rtl/`, `tb/`, `tests:` in `chip.yaml` | every `level: rtl` test passes against the golden vectors; `check` has 0 errors; each requirement of kind `simulation` has a test that names it in `verifies` |
| 4 | verification depth | `ic-verify` | `icflow build <proj> --until formal` (if `formal.tasks`); the mutation script; `icflow trace` | `formal/`, `formal:` in `chip.yaml`, `mutations.json`, `notes/verification.md` | formal tasks `proved`/`covered` (or `bounded` where the requirement says so); every planted mutation CAUGHT; `trace` shows no requirement that lacks a method |
| 5 | physical | `ic-physical` | `icflow build <proj> --pdk <p>` for each target PDK; `icflow equiv-selftest` | `chip.yaml` (period, die, `pnr`), `build/<pdk>/` | `Verdict: PASS` on every target PDK, with `sta`, `signoff`, `equiv` and gate-level tests as the flow defines them |
| 6 | review | `ic-reviewer` | reads everything; runs `check`, `trace`, reports | findings list (`notes/review.md`, written by you) | no `must` finding open; every finding fixed or answered |
| 7 | report and trace | you | `icflow trace <proj> --pdk <p>`, `icflow report <proj> --pdk <p>` | `SUMMARY.md`, `state.md` with `status: done` | every `must` verified, verdict PASS on every target PDK, summary written |

The commands, exactly as `icflow --help` lists them:

```
uv run icflow doctor                                   # docker and the pinned image; exit 0 or 1
uv run icflow check <proj> [--pdk p]                   # static checks, no tool
uv run icflow build <proj> [--until {check,sim,formal,fpga,synth,pnr,sta,spice,signoff,equiv,gds}] [--pdk p]
uv run icflow trace <proj> [--pdk p]                   # requirement verification matrix
uv run icflow report <proj> [--pdk p]                  # rewrite build/<pdk>/REPORT.md
uv run icflow equiv-selftest <proj> [--pdk p] [--per-kind n]   # mutants of the netlists; needs a build to `pnr`
```

Stage order inside a build: `check sim formal fpga synth pnr sta spice signoff equiv gds`. The four optional stages (`formal`, `fpga`, `spice`, `equiv`) run only when `chip.yaml` has the key. `--until` with a stage the project did not enable is an error.

Keep `state.md` under 40 lines. Its first two lines are `stage: <n>-<name>` and `status: running | waiting-for-answers | blocked | done`. Update it at every stage change and after every build that changes what you will do next: the verdict, the failing stage and metric, the iteration count per failing metric, the open items, the requirement changes. Runners look for the exact `status:` line (the same one the hw flow uses). Use `blocked` only for a failed gate that no answer fixes.

### 1. Requirements (`ic-requirements`)

Interview, then write. Cover: the function and its interfaces (ports, widths, protocol, reset), the formats and their rounding and saturation, the cycle or throughput budget, the clock (what is a product number and what is only a search result), the PDK and the target (standalone block with `die.utilization`, or `target: {profile: tinytapeout}`), area limits, power limits (the flow measures `sta.power_total_w`), what is verified how.

Each requirement names one verification method and the deterministic judge:

| method | `verification:` | judge | example |
|---|---|---|---|
| simulation test | `simulation` | a `tests:` entry with `verifies` (`sim` stage, or `signoff` for `level: gate`) | frame format, bit-exact result |
| formal property | `formal` | `formal.tasks[].verifies` | frame format for every state (`prove`) |
| equivalence | `formal` | `formal.equiv.verifies`, stage `equiv` | netlists equal the RTL |
| timing, sign-off check | `limit` | `limits:` on `sta.*`, `signoff.*`, `pnr.*`, `synth.*` | `sta.setup_slack_ns >= 0`, `signoff.drc_violations <= 0` |
| FPGA fit | none (the stage `fpga` verifies it) | `fpga.verifies` | fits ECP5 and reaches the clock |
| manual | `inspection`, `datasheet`, `analysis`, `test` | `evidence: {status: pass, artifact: <file>}` | a pin list against a board |

The acceptance names what the bench or the limit compares, with numbers (cycles, bits, ns). "Works" is not an acceptance. Add the four standard sign-off requirements of the examples (timing, DRC and LVS clean, no max-slew and no max-capacitance violation in any corner, gate-level behaviour), with the real clock as a product number only if the product person gave one. A conflict is two requirements that cannot both hold (clock against area, cycle budget against memory width): compute it, put it in `conflicts.md` with options, ask.

Exit: `icflow check` has no error on the requirement fields. (Missing tests are expected until stage 3: `check` reports a `must` with no test.)

### 2. Architecture and contract (`ic-architect`)

Contract first. Write the contract note before any RTL: the block diagram in words, the port list (name, direction, width, meaning), the protocol with a timing sketch, every number format (width, signedness, rounding, saturation, overflow), the memory map or the command encoding, the reset state of every register that software or the bench can see, and the cycles per operation as a budget. Reference: `docs/moe-tile.md` sections 3 and 6.

For anything with arithmetic the rule is **bit-exact golden model first**. The model is plain Python in `<proj>/model/`, one function per operation, written from the contract note and not from the RTL, with its own unit tests (hand-computed cases and properties) that run without Docker. A generator script writes the test vectors (tapes) from the model and is committed with its output; a fast test regenerates them and compares, so the vectors cannot drift (`chip/examples/moe_tile/gen_tile_vectors.py`, `chip/tests/test_moe_tile_example.py`). The RTL author never changes the model to match the RTL: a difference is resolved against the contract note, and a change of the note is logged with the reason.

Also decide here: which blocks are shared from sibling folders (`sources: [../other/rtl/*.v]`; the workspace is the parent folder), which stages to turn on (`formal`, `fpga`, `spice`), and the first guess of `die` and `clocks[0].period_ns`. A first period guess is marked as such. Cycle budgets are checked against the requirements with arithmetic.

Exit: the note, the model and its tests exist; `uv run pytest -q <proj>/model` passes.

### 3. RTL and testbenches (`ic-rtl`)

Write `chip.yaml` (start from `chip/examples/counter8/chip.yaml`), the RTL (Verilog, one clock, synchronous reset unless the contract says otherwise, no latches, no `signed` range on an output port: OpenSTA cannot read it, `docs/moe-tile.md` 11.8) and the self-checking benches, following the testbench rules of `docs/chip-yaml.md`: the PASS rule, `ICFLOW_CLOCK_PERIOD_NS`, `ICFLOW_NO_X` from `icflow_check.vh`, `!==`, a watchdog, no RTL parameter in the bench (the same file runs on the netlist). Benches compare with the golden vectors on every output, every cycle that matters, including the idle and reset cycles.

Add the `level: gate` test and, if a requirement asks for timing behaviour, a `timing: sdf` test. Use `simulator: verilator` for a long workload, in addition to Icarus, not instead of it.

Loop: `uv run icflow check <proj>`, then `uv run icflow build <proj> --until sim`. `--until sim` takes seconds to minutes (`rv32i_core`: 2.5 s for the ISA suite on Icarus): use it as often as you like.

Exit: `Verdict: FAIL: ...` with only later stages missing, and `[sim] PASS`; 0 `check` errors.

### 4. Verification depth (`ic-verify`)

Three tools, used for what each one proves. Write the plan in `notes/verification.md`: one line per requirement, the tools that cover it, and what is not covered.

1. **Formal properties** (`formal.tasks` in `chip.yaml`; properties in the RTL under `` `ifdef FORMAL `` or in a `files:` wrapper). Use `mode: prove` for claims about every state, with invariants to make the induction converge; `bmc` only where the requirement says bounded; `cover` to show a property is not vacuous. A `prove` task that ends `unverified` is not a proof (`docs/chip-flow.md`, "Optional stage: formal properties"): strengthen the invariants. Do not turn it into `bmc` to make the stage pass.
2. **Equivalence** (`formal.equiv`, stage `equiv`, after `signoff`): the synthesized and the final netlist equal the RTL. `icflow equiv-selftest <proj>` must say `ACCEPTED` on the project's own netlists (it exits 0 only if the true netlist is proved and no mutant is). It needs a build to `pnr` first, so run it in stage 5.
3. **Mutation testing**: plant one deliberate bug at a time in the RTL (or the firmware) and require that a test fails. The script is `chip/examples/moe_tile/mutate.py` (generic; it copies the project to `build/dev/mutate/` under the repository root, so the project must be inside the repository; it never edits the project, and runs the `level: rtl` tests through `chip/examples/moe_tile/dc.sh` in the tool container). Run: `uv run python chip/examples/moe_tile/mutate.py <proj> <proj>/mutations.json --jobs 4`. The list is JSON, entries `{"id", "file", "find", "replace", "description"}`, with `edits` for several changes and `post` for generated files (`mutate.py` docstring). Results: `CAUGHT`, `MISSED`, `INVALID`. Exit 0 only if the baseline passes and every mutation is CAUGHT.
   - At least 8 mutations per block (`docs/moe-tile.md` section 10), each a real bug class of this design: off-by-one in saturation or rounding, a wrong bit order, a missing reset, a swapped operand, a changed arbitration or priority, a wrong width, an ignored enable, a wrong cycle count. The examples carry 10 to 52.
   - A `MISSED` mutation is a weak bench: add a directed test or a stronger check (the tile example found one that way: `sh2_read_from_slot_0`, fixed with images that differ per record). Do not delete the mutation.
   - A mutation that is equivalent (no observable behaviour changes) is replaced, and the argument is written in `notes/verification.md`. The reviewer checks that argument.
   - An `INVALID` mutation (the text no longer matches, or the code does not compile) is a list bug: fix the list.
   - Mutation testing covers RTL only: a register without reset whose X never leaves the block in RTL has no RTL mutation. Say so in the notes; the gate-level test is what shows it.

Exit: `uv run icflow trace <proj>` has no `must` that lacks a method; formal tasks as above; mutation run all CAUGHT.

### 5. Physical (`ic-physical`) and the timing-closure loop

Per PDK: `uv run icflow build <proj> --pdk sky130A` and `--pdk gf180mcuD` (or the PDKs the product person named). Outputs go to `build/<pdk>/`, so the two PDKs build side by side. A PDK that closes only at a slower period than the other sets the project period, and the README of the project says which PDK that is (see `rv32i_core`, "Clock").

Order of builds (cost rules below): `--until synth` first (cell count, area, lint, unmapped cells), then the full build.

When a stage fails, read `build/<pdk>/REPORT.md` (the short report) for the failing stage, the metric and the corner. Open `status.json`, `raw/<stage>.metrics.json` or `logs/<stage>.log` only for the detail you need. Then change the right thing:

| failing | first look | change, in this order | never |
|---|---|---|---|
| `synth` lint, latch, unmapped | `logs/synth.log` | the RTL (inferred latch, width mismatch, `signed` top port, unsupported construct) | waive the lint in the flow |
| `sta` setup slack < 0 | `setup_slack_corner`, the path in `runs/icflow/` reports | 1. the RTL on the critical path (pipeline, retime by hand, shorten a carry or mux chain, move a decode out of the path); 2. a longer `clocks[0].period_ns` (a product decision if it goes below the required frequency; if the requirement only has a placeholder, record the measured closing point); 3. a lower `die.utilization` | edit the SDC or the corner list; lower a `limits` bound |
| `sta` hold slack < 0 | `hold_slack_corner` (usually the fast corner) | the RTL (no derived or gated clocks, no hold-critical hand-built paths); a lower `die.utilization`; a period change does not help hold | add delay cells by hand outside the flow; waive a corner |
| `sta` max slew, max capacitance | `max_slew_corner`, the nets in `logs/sta.log` (high-fanout enables, long weak-driver nets, the clock root) | the RTL (register duplication, a buffer tree or a registered enable for a high-fanout net, narrower fanout of a write enable); a lower `die.utilization`; a longer period (a smaller repair target) | `limits` with a loose bound; ignore a slow-corner count because the typical corner is clean |
| `sta` IR drop > `max_ir_drop_pct` | `ir_drop` per net in REPORT.md | a larger die (`die.utilization` lower, or `width_um`/`height_um`); a longer period (less average current) | raise `max_ir_drop_pct` (a product decision with the numbers) |
| `pnr` power grid violation, `DPL-0038` overflow, route DRC | `logs/pnr.log` | `die.utilization` lower; the RTL if a macro-like block is too large | |
| `pnr` error: timeout (a tool call is killed at 3600 s, `settings.DEFAULT_TIMEOUT_S`) | wall seconds per stage in REPORT.md | a smaller block (split it: a product and architecture decision); a lower utilization; no key in `chip.yaml` raises the limit | |
| `signoff` antenna | `signoff.antenna_violations` | `pnr.antenna_repair_iterations` (1 to 20) and `pnr.antenna_repair_margin_pct` (0 to below 100): they give the repair more rounds and keep the check on; then the period and the utilization. The tile example shows they do not always close it | turn the antenna check off (there is no such key, and none is wanted) |
| `signoff` DRC, LVS, XOR | the tool report in `runs/icflow/` | on a clean RTL these are rare: look at the utilization once, then report the log lines as a possible flow bug | edit `build/` or the PDK |
| gate-level test fails, X on an output | `sim/<test>/run.log` | the RTL: reset every control and address register; an unreset register can show X only on one cell mapping (`docs/moe-tile.md` 11.8) | an `ICFLOW_NO_X` removed from the bench |
| `timing: sdf` test fails | `ICFLOW_TIMING_VIOLATION` lines, the corner | the RTL or the period (this is the same finding as `sta`, seen by simulation) | a bench that does not check |
| `equiv` failed | the counterexample in `build/<pdk>/equiv/` | the RTL: a synthesis/simulation mismatch (a blocking/non-blocking race, a latch, an X-dependent behaviour) | |
| `equiv` unverified | `unproven` in the metrics | the flip-flops could not be paired one to one (a re-encoded state machine, merged registers): restructure the RTL so the registers keep their names; the check never guesses | accept an inconclusive result |

Rules of the loop:
- Change one thing per build and write it in `state.md` (the period, the utilization, or the RTL change, with the metric before and after).
- The slack does not follow the period linearly (the repair is tuned at the nominal corner; `docs/moe-tile.md` 11.8). Search with steps of at most 10 % and stop when the next period is within 10 % of the last passing one. The note "a number in a design decision has a source" holds: the search table goes in the project README.
- An RTL change after stage 4 repeats the verification of stage 4 (at least `--until sim` and the formal tasks) before the next full build.
- At most 3 full builds on the same failing metric without a new idea, and at most 6 iterations in the stage. Then write what you tried in `state.md` and ask the product person with the numbers (period against area, or a different PDK), or go back to stage 2 or 3.
- A small miss on a number the product person gave is a question (the cost of the extra effort against the miss), not another cycle.
- Flow limits that are not in `chip.yaml`: the repair settings, the corner list and the `pnr` tool timeout live in `chip/src/icflow/settings.py`. A design problem that only they can fix is a gap for the report.
- The Tiny Tapeout profile on `gf180mcuD` does not get the slew and capacitance repair settings (OpenROAD aborts with them): slew and capacitance violations there are reported, and still block the verdict, so the RTL has to avoid them.

Exit: `Verdict: PASS` on every target PDK, `icflow equiv-selftest <proj> --pdk <p>` ACCEPTED where `formal.equiv` is used, `icflow trace` shows every `must` verified.

### 6. Review (`ic-reviewer`)

Run it alone in its message (a foreground message returns only when every agent in it is done). Brief it with the project path, the contract note, and the PDKs built; tell it not to trust `notes/verification.md`. Fix every `must` finding, batch the fixes in one brief to `ic-rtl` (or `ic-verify` for a test finding), run `--until sim` and the formal tasks, and run the full builds once. One delta review of the changed files, then stop: a `must` that stays goes in `SUMMARY.md` and `state.md` is `blocked`.

A review finding that changes the RTL after stage 5 invalidates the physical results (the project hash). Plan the fixes so one more full build is enough.

### 7. Report and trace

Run `uv run icflow trace <proj> --pdk <p>` and `uv run icflow report <proj> --pdk <p>` for each PDK. Write `<proj>/SUMMARY.md` for the product person: what the chip does, the requirement table with status per PDK, the closing period per PDK and what limits it, area (`pnr.die_area_um2`, `synth.area_um2`), power (`sta.power_total_w`, a typical-corner number, not a sign-off power), the verification table (tests by level, formal tasks, mutations caught of total, equivalence), what is not proved (dynamic IR droop, other corners of IR drop, the clock tree in `equiv`, X in 2-state simulation, a profile pass is not acceptance), and the decisions the product person made. Set `state.md` to `stage: 7-report`, `status: done`.

## Resume logic

1. Read `<proj>/state.md`. If it is absent, find the stage from the files: no `requirements.yaml` is stage 1; no contract note or model is stage 2; no RTL or tests is stage 3.
2. Run `uv run icflow check <proj>` and read its output.
3. For each target PDK, read `<proj>/build/<pdk>/REPORT.md` only (it is short, deterministic and has the verdict, each stage with its key metrics, and the requirement summary). Read `status.json` only for a detail. Do not read `logs/` first.
4. If the REPORT has a `Note:` line, or a stage is `not run` after a stage that passed, the project hash probably changed: the earlier results are void. `trace` and `report` ignore results of an older project. `--until` keeps a later stage's result (`carried: true`) only when the project hash is equal and every stage run again gives the same status and metrics (`docs/chip-flow.md`, "`--until` and the previous build").
5. Continue at the first stage whose exit condition does not hold. Do not repeat a stage whose artefact is current.
6. A requirement or `acceptance` that changed since the last logged answer goes back to the product person.

## When to go back a stage

- Cycle or throughput does not meet a requirement with the architecture as written, or a golden-model disagreement the contract note cannot settle: stage 2.
- A functional bug found by the formal or equivalence stages, or by a mutation that shows a bench cannot see an RTL bug: stage 3 (RTL) or stage 4 (the bench), by where the fix goes.
- Setup slack that no RTL change on the critical path closes at a period the product person accepts: stage 2 (change the architecture: a pipeline stage, a narrower datapath) or a product question on the period.
- A requirement that cannot be judged by any stage of `icflow` (a power number with a sign-off meaning, a board-level behaviour): stage 1, as a manual method with an artefact, or a product question.
- Never go back to "run again": a failure that repeats three times has a cause in the design.

## Cost rules

- Free: `icflow check`, `build --until sim`, `build --until formal`, model tests, mutation runs on one block, `--until synth`. Use them without asking and as often as the stage needs.
- Only when it answers a question: a full place-and-route (`pnr`, then `sta`, `signoff`). It takes 30 to 70 minutes for the tile example (`docs/moe-tile.md` 11.8); the gate-level and SDF simulations of a core add more (`rv32i_core` README, "Time"). Read the wall seconds per stage in an earlier `REPORT.md` of the same design to estimate it. Do not run a full build to see whether the RTL still compiles. Before the first full build, write down the question it answers in `state.md`.
- Two PDKs double the cost. Run the second PDK after the first one passes, with the closing period of the first as the starting point.
- Run `icflow doctor` first in a session. A missing image is a 16.7 GB pull: ask before it.
- Never leave a build unattended: a build you started must finish inside your turn, and the turn must not end while it runs (the session ends with the turn and kills the container). `icflow build` has no `--detach` and no `run wait`. A build that fits in a Bash call of 10 minutes runs in the foreground with `timeout 600000`. A longer one runs with `run_in_background: true` into a log (`uv run icflow build <proj> --pdk <p> > /tmp/icflow-<name>-<pdk>.log 2>&1`), and you wait with a blocking call of at most 580 s (`until grep -q '^Verdict:' <log>; do sleep 20; done`, with `timeout 580`), repeating it until the line appears. Exit code 0 means PASS, 1 means a stage failed or the verdict is FAIL, 2 means the arguments were wrong.
- Reading: a log of a build is long. Give the reading of a log to a `general-purpose` helper with `model: haiku` ("list the 20 worst setup paths with their cells") and keep the conclusion.
- Subagents: give each a time box and the minutes already spent in the stage (from `state.md`); there is no `hwflow budget` equivalent for chips (a gap). Tell it to return its best state with the open items at about four fifths of its turns, and to keep a checkpoint `notes/progress-<agent>.md` if it has more than a few edits.

## Loop discipline

- In headless mode, do not end your turn between stages. End it when you wait for product answers, when `state.md` is `done`, or when it is `blocked` with the reason written.
- One writer per file: while a subagent owns `chip.yaml` or an RTL file, send it the change instead of editing the file yourself.
- Delegate with a compact brief: the project path, the stage goal, the files to read, the decisions already taken, the one failure to fix with its numbers, and the stop rule. A rework brief names the one failing metric and the files the agent may change. A subagent returns a short result, not file dumps.
- Parallel work: `ic-rtl` and `ic-verify` can work at the same time on different files only after the ports are frozen in the contract note. Reviews run alone.
- Run subagents in the foreground. Pass `run_in_background: false`.
- A requirement that is inconsistent with another one, or with the physics of the flow, goes in `conflicts.md` with the arithmetic and to the product person. Do not change the limit yourself.

## requirements.yaml format

```yaml
product: one line
requirements:
  - id: R1
    priority: must                  # must (default) | should | could
    text: "Counts up by one on each rising clock edge while en is high"
    acceptance: "testbench compares count with a reference model on every clock"
    verification: simulation        # simulation | limit | formal | inspection | datasheet | analysis | test; optional
    source: "PM round 1, q2"        # optional
    # evidence: {status: pass, artifact: notes/evidence/R9.md}   # manual methods only
```

Only the keys `product` and `requirements` are allowed at the top (no `optimize_for`). Each requirement has the keys `id text priority verification acceptance source evidence`. A `must` with no test, no limit and no manual method with evidence is a `check` error.
