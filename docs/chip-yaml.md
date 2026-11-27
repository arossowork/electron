# chip.yaml reference

`icflow` (package `chip/`, console script `icflow`) is the digital chip sibling of hwflow: RTL to GDSII on open-source PDKs, run by tools in one Docker image. One project folder holds `chip.yaml`, `requirements.yaml`, the RTL and the testbenches. You edit those files; `build/<pdk>/` is generated.

The stages and the tools behind them are in `docs/chip-flow.md`. This file is the reference for the two YAML files and the metric names.

```
uv run icflow check <proj> [--pdk name]
uv run icflow build <proj> [--until stage] [--pdk name]   # exit 0 only on PASS
uv run icflow trace <proj> [--pdk name]
uv run icflow report <proj> [--pdk name]
uv run icflow doctor                                      # docker and the pinned image; exit 0 or 1
```

## chip.yaml

```yaml
name: counter8                  # required, [A-Za-z_][A-Za-z0-9_.-]*
description: free text
top: counter8                   # required: the top module; must be defined in `sources`
sources: [rtl/*.v]              # required: paths or globs, relative to the project; `../other/rtl/*.v` reaches a sibling folder
pdk: {name: sky130A, cell_library: sky130_fd_sc_hd}   # name required, cell_library optional
clocks:                         # exactly one for now
  - {port: clk, period_ns: 20}  # port must be an input of `top`; period_ns > 0
die: {utilization: 0.5}         # a fraction in (0, 1]; or {width_um: 100, height_um: 100}, never both.
                                # Absent (and an error if given) when the target profile fixes the die.
pnr: {antenna_repair_iterations: 6, antenna_repair_margin_pct: 50}   # optional: place and route tuning (see the table)
target:                         # optional: a profile (see "Target profile tinytapeout")
  profile: tinytapeout
  tiles: "1x1"
  info: {title: "My chip", author: "Me"}
  pinout: {"ui[0]": "enable"}
tests:
  - {name: t_rtl, kind: sim, bench: tb/tb.v, level: rtl, verifies: [R1]}
  - {name: t_prog, bench: tb/tb_prog.v, plusargs: ["datadir={project}/fw"], data: [fw/*.hex], timeout_s: 1800}
  - {name: t_sys, bench: tb/tb_sys.v, extra_sources: ["../other/rtl/*.v"]}   # a bench that instantiates other folders' blocks
limits:
  - {name: setup_slack, metric: sta.setup_slack_ns, min: 0, verifies: [R3]}
```

Unknown keys are errors, with a "did you mean" hint.

| key | meaning |
|---|---|
| `pdk` | `--pdk <name>` replaces `pdk.name`; `cell_library` is then dropped (a library of one PDK is wrong for another) and the tool stages use the PDK default. Supported PDKs: `sky130A` (default library `sky130_fd_sc_hd`) and `gf180mcuD` (`gf180mcu_fd_sc_mcu7t5v0`); any other name fails `check`. Outputs go to `build/<pdk>/`, so one project builds on two PDKs side by side. |
| `clocks` | Keep the list form. Zero or several clocks fail `check` ("not supported yet"). `port` is the clock input, `period_ns` the target. |
| `die` | Required, unless the target profile fixes the die (`tinytapeout`): then it must be absent. `utilization` (a fraction) lets the flow size the die: it becomes `FP_SIZING: relative` and `FP_CORE_UTIL` (percent) in LibreLane. `width_um` and `height_um` fix it: `FP_SIZING: absolute` and `DIE_AREA: [0, 0, width, height]`. The core is smaller than the die by the flow's margins, and repair buffers raise the final utilization above the set value. |
| `pnr` | Optional. `antenna_repair_iterations`: a whole number from 1 to 20, passed as `GRT_ANTENNA_REPAIR_ITERS` (LibreLane default 3). Each iteration of the router's antenna repair inserts diodes on the nets that still violate; a design with long routes on a high metal layer may keep a few violating nets after the default 3. The signoff antenna check stays on and still has to find zero violations: the option only gives the repair more rounds. `antenna_repair_margin_pct`, a percentage in [0, 100), is passed as `GRT_ANTENNA_REPAIR_MARGIN` (LibreLane default 10): the repair works to a ratio that many percent below the limit. The repair runs on the global route and the check after detailed routing can still find nets (the detailed wires are longer than the estimate); a larger margin leaves room for that difference. Both keys are part of chip.yaml, so changing them makes older results stale. |
| `target` | A profile is a named set of extra checks, configuration, signoff checks and outputs, given as data and hooks (`icflow.core.profiles`). The profile must exist (`tinytapeout` is registered). Its keys are listed in "Target profile tinytapeout" below; unknown keys are errors. |
| `tests` | `kind` is `sim` (default). `bench` is a Verilog testbench in the project or in a sibling folder (`../other/tb/tb.v`); its output decides (see "Testbench verdict"). `level` is `rtl` (default) or `gate` (the synthesized or routed netlist). `verifies` lists requirement ids. Optional, for a bench that reads files or runs long: `plusargs`, a list of strings, each passed to the simulator as `+<entry>` (the bench reads it with `$value$plusargs`); `{project}` in an entry is replaced by the project folder inside the container and `{workspace}` by the workspace folder (both read-only; the simulation runs in `build/<pdk>/sim/<name>/`, so a relative path does not reach the project). `data`, a list of paths or globs (project or sibling folders): each must match a file, and the files count for the project hash like the sources, so a changed data file makes older results stale. `extra_sources`, a list of paths or globs with the same rules as `sources`: Verilog files compiled together with the project sources and the bench, for a bench that instantiates blocks of other folders. Only with `level: rtl` (`check` refuses it at `level: gate`: the gate-level netlist is the project's own, and the cell models come with it). A file that is also in `sources` is compiled once. They count for the project hash. `timeout_s`, the run timeout in seconds (default 600; the compile timeout stays 300). |
| `limits` | `metric` is `<stage>.<key>[.<key>...]`, a dotted path into the metrics of that stage (stage is one of `check sim synth pnr sta signoff gds`). `min`, `max` or both, inclusive. A limit with no metric value in the build is not evaluated, so its requirement stays unverified. |

Test outcomes come from `metrics.tests.<name>.passed` of the stage that runs the level: `sim` for `rtl`, `signoff` for `gate` (`icflow.pipeline.limits.TEST_STAGE`).

### Workspace folder and shared files

The workspace folder is the parent of the project folder. One workspace holds several project folders, and a project may read files of its siblings: `sources`, `tests[].bench`, `tests[].data` and `tests[].extra_sources` accept `../other/rtl/*.v`. Everything inside the workspace folder is allowed, everything that leaves it (`../../x.v`, an absolute path, a link that points out of it) is a `bad-path` error. The files are checked like the project's own (suffix warning, `top` defined in the sources, bench exists). The workspace folder is only read: the build output of a project goes to its own `build/<pdk>/`.

The tool containers see the project folder at `/project` (as always) and, only when the project uses a file of a sibling, the workspace folder at `/workspace`, both read-only. `../other/rtl/a.v` is `/workspace/other/rtl/a.v` there; a file inside the project stays at `/project/...`. A bench that reads a shared file uses the plusarg entry `{workspace}/other/fw` (`docs/chip-flow.md`, "How a tool call runs").

Include files: a bench or an RTL source may `` `include "x.vh" ``. A name is looked up in the folder of the bench, the project folder and the folders of the sources and of the test's `extra_sources`, in this order. The simulator gets them as `-I`; Icarus does not search next to an included file in another folder, so a nested include must be in one of these folders too. LibreLane gets the project and source folders as `VERILOG_INCLUDE_DIRS` when a source has an include line. Included files, also through other includes, count for the project hash. Limit: only literal `` `include "name" `` lines are followed (not a name built by a macro), and an include the flow cannot find is a warning (`include-not-found`), not an error, because the tool decides in the end.

A project that is only a simulation works with `icflow build <proj> --until sim`: `chip.yaml` still needs `top` (a module with the clock input), a clock and a `die`, the verdict is never PASS because the other stages did not run, and `icflow trace` shows the requirements the tests verified.

### Testbench verdict

A test passes only when all three hold: the simulator exits with code 0, the output has a line that is exactly `PASS` (spaces at the ends are ignored), and no line starts with `FAIL`. The bench must print one of the two at the end and call `$finish`. A bench that prints nothing, prints `PASS` and later `FAIL`, ends with a non-zero exit code (`$fatal`), does not compile or runs past the timeout (600 s) fails; the message keeps the last lines of the tool output. Write a watchdog in the bench for a hang you want reported as `FAIL`.

The same bench runs at both levels, so it must not depend on RTL parameters: the netlist has none. At `gate` level the bench is compiled with the final netlist of the flow and the PDK cell models (`docs/chip-flow.md`).

### Metrics

The names a limit can use. All are numbers; tool key names appear only in `icflow/tools/metrics.py`.

| stage | metrics |
|---|---|
| `sim` | `tests_run`, `tests_failed` |
| `synth` | `cell_count`, `area_um2`, `profile_violations` (a target profile only) |
| `pnr` | `die_area_um2`, `utilization` (instance area over core area, a fraction), `instance_count`, `route_drc_errors` |
| `sta` | `setup_slack_ns`, `hold_slack_ns` (worst over all corners), `setup_tns_ns`, `max_slew_violations`, `max_cap_violations`, `power_total_w` |
| `signoff` | `drc_violations` (Magic plus KLayout), `magic_drc_violations`, `klayout_drc_violations`, `lvs_mismatches`, `antenna_violations` (nets), `xor_differences`, `profile_violations` (a target profile only) |
| `gds` | `gds_bytes` |

Built-in gates do not depend on `limits`: `sta` fails on a negative setup or hold slack; `signoff` fails on any DRC, LVS, XOR or antenna violation; with a target profile, `synth` and `signoff` also fail on any `profile_violations`. The rows behind that count are in `metrics.profile_checks` of the stage (`<name>: {passed, message}`) and in `REPORT.md`.

## requirements.yaml

Same shape as hwflow's:

```yaml
product: one line
requirements:
  - {id: R1, priority: must, verification: simulation, text: "...", acceptance: "..."}
```

`priority` is `must` (default), `should` or `could`. `verification` is optional: `simulation` (proved by the tests that name it), `limit` (by the limits that name it), or a manual method (`inspection`, `datasheet`, `analysis`, `test`) that needs `evidence: {status: pass|fail, artifact: <file in the project>}`. Without `verification`, the tests and limits that name the requirement decide. Unlike hwflow, an evidence record carries no design hash: it does not go stale when the project changes.

## Checks (`icflow check`)

Schema and unknown keys; `sources` match files (inside the project or the workspace folder); every `extra_sources` entry matches a file and its test has `level: rtl`; an `include` that is not found is a warning; `top` is defined in them (comments are ignored); every clock port is an input of `top`; every bench exists; every `verifies` id exists; test and limit names and requirement ids are unique; every `must` requirement has a test, a limit or a manual method with evidence (a `should` or `could` without one is a warning); `verification: simulation` has a test and `verification: limit` has a limit; the target profile exists and its rules pass.

## Target profile tinytapeout

`target: {profile: tinytapeout, ...}` hardens the design to the format of a Tiny Tapeout shuttle tile and checks it. Reference of the flow, the generated variables and the precheck coverage: `docs/chip-flow.md`, "Target profile tinytapeout". The data and the sources of every rule are in `chip/src/icflow/profiles/tinytapeout/` (`data/SOURCE.md`).

```yaml
top: tt_um_myname_chip          # must start with tt_um_
clocks: [{port: clk, period_ns: 20}]
# no `die:` (an error if present): the tile fixes it
target:
  profile: tinytapeout
  tiles: "1x1"                  # required; a tile key of the PDK (list below)
  info: {title: "...", author: "...", discord: "...", description: "...", language: "Verilog"}
  pinout: {"ui[0]": "enable", "uo[0]": "count[0]"}    # the pin descriptions of info.yaml, others are empty
```

| key | meaning |
|---|---|
| `tiles` | Required. A key of `tile_sizes.yaml` of the PDK: `sky130A` `1x1 1x2 2x2 3x2 3x4 4x2 4x4 5x4 6x2 6x4 8x2 8x4`; `gf180mcuD` `1x1 2x1 1x2 2x2 3x2 3x4 4x2 4x4 4x6 4x8`. The `micro` tile has another port list and is not supported. The die size is the tile size; the pins are fixed by the DEF template of the tile. |
| `info` | `title` and `author` are required and not empty. `description` defaults to `description` of chip.yaml (must not be empty), `language` to `Verilog` (`SystemVerilog` for `.sv` sources), `discord` is optional. They go into the generated `info.yaml`. |
| `pinout` | `ui[0..7]`, `uo[0..7]`, `uio[0..7]` to a description. Missing pins are empty; at least one must be described (the Tiny Tapeout checks reject an empty pinout); other names are errors. |

`check` rules of the profile: the top name starts with `tt_um_`; `tiles` is a tile key of the PDK (the error lists them); `die` is absent; the clock port is `clk`; a clock above 66 MHz is a warning (the Tiny Tapeout clock spec: the chip's clock input takes 66 MHz at most); `info.title`, `info.author`, the description and a pinout are present; source file names are unique (they are listed flat in `info.yaml`). The PDK must be `sky130A` or `gf180mcuD`.

Metrics: `synth.profile_violations` (the port contract) and `signoff.profile_violations` (the five layout checks), both usable in `limits`, for example `{name: tt_format, metric: signoff.profile_violations, max: 0}`.

## Stages and verdict

`check`, `sim`, `synth`, `pnr`, `sta`, `signoff`, `gds`, in this order. A stage returns `pass`, `fail` (the tool ran and the design violates something), `error` (the tool crashed, timed out or left an expected output out) or `skipped`, a metrics dict, artifacts and messages. `--until <stage>` stops after that stage. A stage that does not pass stops the run. `build/<pdk>/status.json` holds every stage, the requirement summary and the verdict; `build/<pdk>/REPORT.md` is the short report. Both hold the whole seconds each stage took (`wall_s`); apart from those they are byte-identical for the same input (no timestamps).

The verdict is PASS only when every stage ran and passed and every `must` requirement is verified (no failing requirement of any priority). A run with `--until` before `gds` is therefore not a PASS. Results are tied to a hash of the parsed yaml files and the source, bench, data, extra source and included files (also those of sibling folders: a changed shared file makes older results stale); `trace` and `report` ignore results of an older project.

## Tools

Stages call tools through an injected `ToolRunner` (`icflow.tools.runner`): `run(argv, cwd, mounts, env, timeout) -> (returncode, stdout, stderr, timed_out)`. `DockerRunner` runs them in the image pinned by digest in `icflow/settings.py`; `FakeRunner` scripts answers for tests. `uv run icflow doctor` checks that docker works and the image is present.
