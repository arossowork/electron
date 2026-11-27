# moe_product: analytic model of the MoE inference product

This folder holds the performance model behind `docs/moe-product.md` (phase 1 of the product: 5 x HBM3E 36 GB,
DeepSeek-V4.1-Flash, 2.5 bits on average, one user, 3,500 USD). There is no RTL here yet; phase 2 is written from the note.

- `model/product_model.py`: dependency-free Python (standard library only). It imports the cost, clock and lane
  constants from `../moe_tile/extrapolate.py`.
- Run: `python3 model/product_model.py` prints every table of the note; `--json` prints them with the key values.
- `python3 model/product_model.py --sync-note ../../../docs/moe-product.md` rewrites the generated tables of the note.
- Test: `uv run pytest -q chip/tests/test_moe_product_model.py` (capacity sums, the 944 token/s identity, monotonicity,
  note equals script).
- Every input has a tag (USER, PRIMARY, THIRD-PARTY, ESTIMATE); unknown figures stay "not known".
