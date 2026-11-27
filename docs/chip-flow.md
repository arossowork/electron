# Chip flow (`icflow`)

`icflow` takes a digital design from RTL to a checked GDSII layout on an open-source PDK. Every step is deterministic and runs in one Docker image. No step calls an LLM or the network. The project files are in `docs/chip-yaml.md`.

```
uv run icflow doctor                         # docker works and the image is present
uv run icflow build chip/examples/counter8   # all stages; exit 0 only on PASS
uv run icflow build chip/examples/counter8 --pdk gf180mcuD
uv run icflow trace chip/examples/counter8   # requirement matrix
```

## Install

You need Docker and the tool image. The image is pinned by digest in `chip/src/icflow/settings.py`. It takes 16.7 GB on disk.

```
docker pull hpretl/iic-osic-tools@sha256:bc8a36ad88a3c9a8edf24cb4fa97141aaa570e1243be50b28eb90f980498e380
uv run icflow doctor
```

`doctor` prints the exact pull command when the image is missing. The image holds yosys 0.71, LibreLane v3.1.0.dev6, Icarus Verilog 14, Verilator 5.054, OpenROAD, Magic, Netgen and KLayout 0.30.14, and the PDKs `sky130A` and `gf180mcuD`. A build writes only under `build/<pdk>/`: the project folder is mounted read-only. `build/` is generated, you never edit it.

## How a tool call runs

`docker run --rm --user <you> -e IIC_OSIC_TOOLS_QUIET=1 -v <project>:/project:ro -v <build/pdk>:/work [-v <workspace>:/workspace:ro] -w <dir> <image> --skip <command>`. `--skip` must be the first argument after the image. The workspace mount (the parent of the project folder) is added only when the project uses a file of a sibling project folder; a file `../other/rtl/a.v` is then `/workspace/other/rtl/a.v`, while every path inside the project stays under `/project` and `{project}` in plusargs stays `/project` (`{workspace}` is `/workspace`). Both mounts are read-only, and the paths of `VERILOG_FILES`, the bench, the extra sources and the `-I` folders of the simulator are the container paths. Files written to `/work` belong to your user. A call that passes its timeout is killed by container name.

## Stages

The order is `check`, `sim`, `formal`, `fpga`, `synth`, `pnr`, `sta`, `thermal`, `spice`, `signoff`, `equiv`, `gds`; the five optional stages (`formal`, `fpga`, `thermal`, `spice`, `equiv`) run only when `chip.yaml` asks for them (the cheap ones that need only the RTL come early, the ones that read a layout result after it); see "Optional stages" in `docs/chip-yaml.md`. A stage ends in `pass`, `fail` or `error`. `fail`: the tool ran and the design violates something. The message says what and how many. `error`: the tool crashed, timed out or left an expected output out. The message keeps the last log lines and the log path. The run stops at the first stage that is not `pass`.

| stage | what runs | tool | passes when |
|---|---|---|---|
| `check` | schema, files, top module, one clock, links to requirements | none | no error |
| `sim` | every test with `level: rtl` | Icarus Verilog, Verilator (`simulator: verilator`) | each bench follows the PASS rule (`docs/chip-yaml.md`) |
| `synth` | lint, synthesis, unmapped-cell and netlist checks | Verilator, Yosys, LibreLane | the tool's checkers pass |
| `pnr` | floorplan, placement, clock tree, global and detailed routing, parasitics | OpenROAD, LibreLane | the flow finishes |
| `sta` | timing and electrical rules on the routed design with extracted parasitics, in every corner | OpenSTA in OpenROAD | setup and hold slack not negative, zero max-slew and max-capacitance violations, in every corner |
| `signoff` | GDS stream-out, XOR, DRC, LVS, antenna, then the gate-level tests (functional and `timing: sdf`) | Magic, KLayout, Netgen, Icarus Verilog | zero DRC, LVS, XOR and antenna violations; gate tests pass |
| `gds` | copy of the GDS, render and a manifest | none | the GDS exists and is not empty |

The built-in gates hold whatever the `limits` in `chip.yaml` say. Limits add requirements on top. The next section lists every gate.

### What blocks the verdict

| stage | built-in gate | metric | corners |
|---|---|---|---|
| `pnr` | no power grid violation | `pnr.power_grid_violations` (LibreLane `Checker.PowerGridViolations` stops the flow too) | the default corner |
| `sta` | no negative setup slack | `sta.setup_slack_ns` | every corner of the PDK, after parasitic extraction |
| `sta` | no negative hold slack | `sta.hold_slack_ns` | every corner |
| `sta` | zero max-slew violations | `sta.max_slew_violations` | every corner |
| `sta` | zero max-capacitance violations | `sta.max_cap_violations` | every corner |
| `sta` | IR drop of every power and ground net within `max_ir_drop_pct` (default 5 %) | `sta.ir_drop_violations` | the default corner |
| `signoff` | zero Magic DRC, KLayout DRC, LVS, XOR and antenna violations | see `docs/chip-yaml.md` | n/a |
| `signoff` | every gate-level test passes (a `timing: sdf` test: in every corner it runs) | `signoff.tests.<name>.passed` | see "Timing simulation" |

**Every corner.** `OpenROAD.STAPostPNR` runs after the parasitic extraction (`OpenROAD.RCX`, a SPEF per RC corner) and
analyses the nine corners of the PDK: the RC corners `min`, `nom`, `max` each with the library corners `tt`, `ss`, `ff`
(`sky130A`: `max_ss_100C_1v60` is the slowest, `min_ff_n40C_1v95` the fastest; `gf180mcuD`: `max_ss_125C_4v50` and
`min_ff_n40C_5v50`). The aggregate keys of the tool (`timing__setup__ws`, `timing__hold__ws`, ...) are the worst over those
corners; this was checked against the step's `summary.rpt` (the overall row equals the worst corner row, for example setup
16.827 ns = `max_ss_100C_1v60`, hold 0.148 ns = `min_ff_n40C_1v95` on `rv32i_core` on `sky130A`). The `sta` metrics also
hold `corners`, the table of every corner with its slack and violation counts, and the corner of each worst value
(`setup_slack_corner`, `hold_slack_corner`, `max_slew_corner`, `max_cap_corner`). The gates use the worst of the aggregate
and of the table, so a tool that under-reports its aggregate cannot hide a corner. `REPORT.md` shows the worst value and the
corner next to it (`max slew 2659 @ max_ss_100C_1v60`).

**Max fanout is a warning.** `sta.max_fanout_violations` is reported (a `warning:` message of the stage and in
`status.json`), but it never blocks the verdict: the limit is a guideline of the flow (`MAX_FANOUT_CONSTRAINT`, 10), not a
limit of a cell in the library, and the resizer's own fanout repair is the way to fix it. Add a `limits` entry on
`sta.max_fanout_violations` if a product wants it as a requirement.

**Why LibreLane's own checkers did not stop the flow.** `Checker.MaxSlewViolations` and `Checker.MaxCapViolations` read
the corners to check from `MAX_SLEW_VIOLATION_CORNERS` and `MAX_CAP_VIOLATION_CORNERS`. Both default to `[""]`, the
"match no corner" wildcard (`librelane/steps/checker.py`, class `TimingViolations`, `corner_override = [""]`), so by default the
checker only warns about violations in every corner and raises no error. `Checker.SetupViolations` and
`Checker.HoldViolations` default to `*`, or to the PDK's `TIMING_VIOLATION_CORNERS` (`gf180mcuD`: `*tt*`, the
typical corners only). The config icflow writes sets both max variables to `["*"]`, so the checkers stop the flow in the
`signoff` slice too, and icflow's own gates look at every corner already after `sta`.

**Why max-slew and max-cap violations appeared, and the repair settings.** Measured on `rv32i_core` (1058 flip-flops) on
the unmodified LibreLane flow: `sky130A` 2659 slew and 3 cap violations, `gf180mcuD` 375 and 106, all after the extraction
and only in the slow corners (`sky130A`: `max_ss` 2659, `nom_ss` 2169, `min_ss` 1590, the typical corners 57 to 99, the fast
ones 5). The STA reports show three things.

1. The nets are internal ones, not ports (the port constraints, `set_driving_cell` and `set_load`, are set). The largest
   group are nets of fanout 10 from `buf_1` or `buf_2` that carry the register-file write enables (773 sinks on the `DE`
   pin of `edfxtp` flip-flops); then long point-to-point nets from weak cells (`a21o_1`, `nor2b_1`, 270 to 640 um).
2. The resizer (`repair_design`, steps `OpenROAD.RepairDesignPostGPL` and after the clock tree) repaired in the default
   corner (`nom_tt`), where the same nets are fine, and with its own wire estimate. The estimate takes the capacitance
   of one routing layer from the tech LEF: 0.078 fF/um on `met2` of `sky130A`. The extracted wire has 0.188 fF/um
   (nominal; 0.167 min, 0.208 max RC): the sum of the `Wire capacitance` of `report_net` with the SPEF, over the 400
   longest nets, divided by their routed length. The estimate has no coupling and no detours. Example net: 0.0455 pF
   estimated, 0.1118 pF extracted, slew 0.36 ns estimated against 1.12 ns real. Nothing after the routing repairs again.
3. The clock root net (`clkbuf_0_clk`, 16 `clkbuf_16` loads) had 0.316 pF on `sky130A` and 0.42 pF on `gf180mcuD`, against the
   design limit of 0.2 pF (`MAX_CAPACITANCE_CONSTRAINT`); the clock tree builder does not know that limit.

`make_config` therefore adds three things for every project, from the data table `settings.PDKS` (every number has its
measurement in the comment there):

| LibreLane variable | value | why |
|---|---|---|
| `RSZ_CORNERS` | the slowest corner (`max_ss`) of the run: from the profile's `STA_CORNERS` if it sets them, else the PDK's (`default_slow_corner`); on `sky130A` also the fastest (`min_ff_n40C_1v95`, `default_fast_corner`) | slew and capacitance fail in the slow corner, hold in the fast one; with the slow corner alone the hold repair found "No hold violations" and `rv32i_pipe` kept 9 hold paths at -0.043 ns in `min_ff` (with both: 72 endpoints found, 69 hold buffers, hold +0.09 ns). Not on `gf180mcuD`: with both corners `uart_tx` kept 5 slew violations (4.06 ns, limit 3.0) that the slow corner alone repairs; the resizer's corner order is a Tcl hash order that the config cannot set |
| `LAYERS_RC` | the extracted capacitance per um on the layers the estimate uses, per RC corner (`nom_*`, `min_*`, `max_*`) | the estimate sees what the signoff extraction sees |
| `DESIGN_REPAIR_MAX_SLEW_PCT`, `DESIGN_REPAIR_MAX_CAP_PCT` | `sky130A`: 40 (LibreLane: 20); `gf180mcuD`: not set | with the settings above, 20 left one net of 0.879 ns (limit 0.75) on `rv32i_core` on `sky130A`, 30 left none; on `gf180mcuD` 20 left none and 30 left one clock net and a worse setup slack. The values tried, not fitted optima. On `rv32i_pipe` (22 ns) 30 left 4 to 9 slew nets and 50 left 6: at 50 the slew budget falls to 0.246 ns, which is 2.3 times the resistance of a single-size weak cell (`a222oi_1`) times a repeater's capacitance, and the resizer then leaves such nets unrepaired (`RSZ-0170`); 40 left none |
| `CTS_DISTANCE_BETWEEN_BUFFERS` | 100 um | a buffer on the clock tree every 100 um instead of the tool's choice (clock root: 0.316 pF to under 0.2 pF on `sky130A`) |
| `CTS_CLK_BUFFERS` | `gf180mcuD` only: `clkbuf_2`, `clkbuf_4` (the PDK also lists `clkbuf_8`) | the tool chose `clkbuf_8` (0.0113 pF input) as sink buffer and one clock net with eight of them had 0.2165 pF; without it none is over 0.2 pF |

Tried on `rv32i_pipe` on `sky130A` and not kept: `RUN_POST_GRT_DESIGN_REPAIR` with margin 30 (9 slew violations, as without it; a few nets are routed twice as long as the global route, 0.0626 pF extracted against 0.0251 pF estimated, and the repair after global routing cannot see that). Tried on `rv32i_core` on `sky130A` and not kept: `RSZ_CORNERS` alone (2659 to 1517 slew); 35 and 50 percent margins alone
(560 and 36 slew, the clock root remains); `RUN_POST_GRT_DESIGN_REPAIR` (28 and 15, global-route parasitics have no
coupling either); `MAX_FANOUT_CONSTRAINT` 6 (2766, worse); 80 percent margin (the die overflows, `DPL-0038`); `CTS_MAX_CAP`,
`CTS_SINK_CLUSTERING_SIZE` and `CTS_CLK_MAX_WIRE_LENGTH` (no change of the clock root). The remaining numbers per PDK are in
the example README.

**Tiny Tapeout on `gf180mcuD`.** The profile runs `gf180mcuD` with 3.3 V libraries and its own corners. There OpenROAD aborts (`Assertion '__n < this->size()' failed` in `sta::Table::findValueOrder2`) when the wire capacitance is raised above the PDK's own value, in `repair_design` of the slow corner and in the clock tree step (measured on `tt_counter`). `settings.PDKS` marks this (`repair_with_profile=False`): the settings above are not added in that case, and the slew and capacitance gates still judge every corner. Slew or capacitance violations of such a build are reported, not repaired.

**IR drop blocks the verdict.** `OpenROAD.IRDropReport` analyses each supply net (power and ground) at the default
corner (`nom_tt_025C_1v80` or `nom_tt_025C_5v00`) and writes `irdrop.rpt`. The `sta` stage divides the worst-case drop of
each net by the highest supply of the report and fails when any net is above `max_ir_drop_pct` of `chip.yaml` (default
5 %). The message names the net, the corner, the value and the limit. The `sta` metrics hold `ir_drop` (per net: supply,
worst and average drop in volts, the fraction, `ok`), `ir_drop_worst_v`, `ir_drop_worst_fraction`, `ir_drop_worst_net`,
`ir_drop_limit_pct` and `ir_drop_violations`; `REPORT.md` lists each net with `need <= 5 %: ok`. If the report is missing or
unreadable, the stage is an error (as for any missing metric of a blocking check), never a pass.

What it proves: the static drop of the power grid from the average current at one corner is within the limit. What it does
not prove: dynamic droop (the peak current of a clock edge, switching of many cells at once), other corners, the package
and bond wire, or the decoupling on the board.

### LibreLane slices

`synth`, `pnr`, `sta` and `signoff` are four calls of one LibreLane flow (`librelane -p <pdk> -s <library> --run-tag icflow -F <first> -T <last> config.json`). They share one run tag, and each starts from the state the previous one left. The step ids belong to this LibreLane version and live in one table, `SLICES` in `settings.py`:

| stage | first step | last step |
|---|---|---|
| `synth` | start of the flow (`Verilator.Lint`) | `Checker.NetlistAssignStatements` |
| `pnr` | `OpenROAD.CheckSDCFiles` | `OpenROAD.RCX` |
| `sta` | `OpenROAD.STAPostPNR` | `OpenROAD.IRDropReport` |
| `signoff` | `Magic.StreamOut` | end of the flow (`Misc.ReportManufacturability`) |

The `config.json` is generated from `chip.yaml` (a target profile lays its own variables over it, see below): `DESIGN_NAME`, `VERILOG_FILES` (container paths, under `/project` or `/workspace`), `VERILOG_INCLUDE_DIRS` (only when a source has an `` `include `` line), `CLOCK_PORT`, `CLOCK_PERIOD` (ns) and the die. A `die.utilization` becomes `FP_SIZING: relative` with `FP_CORE_UTIL` in percent; `width_um` and `height_um` become `FP_SIZING: absolute` with `DIE_AREA: [0, 0, w, h]`. LibreLane does not read the `PDK` environment variable: the PDK and the cell library go in with `-p` and `-s`.

### Metrics

After each slice the stage reads the metrics from the latest finished step of the run (`runs/icflow/<NN-step>/state_out.json`). They are cumulative. `final/metrics.json` exists only after the last slice, and the step state exists also after a partial or a failed slice. The full raw metrics are saved as `raw/<stage>.metrics.json`. The table from tool keys to the names that limits use is `METRICS` in `chip/src/icflow/tools/metrics.py`; the names are listed in `docs/chip-yaml.md`.

If the flow exits non-zero, the step that stopped it decides. A `Checker.*` step means the design violates a rule (`fail`). Any other step means the tool broke (`error`), and the metrics, which may come from an earlier step, are not used.

### Gate-level tests

After the LibreLane part of `signoff`, every test with `level: gate` is compiled with Icarus Verilog against `runs/icflow/final/nl/<top>.nl.v` (the final netlist, without power ports) and the Verilog models of the cells. The simulation is functional, with zero delay. The defines come from `PDKS` in `settings.py`: `sky130A` takes `-DFUNCTIONAL -DUNIT_DELAY=`, `gf180mcuD` takes `-DFUNCTIONAL` (without it the models do not compile in Icarus).

### Timing simulation (`timing: sdf`)

A test with `timing: sdf` (needs `level: gate`) runs the final routed netlist with the PDK timing models, annotated with the post-extraction SDF of a corner (`runs/icflow/final/sdf/<corner>/`), at the clock period of `chip.yaml`. The default corners are the slowest and the fastest corner the flow analysed (found by name among the run's `final/sdf/` folders: `max_ss_*` is the slowest, `min_ff_*` the fastest; there is no PDK table, so a profile that runs a PDK at other voltages works); `corners:` in the test names others. A corner name must be one the run produced. The test fails on a setup, hold, width or period violation, and on X or Z that the bench checks.

What the stage does, all found by running Icarus 14.0 on both PDKs:

- It compiles with `-gspecify -ginterconnect`. Without them Icarus prints `Omitting $sdf_annotate() since specify blocks and interconnects are being omitted` and the run is zero-delay. `-ginterconnect` adds the wire delays of the SDF.
- Icarus runs `$sdf_annotate` for the delays (IOPATH, INTERCONNECT), but it neither matches the `TIMINGCHECK` entries of the SDF (`Unable to match SETUP D -> CLK`) nor runs the `$setuphold` of the sky130 flop models (it skips delayed-signal checks). icflow therefore reads `SETUP`, `HOLD`, `SETUPHOLD`, `RECOVERY`, `REMOVAL`, `RECREM`, `WIDTH` and `PERIOD` from the SDF itself and writes its own checker modules (`icflow_tc_window`, `icflow_tc_width`) into `sim/<test>/<corner>/icflow_sdf_checks.v`. A violation is a data change with `tc - setup < td < tc + hold`, using the largest of the min:typ:max values. A violation prints `ICFLOW_TIMING_VIOLATION` and fails the test. Conditional (`COND`) checks are not supported and are counted in `unsupported_checks` of the test metrics.
- gf180mcuD: the model library does not compile in Icarus (`sorry: ifnone with an edge-sensitive path is not supported`, 120 statements). A copy under `build/<pdk>/sim/models/` has these statements cut (`sdf_model_notes` in the signoff metrics says how many).
- gf180mcuD limit: some cells (`xor2`) have duplicate unconditional IOPATH entries that Icarus cannot match (`Unable to match ModPath A1 -> Z`). These arcs keep the model delay of 1.0 ns, which is pessimistic. The number is in `annotation.unmatched_paths` of the test metrics.
- The bench gets `ICFLOW_CLOCK_PERIOD_NS` as a define on every compile (functional and SDF). A bench that uses it for its clock and its watchdog tests the period that `chip.yaml` declares.

A `timing: sdf` test always runs in Icarus (`simulator: verilator` with `timing: sdf` is a `check` error). The other simulators in the tool image do not apply: GHDL and NVC simulate VHDL, `cvc_rv` is a circuit checker, and Verilator does not model specify-block delays (it is used for the functional tests, "Verilator" below).

### `--until` and the previous build

`icflow build --until <stage>` runs the stages up to `<stage>`. LibreLane starts its first slice with `--overwrite`, so the run directory of the earlier build is gone, and the later stages are no longer in it. icflow keeps their results from `status.json` only when both hold:

1. the project hash (sources, `chip.yaml`, tests) equals the stored one, and
2. every stage that was run again has the same status and the same metrics as in the stored build. The flow is deterministic, so the same inputs give the same results.

Kept stages carry `carried: true`; the report shows `[carried over from the previous build]` and no wall time. Otherwise the later stages are dropped and show as not run, and the verdict is FAIL (not PASS) because they are missing. The `runs/` step directories of the dropped or carried stages are not recovered; the files in `out/` stay.
## Verilator

A test with `simulator: verilator` runs through `chip/src/icflow/tools/verilator.py` instead of Icarus: `verilator --binary --timing --top-module <bench top> -Mdir obj -o simv -CFLAGS -O2 -j 2 ...`, then `obj/simv +<plusargs>`. The bench top is the one module of the bench file that no other module of the file instantiates. The verdict is the one of Icarus (exit code 0, a line `PASS`, no line starting with `FAIL`). Logs are in `sim/<test>/` (`compile.log`, `run.log`, and `timing.json` with the wall seconds of the build and of the run; they are not in `status.json`, because they change from run to run).

Gate-level tests on Verilator load the PDK cell models too. Those files are not the project's: icflow writes `sim/<test>/waive.vlt`, which switches the lint warnings off in them, so only the project's own code is linted strictly. Checked by real builds: `uart_tx` RTL test on `sky130A`, `counter8` gate-level test on `gf180mcuD` (the models raise `MULTIDRIVEN` and `IMPLICIT` warnings without the waiver).

What it proves and does not prove: the same test passes on a second, independent simulator, 2-state. That finds simulator-dependent behaviour in the RTL (races, uninitialized state that Icarus shows as `x` and Verilator shows as 0 are *not* found: the 2-state semantics hide them). It does not prove more than the bench checks.

Measured on the pinned image (shared machine, load 20 to 25, so read the ratios, not the seconds). The test is `rv32i_core` with its own bench, three bus modes, RTL level:

| workload | simulator | build | run | total | result |
|---|---|---|---|---|---|
| 40 ISA programs + directed tests (`rv32i_rtl`, 26 k cycles in mode 0) | Icarus | not split | not split | 7.1 s | PASS |
| | Verilator | 21.6 s | 0.7 s | 22.3 s | PASS |
| long program `fw/long` (`rv32i_long`, 390 k instructions, 840 k cycles in mode 0) | Icarus | not split | not split | 135.3 s | PASS |
| | Verilator | 24.6 s | 3.0 s | 27.6 s | PASS |

Icarus wall time is the whole call (compile and run, not split). Verilator is slower than Icarus on a short test (the C++ build dominates) and on the long one its run takes 3.0 s against at most 135.3 s: at least 45 times faster on the run, 4.9 times including the build. The break-even is at about 25 s of Icarus time. The example runs both simulators on the short suite (`rv32i_rtl_verilator`) and the long program on Verilator only (`rv32i_long_verilator`). The program is `fw/long/loop.S`; `fw/long/build.sh` rebuilds its hex file and the expected checksum comes from a Python model of the loop (noted in the script).

## Optional stage: FPGA bitstream (`fpga`)

A project with an `fpga:` key (`docs/chip-yaml.md`) gets a stage that builds a Lattice ECP5 bitstream from the same RTL: `yosys -p "read_verilog -sv ...; synth_ecp5 -top <top> -json"`, then `nextpnr-ecp5 --<device> --package <p> --speed <s> --json ... --lpf ... --freq <MHz> --seed 1 --timing-allow-fail --report`, then `ecppack`. All three are in the pinned image (nextpnr 0.11.1). The stage never needs a board. It judges timing itself (`--timing-allow-fail` keeps the report and the bitstream of a design that misses its clock, so the numbers are real). The seed is fixed: the same project gives the same numbers.

What it proves: the RTL maps to ECP5 primitives, fits the device, routes, reaches the clock target with nextpnr's timing model, and packs. It does not prove that the bitstream works on a board: the pins you give are not checked against any board, and the stage runs no simulation of the placed design.

Output in `build/<pdk>/fpga/`: `design.json` (Yosys netlist), `pins.lpf` (generated from `pins`), `design.config`, `design.bit`, `report.json` (nextpnr utilisation and fmax), `synth.log`, `nextpnr.log`, `result.json` (sha256 of the bitstream). It does not depend on the PDK: the stage ran identically with `--pdk sky130A` and `--pdk gf180mcuD`.

Measured (ECP5 LFE5U-25F, CABGA256, speed 6, seed 1, pins from the example `chip.yaml` or LPF; the pin sites are an example assignment):

| project | LUT4 slices | flip-flops | block RAM | fmax | target | fits |
|---|---|---|---|---|---|---|
| `counter8` | 13 | 8 | 0 | 371 MHz | 50 MHz | yes |
| `uart_tx` | 77 | 30 | 0 | 233 MHz | 50 MHz | yes |
| `rv32i_core` | 3810 of 24288 | 1058 | 0 (the register file is in flip-flops and LUTs) | 49.1 MHz | 20 MHz | yes |

Failure paths checked on the real tools: a design of 29001 flip-flops and 38570 LUT4 (the 25k device has 24288) fails with nextpnr's `Unable to place cell` and the Yosys numbers; an unknown package (`CABGA999`) fails with nextpnr's message; `freq_mhz: 500` on `counter8` fails with `timing not met: 384.76 MHz reached, 500 MHz needed`; a port without a pin fails before nextpnr runs.

## Optional stage: thermal analysis (`thermal`)

A project with a `thermal:` key (`docs/chip-yaml.md`) gets a stage that computes the temperature of the die from the power that `sta` reports, and a standalone command, `icflow thermal <study.yaml>`, solves the same model for a package without a chip (a stack of dies, a lid, a heat sink). Both use the code in `icflow/thermal/`, which does no place and route and calls no LLM.

### Where it sits and what it reads

It runs after `sta` because it needs the placed design and the power report, and before `spice`. `icflow thermal <project>` runs only this stage on the existing build (`run_stage_on_build`): the other stages keep their results, the status is rebuilt, and a stored thermal result is reused as long as the `thermal:` key and the build it was made from are unchanged. It reads, from `build/<pdk>/runs/icflow/`:

1. the DEF of the placed design: die area and the place of every instance;
2. `*-openroad-stapostpnr/<corner>/power.rpt`: power per group (sequential, combinational, clock, macro, pad) of each analysed corner; `power_corner: worst` takes the corner with the highest total, and `power_scale` multiplies it. The report has no power per instance, so a group's power is shared equally among its instances (fill, tap and decap cells get none): the map shows where the cells are, not which switch more;
3. `resolved.json` and the tech LEF: the corners (their names give the temperature) and the metal thicknesses, reduced to one effective interconnect layer (`beol_metal_fraction`, `beol_via_fraction`; a few micrometres thick, so the assumption changes the result by thousandths of a kelvin per watt);
4. the package and the cooling of the `thermal:` key (wirebond: die attach, pad, board side; flip chip: bumps, substrate).

Output: `build/<pdk>/thermal/thermal.json` (schema 1: temperature maps per layer, maximum and average, the hotspot, per-block numbers, the optional power-on transient, the cross-check), `REPORT.md`, `crosscheck/` (the ngspice decks). `thermal.json` for a study is in `<study folder>/build/thermal/`. The stage adds `t_max_c`, `limit_c`, `total_power_w` and the cross-check difference to `status.json` and `REPORT.md`.

### What blocks the verdict

- The hottest cell above `max_junction_c` (default 105 C, the junction limit of commercial and industrial silicon): fail.
- The hottest cell above the highest temperature that the timing corners assume (read from the corner names, 100 C for `nom_ss_100C_1v60`) with `corner_check: block` (the default): fail, because the timing signoff of `sta` does not cover a hotter junction. `warn` only reports it; `off` skips it. A chip in a hot product sets the ambient and the cooling, and if the junction is above the corner, the corner must be re-run, not the check switched off.
- The two methods disagree beyond the tolerance (0.5 % of the rise for the steady state, 1 % for the transient): fail.
- The cross-check did not run (no docker): the verdict is UNVERIFIED, the stage fails with `unverified` (the engine words it as inconclusive, like any stage with a missing second method). `crosscheck: false` is the explicit opt-out: the verdict follows the first method and `thermal.json` says `skipped`.
- A missing input or a broken tool: error.

### The two methods

1. A finite-volume solver for 3D heat conduction (`solver.py`): cell-centred cells on a graded grid, harmonic-mean conductances between cells, steady state by a sparse LU factorization, transient by implicit BDF2 with growing steps. Closed-form tests run in the fast tier: a 1D slab, series resistance, the RC step response of a lumped body, energy balance (heat out equals power in to 1e-6), grid refinement and symmetry.
2. The same model as a thermal RC network in ngspice (`rcnet.py`, V is K, A is W, R is K/W, C is J/K), assembled by separate code, `.op` for the steady state and `.tran` for the power-on, on a coarser grid (at most 12000 cells for the steady state). It compares the maximum and probe points of the finite-volume solution on that grid. It runs in the pinned image. ngspice needs milliseconds per node and step, so the transient is compared on a grid of at most 2000 cells (`crosscheck_transient_max_cells`; about a minute for 1400 cells), and for a study with cases only in the first case that has a transient. When the layers need more cells than that, the transient is not compared (`transient_status: not_run` in `thermal.json`, with the reason), the steady state is, and the transient rests on the closed-form tests. The time step of the transient (`steps_per_octave`, default 4) sets its accuracy: 3 per octave leaves about 1 % of the rise against 8 per octave, and the cross-check fails a step that is too coarse.

The two share the idea of the model (a conduction network), so they can catch assembly, boundary and solver errors but not a wrong material or a wrong power. That is what the inputs and their tags are for.

### Why an own solver

Open-source thermal tools exist: HotSpot (compact RC model of a die and package, widely used for architecture studies), 3D-ICE (transient 3D conduction with microchannel cooling for stacked ICs), PACT (full-chip RC thermal simulation, steady and transient) and Elmer (a general finite-element suite with a heat equation solver). None is in the pinned image, they differ in input formats, and the stage needs the placed design and a package description from `chip.yaml` and a study file turned into a model in one step. The solver is about a thousand lines and is checked against closed forms and a second method; a general FEM code would be more than needed. **No comparison with HotSpot, 3D-ICE, PACT or Elmer was done**; adding one needs a pinned download and its own tests.

### Model limits

Conduction only: no airflow, no radiation; the cooler is a convection coefficient or a thermal resistance to the ambient that you give. The power is one corner of the `sta` report with the default switching activity (not a measurement), shared by instance counts; leakage rises with temperature and is not fed back, so a die near its limit is optimistic. The interconnect is one effective layer; package layers are effective layers with a stated conductivity; bond wires, board traces and package leads are not modelled. Where a value has no source in the study it is tagged `ESTIMATE` in the file.

### Measured on the examples

Run from the existing builds, with `thermal:` added to `uart_tx` (die 0.4 mm square in the default QFN) and `rv32i_pipe` (die 2 mm square). The rises are small because the designs dissipate 0.17 mW and 11.5 mW:

| design | power | rise of the hottest cell | cross-check difference |
|---|---|---|---|
| `uart_tx` | 0.174 mW | 0.08 K | 4e-14 C |
| `rv32i_pipe` | 11.5 mW | 0.85 K | 7e-13 C |

## Optional stage: SPICE against STA (`spice`)

A project with a `spice:` key (`docs/chip-yaml.md`) gets a stage that takes the worst timing paths of the routed design, simulates each one in SPICE, and puts the SPICE delay next to the delay of OpenSTA. It does not replace STA. It answers one question: is the delay that the liberty tables give for these paths about what the transistors do?

### What it runs

1. `sta` (OpenSTA, from the image) reads the final netlist, the SDC and the SPEF of the typical corner (`nom_tt_025C_1v80` for sky130A, `nom_tt_025C_5v00` for gf180mcuD, the flow's default corner), picks the N worst setup paths (one per endpoint) and the worst hold path, prints each as a `report_checks` listing, and writes a SPICE netlist of each with `write_path_spice`. The netlist has the clock path from the clock port, the cells of the path as subcircuits of the PDK, the other cells on the nets as loads with their inputs held at the level that lets the path switch, and the parasitics of the nets as RC networks from the SPEF.
2. ngspice simulates it with the PDK device models (`tt` for sky130A, `typical` for gf180mcuD). Two at a time.
3. The SPICE delay is the time from the 50 % point of the first pin of the path (the clock or input port) to the 50 % point of the endpoint, each in the direction of its transition. The STA delay is the same interval in the OpenSTA report. Both start at the same pin, so the clock tree, the clock-to-output delay and the logic are all inside.

Two things needed work, and they are done in `icflow/tools/spicepath.py`:

- OpenSTA's reader of cell subcircuits takes the last word of a line as the subcircuit name; the PDK files end device lines with `w=... l=...`. The copy that OpenSTA reads has the parameters removed and the transistor models defined empty; the netlist that ngspice reads has the original definitions back.
- A flip-flop has two stable states, and OpenSTA writes no initial state, so a naive run can start in the state where nothing switches (it did: `counter8` showed no transition on three of four paths). For a path launched by a flip-flop the deck now has a pre-roll: D starts at the opposite level, a first clock pulse loads it, D moves to the value OpenSTA chose, and the second edge is the one measured.

### What it reads from `sta` (assumptions)

The stage reads only the run directory `build/<pdk>/runs/icflow/` that the flow leaves behind, and none of the code, metrics or reports of the `sta` stage. If the flow's layout changes, these are the things to check:

1. `resolved.json` with the keys `DEFAULT_CORNER`, `CELL_LIBS` (corner pattern to liberty files), `CELL_SPICE_MODELS`, `PDK_ROOT`, `VDD_PIN`, `GND_PIN`.
2. A directory `*-openroad-stapostpnr` (proof that `sta` ran; its content is not read).
3. `final/nl/<top>.nl.v`, `final/sdc/<top>.sdc` and `final/spef/<c>/<top>.<c>.spef`, where `<c>` is the first word of `DEFAULT_CORNER` (`nom`).
4. The default corner is a typical one (`_tt_` in its name). Another corner is an error, because the device models used are typical.

Output in `build/<pdk>/spice/`: `paths.tcl`, `sta.log` (the reports), `p<n>.run.sp` (the deck of path n), `p<n>.log`, `results.json`.

### Measured

Four paths per project (3 setup, 1 hold), `counter8` and `uart_tx`, both PDKs, real tools. Error is (SPICE - STA) / STA.

| project | PDK | STA delay | SPICE delay | error |
|---|---|---|---|---|
| `counter8` | sky130A | 0.77 to 0.99 ns | 0.52 to 0.58 ns | -34 % to -43 % |
| `uart_tx` | sky130A | 0.80 to 1.81 ns | 0.54 to 1.27 ns | -28 % to -37 % |
| `counter8` | gf180mcuD | 1.61 to 2.58 ns | 0.97 to 1.02 ns | -39 % to -62 % |
| `uart_tx` | gf180mcuD | 1.58 to 3.92 ns | 0.97 to 2.01 ns | -36 % to -52 % |

Time: 35 to 85 s for four paths on a machine at a load of 10 to 30.

SPICE is always faster, by a third to a half. This is a property of the inputs, not noise: the cell netlists in both PDKs (`sky130_fd_sc_hd.spice`, `gf180mcu_fd_sc_mcu7t5v0.spice`) have no resistors or capacitors (no line starting with R or C in either file) and the PDKs ship no extracted version with parasitics, while the liberty tables were characterised on extracted cells. The wires between the cells are in the SPICE netlist (from the SPEF); the inside of each cell is not. So the numbers say that SPICE and STA agree on the shape (every path of one project is off by a similar amount, and the order of the paths is the same) and that the absolute error of this method is tens of percent. Do not set `max_error_pct` below the measured range of your PDK; a limit of about 60 % catches a path that is wrong by a lot more than the systematic offset, and `error_spread_pct` (largest minus smallest signed error: 9 to 22 points in the table) is the better number to watch for a regression. Which limit the project wants is an open decision.

### Why not the whole chip

SPICE solves the circuit equations of every transistor at every time step. A routed block has tens of thousands of cells and hundreds of thousands of transistors, and the parasitic network of every net on top. One path of about 10 stages, with a few dozen load cells, 4 ns of simulated time and a 5 ps maximum step, took 40 to 80 s in ngspice with BSIM models here. The cost grows with the number of devices (faster than linearly, because of the matrix solve) and with the number of simulated cycles. A chip test (`rv32i_core` runs about 800000 cycles of its long test) is a million times longer than a path. Besides time, memory and convergence problems, a full-chip run needs input vectors that exercise the critical paths, an initial state for every flip-flop, and the parasitics inside the cells, which the PDKs do not give. And the result would be waveforms, not a verdict. This stage checks a bounded set of paths, which is what SPICE can do here. Full-chip SPICE is not feasible with this flow, and the stage does not pretend to be it.

## Optional stage: formal properties (`formal`)

A project with `formal.tasks` (`docs/chip-yaml.md`) gets a stage that runs SymbiYosys (`sby -f -d <dir> <task>.sby`) once per task, on the RTL only. For each task the stage writes `build/<pdk>/formal/<task>/<task>.sby` (the `read_verilog -formal -sv` lines, the `chparam` lines and `prep -top`), runs it, and keeps the log and the counterexample traces. The engine is `smtbmc yices`.

The result of a task comes from the exit code of `sby` (PASS 0, FAIL 2, UNKNOWN 4, TIMEOUT 8, ERROR 16) and its log. A zero exit without the PASS line (and, for `prove`, the proof line) in the log is an `error`, not a pass. Three results stay apart:

- `proved`: `mode: prove`, the base case holds to `depth` and the induction step holds. True for every cycle.
- `bounded`: `mode: bmc`. No violation in the first `depth` steps. A claim about those steps, not a proof, and only asked for when the project names `mode: bmc`.
- `unverified`: a `prove` task where the base case passed but the induction step failed (sby says UNKNOWN), or a timeout. The stage fails and the message says "bounded to depth N, but the induction did not converge: not a proof". It is never reported as `bounded` or `proved`. A requirement that depends on it is UNVERIFIED.

Cover tasks (`mode: cover`) show that the properties are not vacuous: they must reach a state where the property has something to say (a whole frame sent, the counter at 16).

### The properties of the examples

`uart_tx` (in `rtl/uart_tx.v`, under `` `ifdef FORMAL ``). The frame is specified by what the pins do, with a shadow model that counts cycles from the accepted start pulse and keeps the byte it latched: `busy` is high for exactly `10 * CLKS_PER_BIT` cycles; `tx` is 0 for the start bit, then the 8 data bits least significant first, then 1 for the stop bit; `tx` is 1 when idle; after a reset the transmitter is idle; a start pulse while busy is ignored (the shadow model only latches a byte when it is idle). Relations between the state, the counters and the shift register (the invariants) make the induction go through. Tasks: `uart_frame_prove` (induction at the real `CLKS_PER_BIT` 434, depth 12: converges, about 2 s), `uart_frame_bmc` (`CLKS_PER_BIT` 5, depth 90: two frames, about 15 s) and `uart_frame_cover` (a whole frame is reachable).

`counter8` (in `formal/counter8_props.sv`, a wrapper around the unchanged RTL, so it shows the `files` and `top` keys). After a reset the count is 0 (reset wins over enable); without enable it holds; with enable it counts up by one; from 255 it wraps to 0. Proved by induction at depth 4 in about 1 s. `counter8_reach` covers the count reaching 16.

Evidence that the properties are not vacuous: broken copies of the RTL (the real tools, `chip/tests/test_icflow_formal_slow.py`):

| example | change to the RTL | result |
|---|---|---|
| `counter8` | counts by 2 instead of 1 | `counter8_props` failed |
| `counter8` | enable wins over reset | `counter8_props` failed |
| `counter8` | counts even without enable | `counter8_props` failed |
| `uart_tx` | the next data bit comes from `shreg[2]` | `uart_frame_bmc` failed; `uart_frame_prove` unverified (the base case to depth 12 cannot see a fault 40 cycles into the frame, and the induction step fails: not a proof) |
| `uart_tx` | a frame ends one bit early | same as above |
| `uart_tx` | a start pulse with data 0x55 is ignored | `uart_frame_prove` and `uart_frame_bmc` failed |

The `uart_tx` rows show why both task kinds are in the example: a deliberately shallow `prove` task is never taken for a pass, and the `bmc` task finds the fault.

### riscv-formal for `rv32i_core`: evaluated, not implemented

[riscv-formal](https://github.com/YosysHQ/riscv-formal) checks a core through the RVFI trace port. I read its documentation and the configurations of its example cores (`nerv`, `picorv32`; the repository was cloned into an empty directory outside the package and nothing from it was run). What it needs, and why it does not fit here:

1. **An RVFI port on the core.** About 25 output signals per retired instruction: `rvfi_valid`, `order`, `insn`, `trap`, `halt`, `intr`, `mode`, `ixl`, `rs1_addr`, `rs2_addr`, `rs1_rdata`, `rs2_rdata`, `rd_addr`, `rd_wdata`, `pc_rdata`, `pc_wdata`, `mem_addr`, `mem_rmask`, `mem_wmask`, `mem_rdata`, `mem_wdata`. `rv32i_core` is multi-cycle (FETCH, EXEC, MEM), so the operands and the memory result must be held until the retire cycle. This is an RTL change under `` `ifdef RISCV_FORMAL `` (an estimate: 100 to 150 lines) plus a wrapper `wrapper.sv` that drives the valid/ready bus with free inputs and the protocol assumptions of `README.md`.
2. **A `checks.cfg`** (`isa rv32i`, a `[depth]` table, `solver yices`) and the repository script `checks/genchecks.py`, which writes one `.sby` job per check: one `insn_*` check per instruction (37 for RV32I), and `reg`, `pc_fwd`, `pc_bwd`, `causal`, `unique`, `liveness`, `ill` and `cover`. That is on the order of 100 jobs. The depth in the example configs is 10 to 30 steps (`nerv` insn 10, `picorv32` insn 20).
3. **Deviations to write down.** The core traps and stops (no `mtvec`, no CSRs), `fence` is a no-op, a branch target with bit 1 set traps. riscv-formal's `ill` and trap rules would have to be matched or waived one by one, with a reason.
4. **A solver.** riscv-formal's default is Boolector. The pinned image has no Boolector, Z3 or Bitwuzla; sby can use `yices` (`smtbmc`) or the `abc bmc3` engine.

Time, measured on one point: a bounded check of `rv32i_core` with a small property set (the trap is sticky, the bus is stable while valid and not ready, `mem_addr` is word aligned), written by hand with free bus inputs, `smtbmc yices`, no riscv-formal, on a machine at load 12 to 30. Step 7 started after 2.5 minutes, step 8 after 6.3 minutes, step 10 after 6.9 minutes, and the solver had not finished step 10 a minute later, when I stopped it (about 9 minutes in). The time per step jumps from seconds to minutes. The core has about 1000 flip-flops, most of them the register file. That is one property set at a depth that is half of what an `insn_*` check needs. riscv-formal needs about 100 such jobs, each at depth 10 to 25, so on this image the run time is hours to days (an extrapolation, not a measurement), against a limit of 40 minutes per command and one container at a time. Boolector is much faster on this kind of bit-vector problem; I did not measure it because it is not in the image.

So it is not implemented. The plan, in order:

1. Add the RVFI port and `wrapper.sv` to the example under `` `ifdef RISCV_FORMAL `` (no change to the synthesized design).
2. Run one `insn_addi` job and one `reg` job and record the time with `yices` and with `abc bmc3`. If one job needs more than about 20 minutes, stop here.
3. Add Boolector (or Bitwuzla) to the pinned image, with a new image digest, and repeat step 2. This is a change to the whole flow, so it is a decision for the project, not a part of this task.
4. Add a key `formal.riscv_formal: {config: formal/checks.cfg, solver: ..., timeout_s: ...}`. The stage runs `genchecks.py` from a pinned, reviewed copy of the repository in the project, runs the jobs one after the other, and records each check as a row of the formal metrics, so that each `insn_*` can be linked to a requirement. All of its results are bounded (BMC to the configured depth): `bounded`, never `proved`, and a timeout is `unverified`.

## Optional stage: equivalence check (`equiv`)

A project with `formal.equiv` (`docs/chip-yaml.md`) gets a stage that proves the netlists equal to the RTL with Yosys. It runs after `signoff`, because it needs the netlist after place and route. It checks two netlists: the one Yosys wrote (`synth`) and the final one from OpenROAD (`final`). For `final`, two proofs are chained: RTL equals `synth`, and `synth` equals `final`. Equal in both means equal end to end. (After place and route the net names change, but the instance names of the flip-flops stay, so the second proof can pair them. The RTL has no instance names, so the first proof pairs by register name.)

### Method

Both sides are reduced to single-bit flip-flops and simple gates (`proc`, `flatten`, `splitnets`, `dffunmap`, `async2sync`, `techmap`). The netlist side reads the Liberty file of the cell library (`read_liberty ... -setattr liberty_cell`) so every standard cell has its function. Tap, fill, decap and other physical-only cells have no function and no connection and are removed first.

1. The check pairs the flip-flops one to one by the name of the net they drive. Ports that differ in name or width, or a flip-flop that is not clocked directly by the clock port, give `failed` at once. Flip-flops that cannot be paired (a re-encoded state machine, a merged or duplicated register) give `unverified`.
2. Method A: Yosys `equiv_make`, `equiv_simple -seq 5`, `equiv_induct -seq 5`, `equiv_status`.
3. Method B, the cut miter: every paired flip-flop is cut out of both designs (its Q net becomes an input, its D net an output), a miter compares all outputs and all D nets, and a SAT solver proves the miter cannot differ. With every state bit cut, the proof is about the combinational logic only, and the pairing of step 1 is what makes that enough: equal next-state logic on equal state, plus equal outputs, means equal sequential behaviour from the same reset state.

The verdict is `proved` only when both methods agree that the designs are equal. If method B finds a counterexample the result is `failed`. If either method does not finish, or they disagree, it is `unverified`. The stage fails on `failed` and on `unverified` (the message says which; the verdict says `equiv inconclusive` when nothing differs but something is not proved). A requirement linked to the stage is never verified by an inconclusive result.

Why two methods: an earlier trial with `eqy` gave a false PASS on a mutant, and the same happened here with method A alone. `equiv_make` drops a pair of wires when the gate side becomes a constant, so a netlist with a gate output stuck at 1 was reported equal (`uart_tx`, `gf180mcuD`, final netlist, found by an independent SAT run). The cut miter has no such blind spot: it compares every state input and output directly.

### What it does not prove

- The clock network. Clock buffers and the clock tree are not logic; the check demands that every flip-flop is clocked directly by the clock port (after flattening) and says so otherwise. A fault inside the clock tree is not found.
- Initial state and reset. The proof is the same next-state logic on the same state; it does not show that two designs reach the same state from power-up.
- Re-encoded or retimed registers. With no one-to-one pairing there is no verdict (`unverified`). The check never guesses a pairing.
- Falling-edge flip-flops, latches and multiple clocks: reported as not supported.
- Timing, power, and the physical correctness of the layout (`sta` and `signoff` do those).

### The method is only accepted with mutants

`icflow equiv-selftest <proj>` takes a true netlist and makes mutants of it (text edits of the structural Verilog, on logic cells only, never on clock or filler cells): `inverted` (a gate output inverted), `stuck` (a gate output tied to 0 or to 1), `swapped` (the D inputs of two flip-flops exchanged). It runs the same check on each mutant and on the true netlist. It exits 0 only when the true netlist is proved and no mutant is proved. A check that passes one mutant is not accepted; the result is `NOT ACCEPTED` and the file `build/<pdk>/equiv/selftest.json` lists the mutant.

Measured with 4 mutants per kind (12 per netlist, deterministic: the same netlist always gives the same mutants), real tools, both netlists of each project:

| project | PDK | netlist | true netlist | mutants not proved | difference found (`failed`) |
|---|---|---|---|---|---|
| `counter8` | sky130A | synth | proved | 12 of 12 | 12 |
| `counter8` | sky130A | final | proved | 12 of 12 | 12 |
| `counter8` | gf180mcuD | synth | proved | 12 of 12 | 12 |
| `counter8` | gf180mcuD | final | proved | 12 of 12 | 12 |
| `uart_tx` | sky130A | synth | proved | 12 of 12 | 12 |
| `uart_tx` | sky130A | final | proved | 12 of 12 | 12 |
| `uart_tx` | gf180mcuD | synth | proved | 12 of 12 | 11 (1 `unverified`) |
| `uart_tx` | gf180mcuD | final | proved | 12 of 12 | 12 |

"Not proved" is what the requirement needs (the stage fails on it). "Difference found" means the check also proved that the netlist differs. On `uart_tx` for `gf180mcuD` one mutant of the synthesized netlist was left `unverified` because the flip-flop pairing failed after the fault removed a net name: the result is a stage FAIL, never a pass. A selftest of both netlists (about 50 checks) took 60 to 130 s per project and PDK on a loaded machine, so one check takes a few seconds for these two designs. `rv32i_core` (1058 flip-flops) has no `formal.equiv` key in its example: its netlist equivalence was not measured in this version, because that needs a synthesized netlist and its full flow was out of budget.

Output in `build/<pdk>/equiv/<netlist>/`: `prepare.ys`, `equiv.ys` and their logs, `gold.json`, `gate.json`, the RTLIL of both sides (`*_x.il` with the flip-flops named by pair, `*_c.il` cut). `equiv/selftest.json` and `equiv/mutants/` come from `equiv-selftest`.

## Outputs

All under `build/<pdk>/`:

| path | content |
|---|---|
| `status.json`, `REPORT.md` | every stage, metrics, messages, whole seconds per stage, requirement summary, verdict |
| `config.json` | the LibreLane config |
| `logs/<stage>.log` | tool output of the stage |
| `raw/<stage>.metrics.json` | all tool metrics at the end of the stage |
| `sim/<test>/` | compile and run logs of each test |
| `runs/icflow/` | the LibreLane run: step directories, reports, `final/` views |
| `out/<top>.gds`, `out/<top>.png`, `out/manifest.json` | the result. The manifest has the sha256 of the GDS, PDK, cell library, image digest, tool versions and the project hash |
| `out/tinytapeout/` | only with the profile `tinytapeout`: see "Target profile tinytapeout" |
| `tool_versions.json` | versions asked from the container once, cached per image |

`uv run icflow trace <proj>` lists every requirement as verified, failing or unverified. A requirement is done only when it is verified and the verdict is PASS.

## Target profile `tinytapeout`

A profile is data plus hooks (`icflow.core.profiles.Profile`): extra `check` rules, a die it fixes, LibreLane variables and read-only mounts, named checks after a stage, and extra outputs in `gds`. The core flow has no Tiny Tapeout special case. The Tiny Tapeout profile is the package `icflow/profiles/tinytapeout/`; its vendored data and the upstream commit and license are in `data/SOURCE.md` there (tt-support-tools `21568ef7dc77`, Apache License 2.0).

**What a pass means.** The project meets the Tiny Tapeout format and passes icflow's re-implementation of the checks listed below. It does not mean "accepted by Tiny Tapeout": their CI hardens with LibreLane 3.0.14 and runs the full precheck, our image has LibreLane 3.1.0.dev6, and the real submission still goes through their GitHub action.

### Generated configuration

The variables are the ones `tt-support-tools/project.py` `create_user_config` writes (`DESIGN_NAME`, `VERILOG_FILES`, `DIE_AREA` from `tile_sizes.yaml`, `FP_DEF_TEMPLATE`, `VDD_PIN: VPWR`, `GND_PIN: VGND`, `RT_MAX_LAYER`: `met4` or `Metal4`, and for `gf180mcuD` the tech extras of `tech.py`), merged over the template `src/config.json` of the Tiny Tapeout project template (density 60 %, margins, `FP_PDN_VPITCH`, no power rings, `MAGIC_WRITE_LEF_PINONLY`, ...) as `config_utils.override_config` does. `FP_DEF_TEMPLATE` is the vendored DEF of the tile, mounted read-only at `/profile/tinytapeout/def/`. Where icflow differs on purpose:

- The project's clock (`CLOCK_PORT`, `CLOCK_PERIOD`) replaces the template's `CLOCK_PERIOD: 20`; the template tells users to change that value.
- icflow's own signoff stays on. The template sets `RUN_KLAYOUT_XOR: 0` and `RUN_KLAYOUT_DRC: 0` to save time; the config writer forces `RUN_MAGIC_DRC`, `RUN_KLAYOUT_DRC`, `RUN_KLAYOUT_XOR` and `RUN_LVS` on after any profile (`SIGNOFF_SWITCHES` in `tools/librelane.py`). A violation is reported, not silenced.

Differences on LibreLane 3.1.0.dev6 (measured by running it):

- The `gf180mcuD` extras use 3.0 names. `LIB` is replaced by `CELL_LIBS`; `LIB_SYNTH`, `LIB_FASTEST`, `LIB_SLOWEST` are unknown keys and `VDD_PIN_VOLTAGE` "has been removed" (the voltage is read from the liberty files). The PDK of the image keeps its liberty files gzipped, so a path `...__tt_025C_3v30.lib` does not exist and the run stops while loading the config. `for_pinned_librelane` in `config.py` translates them: the same three 3.3 V corner libraries (`tt_025C_3v30`, `ss_125C_3v00`, `ff_n40C_3v60`), `DEFAULT_CORNER` and the nine `STA_CORNERS` stay, the libraries are the `.lib.gz` files and the four dropped keys are left out.
- `FP_PDN_MULTILAYER`, `FP_PDN_VPITCH`, `FP_IO_VLENGTH` and `FP_IO_HLENGTH` are deprecated names: LibreLane warns and applies them (`resolved.json` shows `PDN_MULTILAYER` false, `PDN_VPITCH` 38.87, `IO_PIN_*_LENGTH` 2). The names are kept as upstream writes them.

### `check` and the port contract

The `check` rules are in `docs/chip-yaml.md`. The port contract needs the elaborated design, so it runs in `synth`: the Yosys JSON header LibreLane writes (step `Yosys.JsonHeader`, the same `hierarchy -top; proc; write_json` view upstream reads in `check_ports`) must show exactly `input clk`, `input ena`, `input rst_n`, `input [7:0] ui_in`, `input [7:0] uio_in`, `output [7:0] uio_oe`, `output [7:0] uio_out`, `output [7:0] uo_out`. The message names what is missing, extra (power ports in the RTL are named as such), the wrong width or the wrong direction. Check name: `top-ports`.

### Signoff checks (re-implemented from `precheck/`)

Run after the `signoff` slice on `final/gds`, `final/lef` and `final/pnl` (the powered netlist). Plain Python: a small GDSII reader (`tools/gds.py`), LEF and DEF readers. Each is a named check in `signoff.profile_checks`, counted in `signoff.profile_violations`:

| check | what it does | upstream |
|---|---|---|
| `pin-check` | LEF origin (0, 0) and size equal the tile; every pin of the DEF template is in the LEF with the same layer and rectangle; no unexpected pin; `VGND` and `VPWR` (read as `VDPWR`) on the top metal, at least 1.2 um wide (`sky130A`) or 0.8 um (`gf180mcuD`), within 10 um of the bottom and top edge and inside the die; no overlapping or abutting pins; every LEF port lies in a shape of the pin layer (`met1-4.pin`, `Metal1-4_label`) of the top cell | `pin_check.py` `pin_check` |
| `power-pin-check` | the powered netlist and the LEF contain `VGND` and `VDPWR` (after reading `VPWR` as `VDPWR`), no `VAPWR`, every supply pin has `USE POWER` or `USE GROUND` | `precheck.py` `power_pin_check` |
| `forbidden-layers` | no shape on the fifth metal (`met5` drawing, pin, label; `Metal5`, `Metal5_Label`) | `precheck.py` `klayout_checks` |
| `top-cell-name` | the only top cell of the GDS is the top module | `precheck.py` `klayout_checks` |
| `cell-name-chars` | cell names use only `A-Z a-z 0-9 _ $ -` | `precheck.py` `cell_name_check` |

Simplifications against upstream: the shapes of a pin are merged only when they form a rectangle; the GDS pin test requires each corner of the port (1 nm inside) to lie in some shape of the pin layer, upstream merges the shapes first. Layer numbers (`met5` 72/20, 72/16, 72/5; `Metal5` 81/0, `Metal5_Label` 81/10; pin layers) are the ones of the PDK's KLayout layer properties, read in the image.

**Precheck items covered:** Pin check, Power pin check, the forbidden layer and the top macro name parts of "KLayout Checks", Cell name check; and from the Tiny Tapeout tools, the port check of `project.py` and the rules of `project_info.py` for the generated `info.yaml`.

**Precheck items NOT covered** (the real precheck still runs them): Magic DRC with the precheck's `magic_drc.tcl`; the KLayout FEOL, BEOL and offgrid decks (`sky130A`); the unified `gf180mcu.drc` run with `decks: all,-density,-antenna` and the separate antenna deck (`gf180mcuD`); "pin label overlapping drawing"; zero area; the prBoundary layer check of "KLayout Checks"; the Boundary check (bounding box of the top cell and the prBoundary rectangle against the die); the Layer check against the list of valid layers; urpm/nwell, hvtp/nwell and lvtn/nwell (`sky130A`); the analog pin check (void for a digital project); the Verilog syntax check of the powered netlist; the `.oas` conversion; the warning for fewer than 20 cells. icflow's own signoff (LibreLane's Magic DRC, KLayout DRC with the PDK deck, XOR, LVS, antenna) is on and zero on every Tiny Tapeout build, but it is not the same set of decks.

### VPWR and VDPWR

`VDD_PIN: VPWR` is LibreLane's name for the supply net of a digital design, on both PDKs: the power grid, the LEF pin and the powered netlist all call it `VPWR`, and the supply pins of the cells (`VPWR` and `VPB` on `sky130A`, `VDD` and `VNW` on `gf180mcuD`) are wired to it. `VDPWR` is the name the Tiny Tapeout shuttle uses for the digital core supply ("1.8V digital core voltage" in its analog spec). The precheck bridges the two: `power_pin_check` replaces the text `VPWR` by `VDPWR` in the netlist and the LEF before it looks for `VDPWR`, `pin_check` has `compat_pins = {"VPWR": "VDPWR"}`, and `project.py` `check_ports` renames a `VPWR` port to `VDPWR` before it counts ports. So there is no conflict: the flow writes `VPWR`, the precheck reads it as `VDPWR`, and icflow does the same. Writing both names in one design is an error in upstream.

### Outputs

`out/tinytapeout/` is shaped like the folder `create_tt_submission` builds: `<top>.gds`, `<top>.lef`, `<top>.v` (the powered netlist), `<top>.{nom,min,max}.spef`, `stats/metrics.csv`, `stats/synthesis-stats.txt`, `resolved.json`, `src/` (the sources, flat) and a generated `info.yaml` (`yaml_version: 6`; `clock_hz` is derived from the clock period; title, author, discord, language and the pin descriptions come from `target`). The `info.yaml` is checked against a re-implementation of the rules of `project_info.py` before it is written. Not written: the `.oas` copy (needs KLayout), `pdk.json` and `commit_id.json` (they describe the Tiny Tapeout CI run). `out/manifest.json` has a `profile` entry with the sha256 of each file and the meaning of a pass.

## Limits of this version

One clock. No macros, pads or IO placement control. Timing, DRC and LVS are the tool's defaults for the PDK. The only profile is `tinytapeout`: digital tiles (no `micro`, no analog pins, no `uses_vapwr`), the PDKs `sky130A` and `gf180mcuD`.

Timing simulation (`timing: sdf`) runs on Icarus Verilog only, with the limits in "Timing simulation": icflow's own setup, hold, width and period checks replace the ones Icarus cannot run, no conditional (`COND`) checks, and on `gf180mcuD` some `xor2` delays keep the model value. The repair settings of the slew and capacitance fix (`settings.PDKS`) are measured on one design, `rv32i_core`, and checked on the four others; they are not a proof for every design, and the gates after `sta` are what catches a design they do not fit. On `gf180mcuD` with the Tiny Tapeout profile the repair settings are not applied (OpenROAD aborts with them).
