# uart_tx: build report (sky130A)
Source: chip.yaml, requirements.yaml.
Verdict: PASS

- check: OK (0 errors, 0 warnings)
- sim: OK (tests 1, failed 0), 1 s
- fpga: OK (LUT 77, FF 30, BRAM 0, fmax 233.43 MHz, fits 1), 5 s
- synth: OK (cells 183, area 1654.1 um2), 8 s
- pnr: OK (die 5434.7 um2, util 0.65029, instances 520, route DRC 0), 78 s
- sta: OK (setup slack 12.201 ns, hold slack 0.10546 ns, power 0.00017352 W), 8 s
- signoff: OK (DRC 0, LVS 0, antenna 0, XOR 0), 128 s
- gds: OK (GDS 706532 bytes), 3 s
- requirements: 7/7 verified, 0 failing, 0 unverified
- limits:
  - setup_slack: sta.setup_slack_ns = 12.201, need >= 0: ok
  - hold_slack: sta.hold_slack_ns = 0.10546, need >= 0: ok
  - drc_clean: signoff.drc_violations = 0, need <= 0: ok
  - lvs_clean: signoff.lvs_mismatches = 0, need <= 0: ok
