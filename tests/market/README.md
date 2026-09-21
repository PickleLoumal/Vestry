# Canonical market adapter tests

This directory covers provider-backed market reads. Scenario composition belongs
in the isolated analysis runtime and is not a market-adapter concern.

## Current coverage

| Module | Contract under test |
| --- | --- |
| `engine` | Canonical FX, macroeconomic, and historical market-data reads |
| `models` | Validation of provider market-data results |
| `evidence` | Canonical quote, history, macroeconomic, and FX evidence projection |

Burn statistics, savings rate, liquidity coverage, and survival runway are covered together in
`tests/test_financial_semantics.py` at their domain owner.

Temporary projections, stress cases, allocation comparisons, and other scenario
composition run in `analysis_exec` over immutable evidence inputs rather than in
the canonical engine layer.

## Run the suite

From the repository root with the project virtual environment active:

```bash
source venv/bin/activate
pytest tests/market -q
```

Run a focused module when changing one canonical primitive:

```bash
pytest tests/test_financial_semantics.py -q
pytest tests/market/test_engine.py -q
pytest tests/market/test_models.py -q
```

Required numerical dependencies are declared by the project rather than maintained
as a separate engine-test dependency list.
