# The generated schematic

`hwflow build` writes `build/<name>.kicad_sch` from `design.yaml` (stage `sch`, package `hwflow.schematic`, no LLM).
The file is an output for people and for KiCad ERC. The netlist is not read from it: every net keeps the name it has in
`design.yaml`, so the schematic and the board agree (`kicad-cli pcb drc --schematic-parity`).

## What you see

- One dashed frame per `group:` of `design.yaml`, with the group name as a title. Parts without a group are in `MAIN`.
  An `ERC FLAGS` frame holds the `PWR_FLAG` symbols that ERC needs on supply and ground nets.
- Inside a frame, each IC or connector (a part with three or more pins, a connector, a battery) is a block with its
  resistors, capacitors, diodes and test points next to the pin they hang from, rotated so that the connected pin faces
  the part it hangs from. A shunt to a supply rail stands upright (positive rail up, ground down); a series part
  continues the run away from the pin. Blocks are ranked left to right: a pin on the right side of one block that meets a
  pin on the left side of another puts the first one to the left of the second. Connectors face right.
- Nets between pins that sit close together (one to five other pins in the same group, within 45 grid steps) are drawn
  with orthogonal wires and junctions. A wire never crosses a symbol body, a text, a pin of another net or another net's
  wire.
- Supply and ground nets get KiCad power symbols (`power:GND`, `power:+3V3`, `power:VEE`; the net name is the Value
  field), straight on a pin that points the natural way, with a short L-shaped run on a side pin that has room.
- Every other pin, and every net that stays unwired, gets a short stub with a global label of the net name. Labels are
  global on purpose: a local label would be named `/NET` and break the parity check. A net drawn with wires carries one
  label so that its name is visible.
- Pins marked `nc:` get a no-connect cross. Stacked pins (the ground pads of a module) share one symbol.
- The sheet is the smallest of A4, A3, A2, A1, A0 that holds the frames, else a `User` sheet as wide as A0.

## Page layout and wiring, in order

`plan.py` makes the parts, decides each pin's role (power symbol, wire, label), places the groups and the page.
`place.py` grows a cluster around each anchor (`Grower`): satellites attach to the escape node of an anchor pin with an
L-shaped wire; a part between two nets that both have a wire in the cluster is placed so that both pins are wired
(feedback resistors and capacitors). `canvas.py` keeps the occupancy of the 1.27 mm grid and does the checks: parts, texts,
label boxes, power symbols and wires are staged in a transaction and committed together or not at all. What the L-shaped
attach cannot join, the A* router joins (`Canvas.connect`: turn penalty, no crossing, a path more than 1.6 times the
distance plus 14 steps is refused). A net that cannot be wired cleanly is drawn with labels on its pins.

## Correctness

`verify.check` joins pins, wires, junctions, labels and power symbols by position the way KiCad does and compares the nets
with `design.yaml`. If it finds a difference, `sch.build` draws the whole design again with a label on every pin and checks
that; if that differs too, it raises. `tests/test_sch_netlist.py` compares the nets of `kicad-cli sch export netlist` with
the design for three designs of different sizes, runs ERC against the label-only drawing, and checks that two processes with
different hash seeds write the same bytes (UUIDs are `uuid5(design namespace, running index)`).

`verify.overlaps` lists the pairs of labels, texts and bodies that are drawn on top of each other. It is a measure, not a
gate: a very dense IC (a module with 40 signal pins on one side) can leave a few. `Canvas.crowded` names them.

## The net map for the viewer

`write_schematic` writes `<name>.sch_nets.json` next to the schematic (`hwflow.schematic.netmap`, schema
`hwflow.sch_nets/1`). Coordinates are millimetres on the sheet, origin top left, x right, y down: the same system as the SVG
of `kicad-cli sch export svg`.

```json
{"schema": "hwflow.sch_nets/1",
 "paper": {"name": "A4", "width_mm": 297.0, "height_mm": 210.0},
 "nets": {"FB": [{"ref": "R2", "pin": "1", "x": 91.44, "y": 82.55}]},
 "symbols": [{"ref": "R2", "unit": 1, "value": "10k", "x": 90.17, "y": 86.36, "bbox": [88.9, 82.55, 91.44, 90.17]}],
 "wires": {"FB": [[91.44, 82.55, 91.44, 78.74]]},
 "wired": ["FB"],
 "labels": {"FB": [[91.44, 76.34, 101.2, 79.14]]},
 "powers": {"GND": [[96.52, 85.0, 101.72, 92.2]]}}
```

`nets` lists every pin of each net at its connection point; `symbols` has one entry per unit with its bounding box;
`wires` has the segments of each net; `wired` names the nets that have a segment (the others are power symbols or labels
only). `labels` has the box of every global label (its anchor, its text and its pointed end) and `powers` the box of every
power symbol (connection point, arrow and name), per net, sorted: they are what a pointer can hit besides a pin or a wire.
The boxes are close fits, not exact outlines; the net map is deterministic (the same design gives the same bytes). The file is an output of stage `sch` (`sch_nets` in `pipeline/spec.py`, artifact `sch/sch_nets`, media type
`application/json`); the web viewer uses it for the net highlight (`docs/web.md`).
