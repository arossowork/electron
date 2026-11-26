# moe_unit_p32

Width sweep of the moe-tile compute unit: `chip/examples/moe_unit` with `P = 32` lanes and vectors of `VL = 32` elements
(one group per row, accumulator 24 bits), through the wrapper `rtl/moe_unit_p32.v`, hardened standalone to measure area
and period against the default unit (`P = 8`, `VL = 16`). The RTL, the ports (widths as functions of the parameters),
the cycles per operation and the verification are in `chip/examples/moe_unit/README.md` and `docs/moe-tile.md` 3.5 and 3.6.

```
uv run icflow build chip/examples/moe_unit_p32 [--pdk gf180mcuD] [--until synth]
```

The RTL test runs the bench `../moe_unit/tb/tb_moe_unit_p32w.v` on the wrapper with the tape `tape_sw_p32_vl32.hex`
of `moe_unit/data`. The period is a placeholder (40 ns), not a measured closing point. Results are not written here by
hand: they come from the builds (`build/<pdk>/status.json`) and are collected in the README of `moe_unit`.
