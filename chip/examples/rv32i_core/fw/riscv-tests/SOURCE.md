# Source of the vendored ISA tests

- Project: riscv-software-src/riscv-tests
- URL: https://github.com/riscv-software-src/riscv-tests
- Commit: `1b3f8bd665d79e5985753a558dae4e3718e2edc8` (2026-11-24)
- License: BSD 3-clause, "Copyright (c) 2012-2015, The Regents of the University of California (Regents)". The license
  allows redistribution in source form with the notice kept: the unchanged text is in `LICENSE` here.

Copied without change:

- `rv32ui/*.S`: all 42 files of `isa/rv32ui/` (the `Makefrag` is left out). Each one is a wrapper that includes the
  matching file of `rv64ui/`.
- `rv64ui/*.S`: the 42 files that the wrappers include (not the rv64-only tests, not `Makefrag`).
- `macros/scalar/test_macros.h`: `isa/macros/scalar/test_macros.h`.

Not vendored: the `env/` submodule (`riscv_test.h` of the upstream "p" environment needs CSRs and traps), the
Makefiles and scripts. The environment of this project is `../env/riscv_test.h`, written for it, with `../link.ld`.

The sources were read and compiled only (`../build.sh`); no upstream script or Makefile was run.
