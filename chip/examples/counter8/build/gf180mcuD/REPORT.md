# counter8: build report (gf180mcuD)
Source: chip.yaml, requirements.yaml.
Verdict: PASS

- check: OK (0 errors, 0 warnings)
- sim: OK (tests 1, failed 0), 1 s
- synth: OK (cells 36, area 1361 um2), 8 s
- pnr: OK (die 5481.1 um2, util 0.74938, instances 162, route DRC 0), 95 s
- sta: OK (setup slack 10.981 ns, hold slack 0.41351 ns, power 0.0011241 W), 8 s
- signoff: OK (DRC 0, LVS 0, antenna 0, XOR 0), 90 s
- gds: OK (GDS 168404 bytes), 3 s
- requirements: 6/6 verified, 0 failing, 0 unverified
- limits:
  - setup_slack: sta.setup_slack_ns = 10.981, need >= 0: ok
  - hold_slack: sta.hold_slack_ns = 0.41351, need >= 0: ok
  - drc_clean: signoff.drc_violations = 0, need <= 0: ok
  - lvs_clean: signoff.lvs_mismatches = 0, need <= 0: ok
