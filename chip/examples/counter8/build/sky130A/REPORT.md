# counter8: build report (sky130A)
Source: chip.yaml, requirements.yaml.
Verdict: PASS

- check: OK (0 errors, 0 warnings)
- sim: OK (tests 1, failed 0), 2 s
- synth: OK (cells 35, area 339.08 um2), 8 s
- pnr: OK (die 1772.4 um2, util 0.8254, instances 93, route DRC 0), 94 s
- sta: OK (setup slack 13.855 ns, hold slack 0.11925 ns, power 6.2147e-05 W), 6 s
- signoff: OK (DRC 0, LVS 0, antenna 0, XOR 0), 129 s
- gds: OK (GDS 187720 bytes), 4 s
- requirements: 6/6 verified, 0 failing, 0 unverified
- limits:
  - setup_slack: sta.setup_slack_ns = 13.855, need >= 0: ok
  - hold_slack: sta.hold_slack_ns = 0.11925, need >= 0: ok
  - drc_clean: signoff.drc_violations = 0, need <= 0: ok
  - lvs_clean: signoff.lvs_mismatches = 0, need <= 0: ok
