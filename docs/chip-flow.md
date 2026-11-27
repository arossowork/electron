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

`docker run --rm --user <you> -e IIC_OSIC_TOOLS_QUIET=1 -v <project>:/project:ro -v <build/pdk>:/work -w <dir> <image> --skip <command>`. `--skip` must be the first argument after the image. Files written to `/work` belong to your user. A call that passes its timeout is killed by container name.

## Stages

The order is `check`, `sim`, `synth`, `pnr`, `sta`, `signoff`, `gds`. A stage ends in `pass`, `fail` or `error`. `fail`: the tool ran and the design violates something. The message says what and how many. `error`: the tool crashed, timed out or left an expected output out. The message keeps the last log lines and the log path. The run stops at the first stage that is not `pass`.

| stage | what runs | tool | passes when |
|---|---|---|---|
| `check` | schema, files, top module, one clock, links to requirements | none | no error |
| `sim` | every test with `level: rtl` | Icarus Verilog | each bench follows the PASS rule (`docs/chip-yaml.md`) |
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
| `RSZ_CORNERS` | the slowest corner (`max_ss`) of the run: from the profile's `STA_CORNERS` if it sets them, else the PDK's (`default_slow_corner`) | repair against the corner that fails |
| `LAYERS_RC` | the extracted capacitance per um on the layers the estimate uses, per RC corner (`nom_*`, `min_*`, `max_*`) | the estimate sees what the signoff extraction sees |
| `DESIGN_REPAIR_MAX_SLEW_PCT`, `DESIGN_REPAIR_MAX_CAP_PCT` | `sky130A`: 30 (LibreLane: 20); `gf180mcuD`: not set | with the settings above, 20 left one net of 0.879 ns (limit 0.75) on `rv32i_core` on `sky130A`, 30 left none; on `gf180mcuD` 20 left none and 30 left one clock net and a worse setup slack. The values tried, not fitted optima |
| `CTS_DISTANCE_BETWEEN_BUFFERS` | 100 um | a buffer on the clock tree every 100 um instead of the tool's choice (clock root: 0.316 pF to under 0.2 pF on `sky130A`) |
| `CTS_CLK_BUFFERS` | `gf180mcuD` only: `clkbuf_2`, `clkbuf_4` (the PDK also lists `clkbuf_8`) | the tool chose `clkbuf_8` (0.0113 pF input) as sink buffer and one clock net with eight of them had 0.2165 pF; without it none is over 0.2 pF |

Tried on `rv32i_core` on `sky130A` and not kept: `RSZ_CORNERS` alone (2659 to 1517 slew); 35 and 50 percent margins alone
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

The `config.json` is generated from `chip.yaml` (a target profile lays its own variables over it, see below): `DESIGN_NAME`, `VERILOG_FILES` (paths under `/project`), `CLOCK_PORT`, `CLOCK_PERIOD` (ns) and the die. A `die.utilization` becomes `FP_SIZING: relative` with `FP_CORE_UTIL` in percent; `width_um` and `height_um` become `FP_SIZING: absolute` with `DIE_AREA: [0, 0, w, h]`. LibreLane does not read the `PDK` environment variable: the PDK and the cell library go in with `-p` and `-s`.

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

Only Icarus is used. The other simulators in the tool image do not apply: GHDL and NVC simulate VHDL, `cvc_rv` is a circuit checker, and Verilator does not model specify-block delays.

### `--until` and the previous build

`icflow build --until <stage>` runs the stages up to `<stage>`. LibreLane starts its first slice with `--overwrite`, so the run directory of the earlier build is gone, and the later stages are no longer in it. icflow keeps their results from `status.json` only when both hold:

1. the project hash (sources, `chip.yaml`, tests) equals the stored one, and
2. every stage that was run again has the same status and the same metrics as in the stored build. The flow is deterministic, so the same inputs give the same results.

Kept stages carry `carried: true`; the report shows `[carried over from the previous build]` and no wall time. Otherwise the later stages are dropped and show as not run, and the verdict is FAIL (not PASS) because they are missing. The `runs/` step directories of the dropped or carried stages are not recovered; the files in `out/` stay.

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
