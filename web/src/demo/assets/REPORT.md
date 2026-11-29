# tube_preamp: build report
Source: design.yaml. Sample run for the demo: the numbers come from the real build of this board, the requirement gate is shown as closed.
Verdict: PASS

- check: OK (0 errors, 5 warnings)
  - warn: U1 on power net HTR_VI has no capacitor to ground
  - warn: U1 on power net HTR_P has no capacitor to ground
- ERC: OK (0 errors, 0 warnings)
- SPICE: 226/226 measures pass
  - approximate models (built-in, datasheet fit, behavioral or no `spice.source`): 27 parts; each one is justified in notes/models.md
- derating: 3 issues; top dissipation U1 7885.8 mW, V6 2595.1 mW, V4 2303.5 mW
  - C1: 291.07 V across, over derated limit 250.00 V (rated 500 V)
  - C2: 269.07 V across, over derated limit 250.00 V (rated 500 V)
  - U1: Tj 111C is within 20C of tj_max
- Monte Carlo: lowest yield 100% over 100 runs (line gain 5.34..5.60 dB, phono gain 39.1..39.3 dB, heater 12.9..13.2 V)
- layout: OK; board [300, 200] mm, 2 copper layers; router 0 unrouted, krt 5 pass(es); 1514 segments, 239 vias; DRC 0 errors, 238 warnings
- post-layout: OK (21 warnings); the simulation with the extracted track resistance still passes
- requirements: 38/38 verified
- cost: $309.29 for the parts on the board, 211 parts, no unpriced line
