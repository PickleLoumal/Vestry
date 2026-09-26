---
name: fs-earnings-preview
display_name: Earnings preview
version: "2"
priority: 52
description: "Prepare a cited pre-earnings framework with dated expectations, operating drivers, scenarios, valuation effects, and market-implied context."
when_to_use: "Use before a public company reports results to identify what matters, compare expectations, and frame bull, base, and bear outcomes."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Earnings preview

Confirm company/security identity, fiscal period, reporting date and time,
as-of time, reporting currency, and the exact expectation baseline. Use
`web_search` for the latest issuer announcement, prior release and call,
management guidance, filings, and dated consensus or other expectations.
Prefer issuer, regulator, exchange, and clearly identified primary sources.
Never call a post-event number a pre-event expectation or invent a whisper
number.

Use `market_quote_history` for one aligned pre-event price history and any
evidenced post-event analog windows. Use `market_fx_rates` only for explicit
currency conversion and `market_macro_indicators` only for relevant dated macro
context. Use `analysis_exec` to normalize periods and definitions; compare
guidance with expectations; derive growth, margins, and KPI bridges; calculate
historical reactions; and construct explicit bull, base, and bear cases. An
options-implied move is available only when the option contract, expiry, spot,
premium or volatility convention, and observation time are evidenced.

Return the event setup, sourced expectation table, ranked metrics and catalysts,
scenario premises and outputs, valuation implications, historical context,
risks, and evidence gaps. Keep reported, adjusted, user-assumed, consensus, and
model-derived values distinct. A scenario is analysis, not a forecast fact.

## Analysis contract

Resolve searchable reads by exact name with `tool_search` and invoke them with
`use_tool`. Pass only needed current-turn
`{name, selection, evidence_ref}` inputs to `analysis_exec`, choosing `value`
for one canonical quantity or literal, `record` for its complete evidence row,
or `result` for the full immutable tool result. Read selected JSON with
`$VESTRY_DATA_DIR` and inspect `anchor`. Publish derived values through
`$VESTRY_RESULTS_PATH` with unit, currency when applicable, precision, rounding, and
`scope_relation="comparison"` for genuine cross-observation comparisons. The
runtime binds the complete inherited data manifest and execution receipt explicitly.

Continue with `analysis_write`. Use `analysis_write` with `terminate: true` only to abandon an
execution that is still running. Create requested supported artifacts only
through `$VESTRY_OUTPUTS_DIR` and expose
them with `$VESTRY_RESULTS_PATH`. Do not depend on runtime package installation or query a
private market-data service, access private storage, or call providers from
Python.
