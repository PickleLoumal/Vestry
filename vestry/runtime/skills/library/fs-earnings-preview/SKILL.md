---
name: fs-earnings-preview
display_name: Earnings preview
domain: finance
version: "4"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
