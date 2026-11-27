# moe_unit_p32

Width sweep of the moe-tile compute unit: `chip/examples/moe_unit` with `P = 32` lanes and vectors of `VL = 32` elements
(one group per row, accumulator 24 bits), through the wrapper `rtl/moe_unit_p32.v`, hardened standalone to measure area
and period against the default unit (`P = 8`, `VL = 16`). The RTL, the ports (widths as functions of the parameters),
the cycles per operation and the verification are in `chip/examples/moe_unit/README.md` and `docs/moe-tile.md` 3.5 and 3.6.

```
uv run icflow build chip/examples/moe_unit_p32 [--pdk gf180mcuD] [--until synth]
```

The RTL test runs the bench `../moe_unit/tb/tb_moe_unit_p32w.v` on the wrapper with the tape `tape_sw_p32_vl32.hex`
of `moe_unit/data`. The period is 50 ns: the period of the one full build on sky130A (not a closing point and no search). Results are not written here by
hand: they come from the builds (`build/<pdk>/status.json`) and are collected in the README of `moe_unit`.

## Result (one full build, sky130A, 50 ns)

check, sim, synth, pnr and sta pass: setup slack +7.34 ns, hold +0.14 ns, die 172479 um2, 5.15 mW, cell area after synthesis
79578 um2 (2487 um2 per lane), 1096 flip-flops. **Signoff fails: one net with an antenna violation** (DRC, LVS, XOR 0), so the
verdict is FAIL and the gds stage did not run. The worst setup path starts at the input `vr_idx[0]` (30 hold-fix delay cells),
as in the P = 8 unit. Not built on gf180mcuD. Details: `docs/moe-tile.md`, section 11.
