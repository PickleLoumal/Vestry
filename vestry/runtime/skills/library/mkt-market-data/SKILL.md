---
name: mkt-market-data
display_name: Market data
domain: markets
version: "8"
priority: 50
description: "Retrieve current and historical market prices through Vestry's canonical market-data reads and derive temporary analytics in Python."
when_to_use: "Use for current prices, price history, performance, trends, highs/lows, drawdowns, and market charts."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Market data

Use `market_quote_history` for current quotes and the widest required historical
price window. Use `market_fx_rates` only for a current provider-backed FX cross,
`market_macro_indicators` only for explicit macro questions, and `web_search`
for dated issuer, fund, option-contract, or corporate-event facts.

For FX, supply both `base_currency` (convert from) and `quote_currency` (convert
to). `rate` is quote units per one base unit; retain `rate_as_of` and
`retrieved_at`. An unavailable result describes that retrieval attempt and its
`source_issues`; re-query before describing present availability in a later turn.

Use `analysis_exec` for returns, volatility, covariance, drawdowns, rolling
statistics, transformations, and artifacts. Pass only required current-turn
`{name, selection, evidence_ref}` inputs: choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for the
full immutable tool result. Resolve named files through
`$VESTRY_INPUTS_JSON`, inspect `anchor` for canonical semantics, and publish
answerable outputs with `$VESTRY_RESULTS_PATH`. The runtime binds the complete workspace
source lineage automatically. If execution returns `running`, continue it with
`analysis_write`. The current-turn value ref owns the canonical display value;
keep its ticker, date/period, currency, and metric scope beside it.
Follow the always-loaded Evidence authoring contract for source derivations
and answer annotations.

Never request overlapping history windows, install packages, call a provider
from Python, or infer a missing price, date, return, or corporate action. Use
only current-turn evidence for factual claims. If a market read is unavailable,
state the gap and narrow the analysis.

Read `references/api_reference.md` for series, currency, calendar, and
calculation semantics.
