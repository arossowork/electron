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
  - {name: t_sdf, bench: tb/tb.v, level: gate, timing: sdf, corners: [max_ss_100C_1v60]}   # delays of the routed design
  - {name: t_long, bench: tb/tb.v, simulator: verilator, simulator_args: [-Wno-WIDTHTRUNC]}   # long workload
  - {name: t_sys, bench: tb/tb_sys.v, extra_sources: ["../other/rtl/*.v"]}   # a bench that instantiates other folders' blocks
limits:
  - {name: setup_slack, metric: sta.setup_slack_ns, min: 0, verifies: [R3]}
max_ir_drop_pct: 5              # optional, default 5: blocking limit of the IR drop, percent of the supply, in (0, 100]
fpga:                           # optional: turns on the `fpga` stage ("Optional stages" below)
  device: 25k
  package: CABGA256
  io_type: LVCMOS33
  pins: {clk: A2, "count[0]": A5}
```

Unknown keys are errors, with a "did you mean" hint.

| key | meaning |
|---|---|
| `pdk` | `--pdk <name>` replaces `pdk.name`; `cell_library` is then dropped (a library of one PDK is wrong for another) and the tool stages use the PDK default. Supported PDKs: `sky130A` (default library `sky130_fd_sc_hd`) and `gf180mcuD` (`gf180mcu_fd_sc_mcu7t5v0`); any other name fails `check`. Outputs go to `build/<pdk>/`, so one project builds on two PDKs side by side. |
| `clocks` | Keep the list form. Zero or several clocks fail `check` ("not supported yet"). `port` is the clock input, `period_ns` the target. |
| `die` | Required, unless the target profile fixes the die (`tinytapeout`): then it must be absent. `utilization` (a fraction) lets the flow size the die: it becomes `FP_SIZING: relative` and `FP_CORE_UTIL` (percent) in LibreLane. `width_um` and `height_um` fix it: `FP_SIZING: absolute` and `DIE_AREA: [0, 0, width, height]`. The core is smaller than the die by the flow's margins, and repair buffers raise the final utilization above the set value. |
| `pnr` | Optional. `antenna_repair_iterations`: a whole number from 1 to 20, passed as `GRT_ANTENNA_REPAIR_ITERS` (LibreLane default 3). Each iteration of the router's antenna repair inserts diodes on the nets that still violate; a design with long routes on a high metal layer may keep a few violating nets after the default 3. The signoff antenna check stays on and still has to find zero violations: the option only gives the repair more rounds. `antenna_repair_margin_pct`, a percentage in [0, 100), is passed as `GRT_ANTENNA_REPAIR_MARGIN` (LibreLane default 10): the repair works to a ratio that many percent below the limit. The repair runs on the global route and the check after detailed routing can still find nets (the detailed wires are longer than the estimate); a larger margin leaves room for that difference. Both keys are part of chip.yaml, so changing them makes older results stale. |
| `target` | A profile is a named set of extra checks, configuration, signoff checks and outputs, given as data and hooks (`icflow.core.profiles`). The profile must exist (`tinytapeout` is registered). Its keys are listed in "Target profile tinytapeout" below; unknown keys are errors. |
| `tests` | `kind` is `sim` (default). `bench` is a Verilog testbench in the project or in a sibling folder (`../other/tb/tb.v`); its output decides (see "Testbench verdict"). `level` is `rtl` (default) or `gate` (the synthesized or routed netlist). `verifies` lists requirement ids. Optional, for a bench that reads files or runs long: `plusargs`, a list of strings, each passed to the simulator as `+<entry>` (the bench reads it with `$value$plusargs`); `{project}` in an entry is replaced by the project folder inside the container and `{workspace}` by the workspace folder (both read-only; the simulation runs in `build/<pdk>/sim/<name>/`, so a relative path does not reach the project). `data`, a list of paths or globs (project or sibling folders): each must match a file, and the files count for the project hash like the sources, so a changed data file makes older results stale. `extra_sources`, a list of paths or globs with the same rules as `sources`: Verilog files compiled together with the project sources and the bench, for a bench that instantiates blocks of other folders. Only with `level: rtl` (`check` refuses it at `level: gate`: the gate-level netlist is the project's own, and the cell models come with it). A file that is also in `sources` is compiled once. They count for the project hash. `timeout_s`, the run timeout in seconds (default 600; the compile timeout stays 300). `timing`, for `level: gate` only: `functional` (default) runs the netlist with the zero-delay functional cell models; `sdf` runs the routed netlist with the PDK timing models annotated with the SDF the flow wrote after parasitic extraction, at the clock period of `clocks`, and with timing checks (`docs/chip-flow.md`, "Timing simulation"). `corners`, `timing: sdf` only: the corners to run, names as in the run (`runs/icflow/final/sdf/<corner>/`); default the slowest (`max_ss_*`) and the fastest (`min_ff_*`) corner of the run, found by name (for example `max_ss_100C_1v60` and `min_ff_n40C_1v95` on `sky130A`). `dut`, `timing: sdf` only: the hierarchical path of the design instance in the bench (`tb.dut`); by default icflow finds the instance of `top` in the bench source. `include` in a bench or a source finds files in the folder of the bench and in the folders of the sources (`-I`); list an included helper under `data` so that a change to it makes older results stale. `simulator`: `iverilog` (default) or `verilator`, see "Simulator" below. `simulator_args`: extra arguments for the Verilator command, for example `-Wno-WIDTHTRUNC`; an error with any other simulator. |
| `max_ir_drop_pct` | Optional. The `sta` stage fails when the worst static IR drop of any power or ground net is above this share of the supply. A number in (0, 100]; anything else (text, 0, negative, above 100) is a `check` error. Default 5. The result is in `REPORT.md` ("need <= 5 %: ok") and in the `sta` metrics (`ir_drop_limit_pct`, `ir_drop_violations`, `ok` per net in `ir_drop`). A build with no IR drop result is an error, not a pass. What it proves: `docs/chip-flow.md`, "IR drop". |
| `limits` | `metric` is `<stage>.<key>[.<key>...]`, a dotted path into the metrics of that stage (stage is one of `check sim formal fpga synth pnr sta spice signoff equiv gds`; the optional ones only exist when chip.yaml asks for them). `min`, `max` or both, inclusive. A limit with no metric value in the build is not evaluated, so its requirement stays unverified. |

Test outcomes come from `metrics.tests.<name>.passed` of the stage that runs the level: `sim` for `rtl`, `signoff` for `gate` (`icflow.pipeline.limits.TEST_STAGE`).

### Workspace folder and shared files

The workspace folder is the parent of the project folder. One workspace holds several project folders, and a project may read files of its siblings: `sources`, `tests[].bench`, `tests[].data` and `tests[].extra_sources` accept `../other/rtl/*.v`. Everything inside the workspace folder is allowed, everything that leaves it (`../../x.v`, an absolute path, a link that points out of it) is a `bad-path` error. The files are checked like the project's own (suffix warning, `top` defined in the sources, bench exists). The workspace folder is only read: the build output of a project goes to its own `build/<pdk>/`.

The tool containers see the project folder at `/project` (as always) and, only when the project uses a file of a sibling, the workspace folder at `/workspace`, both read-only. `../other/rtl/a.v` is `/workspace/other/rtl/a.v` there; a file inside the project stays at `/project/...`. A bench that reads a shared file uses the plusarg entry `{workspace}/other/fw` (`docs/chip-flow.md`, "How a tool call runs").

Include files: a bench or an RTL source may `` `include "x.vh" ``. A name is looked up in the folder of the bench, the project folder and the folders of the sources and of the test's `extra_sources`, in this order. The simulator gets them as `-I`; Icarus does not search next to an included file in another folder, so a nested include must be in one of these folders too. LibreLane gets the project and source folders as `VERILOG_INCLUDE_DIRS` when a source has an include line. Included files, also through other includes, count for the project hash. Limit: only literal `` `include "name" `` lines are followed (not a name built by a macro), and an include the flow cannot find is a warning (`include-not-found`), not an error, because the tool decides in the end.

A project that is only a simulation works with `icflow build <proj> --until sim`: `chip.yaml` still needs `top` (a module with the clock input), a clock and a `die`, the verdict is never PASS because the other stages did not run, and `icflow trace` shows the requirements the tests verified.

### Testbench verdict

A test passes only when all three hold: the simulator exits with code 0, the output has a line that is exactly `PASS` (spaces at the ends are ignored), and no line starts with `FAIL`. The bench must print one of the two at the end and call `$finish`. A bench that prints nothing, prints `PASS` and later `FAIL`, ends with a non-zero exit code (`$fatal`), does not compile or runs past the timeout (600 s) fails; the message keeps the last lines of the tool output. Write a watchdog in the bench for a hang you want reported as `FAIL`.

The same bench runs at both levels, so it must not depend on RTL parameters: the netlist has none. At `gate` level the bench is compiled with the final netlist of the flow and the PDK cell models (`docs/chip-flow.md`).

Conventions that keep a bench from passing on an unknown value:

- **Clock period.** Every bench is compiled with `-DICFLOW_CLOCK_PERIOD_NS=<period_ns of the clock, a real>`. Write `always #(`ICFLOW_CLOCK_PERIOD_NS / 2.0) clk = ~clk;` (with an `ifndef` default for a run by hand), so the bench follows `chip.yaml` and a `timing: sdf` test runs at the declared period. Scale the watchdog with it (`#(40000 * `ICFLOW_CLOCK_PERIOD_NS)`).
- **No X on the outputs you observe.** `` `include "icflow_check.vh" `` (always on the include path, read-only) gives `` `ICFLOW_NO_X(SIG, ARMED) ``: from the time `ARMED` is true, any X or Z bit in `SIG` prints `FAIL: X or Z on ...` and ends the simulation, so the test cannot pass. Arm it when reset is released: `reg armed = 0; `ICFLOW_NO_X({tx, busy}, armed)`.
- **`===` and `!==` everywhere else.** `==` and `!=` give X for an X operand and `if (X)` takes the else branch, so a check with them passes on an unknown value. Compare expected values with `!==`.
- **Uninitialised state.** A register without reset starts as X in an RTL and in a gate simulation (the flip-flop models start at X); a bench that must show a design works from that state runs a directed test first, before any other program has written the state, and a control that proves the state really was X (`examples/rv32i_core/tb/tb_rv32i_core.v`, `x_start_test`).

### Simulator

`simulator: iverilog` (default) runs the bench in Icarus Verilog, 4-state, interpreted, fast to start. `simulator: verilator` builds the bench with `verilator --binary --timing` and runs the executable. Use it for long workloads: the build costs 15 to 30 s, a run is about 40 times faster (`docs/chip-flow.md`, "Verilator").

The pass rule is the same. The differences are on you, and none is hidden:

- Verilator is 2-state: `x` and `z` become 0. A check on `x` (`=== 1'bx`) never fires. `check` warns (`two-state`) when a bench has an x or z literal.
- Verilator lints strictly, and a warning stops the build. A test it cannot build fails with Verilator's own lines and a hint. Waive a warning on purpose in `simulator_args` (each waiver is in `chip.yaml`, where a reviewer sees it). There is no fallback to Icarus.
- A test result records the simulator that produced it (`metrics.tests.<name>.simulator`, only for `verilator`). The same test can be listed twice with two simulators and two names.
- `level: gate` works: the netlist and the cell models of both PDKs build (checked on `counter8` and `uart_tx`).

### Metrics

The names a limit can use. All are numbers; tool key names appear only in `icflow/tools/metrics.py`.

| stage | metrics |
|---|---|
| `sim` | `tests_run`, `tests_failed` |
| `synth` | `cell_count`, `area_um2`, `profile_violations` (a target profile only) |
| `pnr` | `die_area_um2`, `utilization` (instance area over core area, a fraction), `instance_count`, `route_drc_errors` |
| `pnr` (also) | `power_grid_violations` |
| `sta` | `setup_slack_ns`, `hold_slack_ns` (worst over all corners), `setup_tns_ns`, `max_slew_violations`, `max_cap_violations` (pins over the limit, worst corner), `max_fanout_violations` (a warning), `power_total_w`; `corners` (every analysed corner: its slacks and counts); `setup_slack_corner`, `hold_slack_corner`, `max_slew_corner`, `max_cap_corner`, `max_fanout_corner` (strings: the corner of each worst value); `ir_drop` (per supply net, with `ok`), `ir_drop_worst_v`, `ir_drop_worst_fraction`, `ir_drop_worst_net`, `ir_drop_limit_pct`, `ir_drop_violations` |
| `signoff` | `drc_violations` (Magic plus KLayout), `magic_drc_violations`, `klayout_drc_violations`, `lvs_mismatches`, `antenna_violations` (nets), `xor_differences`, `profile_violations` (a target profile only) |
| `gds` | `gds_bytes` |

Built-in gates do not depend on `limits`: `pnr` fails on a power grid violation; `sta` fails on a negative setup or hold slack, a max-slew or a max-capacitance violation, in any corner, or an IR drop above `max_ir_drop_pct` on any supply net; `signoff` fails on any DRC, LVS, XOR or antenna violation; with a target profile, `synth` and `signoff` also fail on any `profile_violations`. The rows behind that count are in `metrics.profile_checks` of the stage (`<name>: {passed, message}`) and in `REPORT.md`.

## Optional stages

Five stages run only when `chip.yaml` asks for them. A project that does not ask has the seven stages above, the same `status.json` and the same verdict as before. An optional stage that runs must pass, like the others. Their metrics can be used in `limits` (the stage must be enabled, or `check` says so). The run order is `check sim formal fpga synth pnr sta thermal spice signoff equiv gds`. The cheap stages that need only the RTL come first, so `icflow build <proj> --until fpga` stops there; `--until` with a stage the project did not enable is an error.

### `fpga`

```yaml
fpga:
  family: ecp5                  # the only one for now
  device: 25k                   # 12k 25k 45k 85k um-25k um-45k um-85k um5g-25k um5g-45k um5g-85k
  package: CABGA256             # as nextpnr-ecp5 spells it
  speed: 6                      # 6 (default), 7 or 8
  freq_mhz: 50                  # target; default 1000 / clocks[0].period_ns
  io_type: LVCMOS33             # default IO standard of the pins below; there is no built-in default
  pins:                         # port bit to site. A vector bit is written count[0].
    clk: P6
    rst: {loc: R5, io_type: LVCMOS25, drive: 8, pullmode: UP}
  # or, instead of `pins`: constraints: fpga/board.lpf     (an LPF file inside the project)
  verifies: [R20]
```

Pin constraints come from the project and are never guessed. Give `pins` or `constraints`, not both. With `pins`, every port bit of the top module needs a pin and no pin may name a missing port; the stage fails before it places anything and lists the differences. With `constraints`, nextpnr checks the file. The file counts for the project hash.

Metrics: `luts` (nextpnr `TRELLIS_COMB` after packing: logic, carry and pass-through LUT4 slices), `ffs`, `bram` (`DP16KD`), `dsp` (`MULT18X18D`, `ALU54B`), `io`, `fits` (1 or 0), `fmax_mhz` (lowest clock of the design), `target_mhz`, `timing_met`, `bitstream_bytes`, and `synth_luts`, `synth_ffs`, `synth_bram` (Yosys numbers, before placement). The stage fails when the design does not fit, a pin or the package is invalid, or a clock is below its target.

### `spice`

```yaml
spice:
  setup_paths: 5          # the N worst setup paths, one per endpoint (1 to 50, default 5)
  hold_paths: 1           # the worst hold paths (0 to 50, default 1)
  max_error_pct: 60       # limit on |SPICE delay - STA delay| / STA delay, in percent. Default: none, the stage only reports.
  timeout_s: 1800         # for the whole stage; default: the tool timeout of the flow
  verifies: [R23]
```

The stage `spice` runs after `sta` and compares the delay of the worst paths in SPICE with the delay OpenSTA reports. It needs the routed design of the flow (`sta` must have run) and reads nothing else. A path fails when its endpoint does not switch in the simulation (never a made-up delay) or, if `max_error_pct` is set, when its error is above the limit. Without `max_error_pct` the stage passes when every path was simulated. The choice of a limit is a product decision; read the section "SPICE against STA" in `docs/chip-flow.md` before you set one, because the error is not centred on zero.

Metrics: `paths` (a list; per path `kind` setup or hold, `startpoint`, `endpoint`, `sta_ns`, `spice_ns`, `error_pct`, `failed`, `note`, `per_pin`), `paths_simulated`, `paths_failed`, `worst_error_pct`, `mean_abs_error_pct`, `error_spread_pct` (largest minus smallest signed error), `corner`. `limits` can use the scalar ones (`spice.worst_error_pct`, `spice.error_spread_pct`).

### `thermal`

```yaml
thermal:
  ambient_c: 25             # C, default 25
  max_junction_c: 105       # C, limit on the hottest cell of the die. Default 105 (the junction limit of commercial and industrial silicon)
  power_corner: worst       # `worst` (default): the sta corner with the highest total power; or a corner name from `sta`
  power_scale: 1.0          # factor on the power of the report (default 1): activity above the default of the report, a hotter use case
  corner_check: block       # block (default) | warn | off: the junction above the temperature that the timing corners assume
  die_thickness_um: 300     # default 300
  die_mm: [2.0, 2.0]        # physical die, mm. Default: the die of the build (DEF DIEAREA). The design is centred in it
  offset_mm: [0.1, 0.1]     # lower left of the design in the die, mm. Default: centred
  mount: wirebond           # wirebond (default: die attach, pad, board side) | flipchip (bumps and underfill, substrate)
  die_attach: {material: die_attach_epoxy, thickness_um: 25}   # defaults as shown
  package:
    base: {material: copper, thickness_um: 150}   # pad or substrate under the die attach. Default by mount (copper pad, wirebond)
    body_material: mould_compound                 # default
    top_um: 800                                   # body above the die, default 800
    margin_mm: 1.0                                # body around the die, default 1
    pad_margin_mm: 0.3                            # pad around the die (wirebond), default 0.3
  cooling:                                        # one of h_w_m2k, r_k_w, t_c per face
    top: {h_w_m2k: 10}                            # default: h 10 W/(m2 K)
    bottom: {r_k_w: 40}                           # default: 40 K/W from the pad to the ambient (small QFN on a board)
  beol_metal_fraction: 0.25 # area fraction of metal in the interconnect stack, default 0.25
  beol_via_fraction: 0.02   # area fraction of vias, default 0.02
  crosscheck: true          # ngspice RC cross-check, default true; false: the stage is not UNVERIFIED but the second method is skipped
  transient_s: 10           # seconds of a power-on transient; default: none
  max_cells: 60000          # cells of the finite-volume grid, 1000 to 1000000, default 60000
  verifies: [R24]
```

The stage `thermal` runs after `sta`, reads the placed design and the power report of the flow (no place and route is redone), solves heat conduction in the die and its package and checks the result against the same network in ngspice. `thermal: {}` takes every default. Materials come from the table in `icflow/thermal/materials.py` (names listed in "Package study", below). The defaults of the package and the cooling are ESTIMATE values of a small QFN on a board in still air; replace them with your package. The default package gives a small rise for a small die (the die attach under a die of a few tenths of a millimetre is the narrow part), so set `die_mm` when the real die is bigger than the placed design. Read "Thermal analysis" in `docs/chip-flow.md` for what blocks the verdict and what the model leaves out.

Metrics: `verdict`, `t_max_c`, `t_avg_c`, `rise_max_c`, `limit_c`, `margin_c`, `total_power_w`, `power_corner`, `timing_corner_c`, `cells`, `crosscheck_status`, `crosscheck_diff_c`, `crosscheck_tolerance_c`, `transient_peak_c` (with `transient_s`). `limits` can use the scalar ones (`thermal.t_max_c`, `thermal.rise_max_c`).

### Package study (`icflow thermal <file.yaml>`)

A standalone study of a stack of layers and blocks, without a chip build. Examples: `chip/examples/thermal_qfn/study.yaml` (a die in a QFN on a board) and `chip/examples/moe_product/thermal.yaml` (the package of `docs/moe-product.md`). Lengths in the file are mm or um as the key says; powers in W; temperatures in C.

| key | meaning, unit, default |
|---|---|
| `name`, `description` | text; `name` is required |
| `ambient_c`, `limit_c` | C; defaults 25 and 105 |
| `extent_mm` | `[x, y]` of the domain, mm, required |
| `grid` | `dx_mm` (lateral cell, default: chosen from `max_cells`), `z_cell_um` (default 200), `max_cells` (default 100000), `transient_max_cells` (default 20000), `crosscheck_max_cells` (default 12000), `crosscheck_transient_max_cells` (default 2000: the largest grid on which ngspice steps through the transient). The grid is coarsened until it fits |
| `materials` | name to `{k_w_mk, k_xy_w_mk, k_z_w_mk, cv_j_m3k, source}`: your own materials; `k_w_mk` sets both directions |
| `layers` | bottom to top. Each: `name`, `material`, `thickness_um` (required), `rect_mm` (the layer covers only this rectangle) with `fill` (material outside it, default air), `cells` (z cells, default from the thickness), overrides `k_w_mk`, `k_xy_w_mk`, `k_z_w_mk`, `cv_j_m3k` |
| `blocks` | rectangles in a layer. Each: `name`, `layer`, `rect_mm`, `power_w` (default 0) or `power_w_mm2`, `heat_at` (`volume` default, `top`, `bottom` of the layer), `material` (replaces the layer material inside), `limit_c` (default the study limit), `dx_mm` (finer cells inside), `profile` (list of `[time_s, factor]`, linear, scales `power_w` in the transient), `stack`, `source` (text), the same overrides |
| `stack` of a block | dies stacked from the bottom of the layer: elements `{name, thickness_um, material, power_w, limit_c}` or `{repeat: N, each: [elements]}` with `{n}` in the names (quote them in YAML); the element is `block.name` for limits and cases |
| `boundary` | `top`, `bottom`, `xmin`, `xmax`, `ymin`, `ymax`: lists of `{h_w_m2k}` (to the ambient), `{r_k_w}` (total K/W of the covered area to the ambient) or `{t_c}` (fixed temperature), each with an optional `rect_mm`. A face without an entry is adiabatic |
| `transient` | `duration_s`, `first_step_s` (default duration/1e5), `steps_per_octave` (default 4), `initial_c` (default ambient). Every block with power switches on at 0 with its `profile` |
| `cases` | named variants: `name`, `description`, `transient: false`, `blocks` and `layers` (pattern, as `fnmatch` on block, `block.element` or layer names, to overrides: `power_w`, `limit_c`, `k_w_mk` ...), `boundary` (`"top[0]": {h_w_m2k: 50}`), `ambient_c` |
| `find_resistance` | the largest boundary resistance at which the limits are met: `face`, `entry` (default 0), `lo`, `hi` (K/W), `tol` (default 0.005 K/W), `cases`, `limits` (list of `{title, match, limit_c}`) |
| `report` | `groups` (`{title, match, limits_c}`: the hottest block matching) and `times_s` for the generated tables |

Materials (`icflow/thermal/materials.py`, with a source for each value): `silicon`, `copper`, `aluminium`, `aluminium_alloy`, `silicon_dioxide`, `air`, `mould_compound`, `tim`, `solder`, `underfill`, `die_attach_epoxy`, `fr4`, `organic_substrate`. A value tagged ESTIMATE in the file is a typical figure, not a datasheet value.

`icflow thermal study.yaml [--case NAME] [--no-crosscheck] [--out DIR] [--sync-note FILE.md]` writes `<study folder>/build/thermal/thermal.json` and `REPORT.md`. `--sync-note` rewrites the blocks `<!-- thermal:cases -->` ... `<!-- /thermal:cases -->` (and `transient`) of a markdown file with the generated tables. Exit code 0 PASS, 1 FAIL or UNVERIFIED, 2 ERROR.

### `formal`

```yaml
formal:
  equiv:                          # the RTL against the netlists (stage `equiv`)
    netlists: [synth, final]      # default: both. synth: after synthesis. final: after place and route.
    verifies: [R21]
```

```yaml
formal:
  tasks:                          # SymbiYosys properties on the RTL (stage `formal`)
    - name: uart_frame_prove      # unique, [A-Za-z_][A-Za-z0-9_.-]*
      mode: prove                 # prove (default): bounded check plus induction. bmc: bounded check. cover: reach every cover.
      depth: 12                   # steps; default 20
      files: [formal/props.sv]    # more files, read after `sources` (a wrapper with the properties); default none
      top: uart_tx                # the module to check; default: the chip top
      parameters: {CLKS_PER_BIT: 5}   # chparam on `top`, integers only
      timeout_s: 600              # default: the tool timeout of the flow
      verifies: [R22]
```

The properties are in the RTL under `` `ifdef FORMAL `` (the stage reads the files with Yosys `-formal`, which defines `FORMAL`; synthesis and simulation never define it) or in a file named in `files`. `equiv: true` is the same as `equiv: {}`.

Status of a task and what it means for a requirement:

| status | when | verifies a requirement |
|---|---|---|
| `proved` | `mode: prove` and the induction converged: true for every depth | yes |
| `bounded` | `mode: bmc` and no violation up to `depth` | yes (the project asked for a bounded claim) |
| `covered` | `mode: cover` and every cover statement is reachable | yes |
| `failed` | a counterexample (a `.vcd` trace is in the artifacts), or a cover not reached | FAIL |
| `unverified` | UNKNOWN or a timeout; a `prove` task whose induction did not converge (it ran a bounded check, which is not the claim) | stays UNVERIFIED |
| `error` | `sby` broke | stage `error` |

The stage `formal` runs after `sim` and before `fpga`; it needs only the RTL. Metrics: `tasks.<name>.{status, passed, mode, depth, detail}`, `tasks_run`, `tasks_failed`, `tasks_unverified`. The verdict says `formal inconclusive` when no task failed but one is unverified. Every file in `files` counts for the project hash. The engine is `smtbmc yices` (the only SMT solver of the image that sby can use; boolector, z3 and bitwuzla are missing). The stage `equiv` runs after `signoff` (it needs the final netlist). It passes only when every listed netlist is proved equal to the RTL. A netlist that differs, or that the check cannot decide, fails the stage; the verdict says `equiv failed` for the first and `equiv inconclusive` for the second. A requirement linked to `equiv` is verified only by a proof: a difference makes it FAIL, an inconclusive result leaves it UNVERIFIED. What the check proves and what it does not: `docs/chip-flow.md`, "Equivalence check".

Metrics: `netlists.<synth|final>.{status, passed, detail, points, unproven}` (`status` is `proved`, `failed`, `unverified` or `error`; `passed` is true, false or null), `netlists_compared`, `mismatches`, `unverified`.

`icflow equiv-selftest <proj> [--pdk p] [--per-kind n]` proves the check on your own netlists: it makes mutants (inverted gate, stuck signal, swapped flip-flop inputs) and exits 0 only when the true netlists are proved and no mutant is.

## requirements.yaml

Same shape as hwflow's:

```yaml
product: one line
requirements:
  - {id: R1, priority: must, verification: simulation, text: "...", acceptance: "..."}
```

`priority` is `must` (default), `should` or `could`. `verification` is optional: `simulation` (proved by the tests that name it), `limit` (by the limits that name it), `formal` (by formal tasks, the equivalence check or the FPGA stage that name it), or a manual method (`inspection`, `datasheet`, `analysis`, `test`) that needs `evidence: {status: pass|fail, artifact: <file in the project>}`. Without `verification`, the tests and limits that name the requirement decide. Unlike hwflow, an evidence record carries no design hash: it does not go stale when the project changes.

## Checks (`icflow check`)

Schema and unknown keys; `sources` match files (inside the project or the workspace folder); every `extra_sources` entry matches a file and its test has `level: rtl`; an `include` that is not found is a warning; `top` is defined in them (comments are ignored); every clock port is an input of `top`; every bench exists; every `verifies` id exists; test and limit names and requirement ids are unique; every `must` requirement has a test, a limit or a manual method with evidence (a `should` or `could` without one is a warning); `verification: simulation` has a test and `verification: limit` has a limit; `max_ir_drop_pct` is a number in (0, 100]; the target profile exists and its rules pass.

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
