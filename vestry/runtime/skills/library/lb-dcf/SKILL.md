---
name: lb-dcf
display_name: DCF analysis
version: "2"
priority: 46
description: "Build an evidence-backed discounted cash-flow analysis from public filings and explicit assumptions."
when_to_use: "Use for DCF, intrinsic value, WACC, terminal value, or margin-of-safety questions about a public company."
allowed_tools:
  - market_quote_history
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# DCF analysis

## Required domain method

Read [domain-method.md](domain-method.md) before building this long-horizon DCF.
It is mandatory and owns cash-flow definitions, forecast structure, formulas,
reconciliation, sensitivities, limitations, and evidence output.

Use `web_search` for primary filed cash flows, debt, cash, diluted shares, and
management guidance. Use `market_quote_history` for current price and
`market_macro_indicators` only for a relevant dated risk-free observation.
Label every forecast assumption as an assumption rather than a reported fact.

Use `analysis_exec` for historical normalization, FCFF forecasts, WACC, terminal
value, enterprise-to-equity bridge, per-share value, and sensitivity tables.
Emit the base case and each scenario separately with its assumptions and currency.
Do not silently fill missing inputs with sector defaults.

## Execution boundary

Use only Vestry tools for facts. Never install packages, use external network access,
read private storage, or call external providers from Python. Resolve searchable
reads by exact name with `tool_search`, invoke them through `use_tool`, and pass
only needed current-turn `{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value` for one canonical quantity or literal, `record` for its complete evidence row, or `result` for the full immutable tool result. Load inputs with
`$VESTRY_DATA_DIR`; publish results with `$VESTRY_RESULTS_PATH` including unit,
currency when applicable, precision, rounding, and comparison scope. The runtime
binds the complete inherited data manifest and execution receipt. Continue running work with
`analysis_write`. If a required fact is unavailable, narrow the conclusion.
