---
name: inv-sector-analysis
display_name: Sector analysis
version: "2"
priority: 58
description: "Compare market sectors on performance, breadth, fundamentals, valuation, macro sensitivity, and catalysts using aligned evidence."
when_to_use: "Use for sector rankings, rotation analysis, cyclical-versus-defensive positioning, sector valuation, leaders and laggards, or sector implementation choices."
allowed_tools:
  - market_quote_history
  - market_macro_indicators
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Sector analysis

Confirm the market, sector-classification standard, sector universe, benchmark,
as-of date, lookback windows, reporting currency, and investment horizon. Use
`market_quote_history` for aligned sector, benchmark, and selected constituent
prices. Use `web_search` for index methodology, holdings, issuer fundamentals,
earnings and guidance, valuation inputs, regulatory developments, and
catalysts, preferring primary sources. Use `market_macro_indicators` for dated
macro premises and `market_fx_rates` only for explicit currency effects.

Use `analysis_exec` for total and relative returns, momentum across multiple
windows, volatility, drawdowns, breadth, concentration, contribution,
correlation, valuation distributions, earnings and margin changes, and
scenario sensitivities. Reconcile index membership dates, equal- versus
cap-weighting, dividends, currency, price calendars, fiscal periods, and
reported versus forward measures. Treat traditional cycle-sector mappings as
hypotheses to test against current evidence, not deterministic rules.

Return the regime and scope, ranked sector dashboard, performance and breadth,
fundamentals and valuation, macro sensitivities, constituent concentration,
leaders and laggards, catalysts, risks, favored/neutral/underweight scenarios,
implementation trade-offs, invalidation signals, and evidence appendix. Do not
invent current sector weights, consensus forecasts, or stock picks when the
required evidence is unavailable. Requested charts, tables, CSVs, or
spreadsheets are sourced analysis artifacts.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
must be `{name, selection, evidence_ref}`: choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. User-defined universes, weights, and scenarios
require current-turn evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains `{schema_version, selection, data, anchor}`. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source, currency, unit,
period, and scope semantics. Publish derived values with `$VESTRY_RESULTS_PATH`, including
unit, currency when applicable, precision, rounding, and comparison scope. Do
not declare input IDs; the runtime binds the complete inherited data manifest and
execution receipt automatically. Use any installed language or CLI that preserves
the required numerical semantics; Python `decimal` is a suitable default for exact
arithmetic.

Continue a `running` execution with `analysis_write`; use `analysis_write` with `terminate: true` only
when its result is no longer needed. Create files with `$VESTRY_OUTPUTS_DIR` and
expose requested files with `$VESTRY_RESULTS_PATH`. Never install packages, invoke
a shell or external application, access private storage, or call providers
from Python.
