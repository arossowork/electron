# Source of the vendored Tiny Tapeout data

Everything in this folder is copied unchanged from the Tiny Tapeout repositories below. It is data the profile
reads; `icflow` never runs code from these repositories.

| file | upstream file | repository | commit |
|---|---|---|---|
| `<pdk>/tile_sizes.yaml` | `tech/<pdk>/tile_sizes.yaml` | https://github.com/TinyTapeout/tt-support-tools | `21568ef7dc774bfadfd3ff6793f36f8437d088b2` (committed 2026-11-25) |
| `<pdk>/def/tt_block_<tiles>_<pg or pgvdd>.def` | `tech/<pdk>/def/tt_block_<tiles>_<pg or pgvdd>.def` (the digital templates; the `micro` and `analog` ones are not vendored) | https://github.com/TinyTapeout/tt-support-tools | `21568ef7dc774bfadfd3ff6793f36f8437d088b2` |
| `config.json` | `src/config.json` | https://github.com/TinyTapeout/ttsky-verilog-template | `a42e6662fab316e93b4e26399e21d41664a460b7` (committed 2026-10-14) |
| `LICENSE` | `LICENSE` | the same repositories | the same commits |

`https://github.com/TinyTapeout/ttgf-verilog-template` (commit `e0d770f2c5683019858465324f6a4c36e94504db`, committed
2026-09-30) ships a `src/config.json` that is byte-identical to the `ttsky` one; one copy serves both PDKs.

## License

Apache License 2.0 (the `LICENSE` file of each repository; the three copies are identical). The license allows
redistribution with the license text and a notice of changes; the files are unmodified and `LICENSE` is kept here.
The code of `icflow` that reads them is its own.

## What reads which file

- `tile_sizes.yaml`: the die area of each tile key (`tiles:` in `chip.yaml`), and the list of valid keys per PDK.
- `def/*.def`: the pin template mounted read-only into the container as `FP_DEF_TEMPLATE`, and the reference of the
  pin check.
- `config.json`: the template configuration of a Tiny Tapeout project (merged under the user configuration, as
  `tt-support-tools/project.py` `create_merged_config` does).
