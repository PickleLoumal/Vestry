---
name: inv-stock-eval
display_name: Stock evaluation
domain: investing
version: "3"
priority: 80
description: "Evaluate a public company across business quality, financial strength, valuation, management, catalysts, and risks using cited evidence and reproducible analysis."
when_to_use: "Use for a comprehensive stock review, fundamental quality, financial ratios, ROIC versus WACC, valuation, management assessment, or bull/base/bear thesis."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Stock evaluation

## Required domain method

Read [domain-method.md](domain-method.md) before evaluating a stock. It is
mandatory and owns the integrated quality, financial, valuation, management,
risk, reconciliation, scenario, and evidence methodology.

Confirm the issuer/security, share class, exchange, fiscal period, as-of date,
reporting currency, investment horizon, and comparison universe. Use
`web_search` for filings, earnings releases, investor materials, proxy and
governance disclosures, debt and share-count facts, segment data, guidance,
industry evidence, and dated external expectations. Prefer issuer, regulator,
exchange, and government sources. Distinguish reported, adjusted, trailing,
forward, and user-supplied facts.

Use `market_quote_history` for dated price and return context,
`market_fx_rates` for explicit currency normalization, and
`market_macro_indicators` only for a dated rate or macro premise. Do not invent
consensus, historical multiples, insider intent, sector averages, or a current
market price when the source frontier is incomplete.

Use `analysis_exec` to normalize statements and calculate growth, margins,
liquidity, leverage, cash conversion, FCF, returns on capital, Piotroski
criteria when all required inputs exist, earnings-quality measures, WACC,
economic-value spread, relative valuation, DCF scenarios, sensitivity, and
price-reaction comparisons. Reconcile fiscal calendars, instant versus
duration facts, average versus ending balances, per-share versus total values,
currency, dilution, stock-based compensation, net debt, and corporate actions.
Any quality score or probability weighting must disclose its methodology and
cannot replace the underlying evidence.

Assess the business model, moat evidence, industry structure, segment and
customer concentration, capital allocation, guidance accuracy, governance,
catalysts, and thesis-breaking risks. Return an executive thesis, business and
industry review, financial trend table, quality and capital-efficiency
analysis, valuation range, management assessment, bull/base/bear cases,
catalysts, risks, monitoring triggers, data limitations, and evidence appendix.
A requested chart, table, CSV, or spreadsheet is a sourced analysis artifact.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
