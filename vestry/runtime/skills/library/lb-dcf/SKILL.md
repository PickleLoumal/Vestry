---
name: lb-dcf
display_name: DCF analysis
domain: investing
version: "3"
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

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
