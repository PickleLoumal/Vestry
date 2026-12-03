---
name: lb-dcf
display_name: DCF analysis
domain: investing
version: "5"
priority: 46
description: "Build an evidence-backed discounted cash-flow analysis from public filings and explicit assumptions."
when_to_use: "Use for DCF, intrinsic value, WACC, terminal value, or margin-of-safety questions about a public company."
allowed_tools:
  - market_quote_history
  - market_macro_indicators
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# DCF analysis

## Required domain method

Read [domain-method.md](domain-method.md) before building this long-horizon DCF.
It is mandatory and owns cash-flow definitions, forecast structure, formulas,
reconciliation, sensitivities, limitations, and evidence.

Use `web_search` for primary filed cash flows, debt, cash, diluted shares, and
management guidance. Use `market_quote_history` for current price and
`market_macro_indicators` only for a relevant dated risk-free observation.
Label every forecast assumption as an assumption rather than a reported fact.

Use `vql_query` metrics to discount the stated FCFF schedule and calculate WACC,
terminal value, the enterprise-to-equity bridge and implied per-share value in each scenario.
Emit the base case and each scenario separately with its assumptions and currency.
Do not silently fill missing inputs with sector defaults.
