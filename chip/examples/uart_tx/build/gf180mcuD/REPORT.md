# uart_tx: build report (gf180mcuD)
Source: chip.yaml, requirements.yaml.
Verdict: PASS

- check: OK (0 errors, 0 warnings)
- sim: OK (tests 1, failed 0), 1 s
- fpga: OK (LUT 77, FF 30, BRAM 0, fmax 233.43 MHz, fits 1), 4 s
- synth: OK (cells 211, area 6521.9 um2), 6 s
- pnr: OK (die 18582 um2, util 0.6071, instances 778, route DRC 0), 72 s
- sta: OK (setup slack 8.5217 ns, hold slack 0.35244 ns, power 0.0029584 W), 8 s
- signoff: OK (DRC 0, LVS 0, antenna 0, XOR 0), 86 s
- gds: OK (GDS 553406 bytes), 4 s
- requirements: 7/7 verified, 0 failing, 0 unverified
- limits:
  - setup_slack: sta.setup_slack_ns = 8.5217, need >= 0: ok
  - hold_slack: sta.hold_slack_ns = 0.35244, need >= 0: ok
  - drc_clean: signoff.drc_violations = 0, need <= 0: ok
  - lvs_clean: signoff.lvs_mismatches = 0, need <= 0: ok
