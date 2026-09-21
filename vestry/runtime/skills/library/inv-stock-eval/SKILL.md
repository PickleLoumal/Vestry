---
name: inv-stock-eval
display_name: Stock evaluation
version: "2"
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

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
must be `{name, selection, evidence_ref}`: choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. Current user assumptions require current-turn
evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains `{schema_version, selection, data, anchor}`. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source, currency, unit,
entity, fiscal period, and scope semantics. Publish derived values with
`$VESTRY_RESULTS_PATH`, including unit, currency when applicable, precision, rounding,
and comparison scope. The runtime binds the complete inherited data manifest
and execution receipt automatically. Use any installed language or CLI that
preserves the required numerical semantics; Python `decimal` is a suitable
default for exact arithmetic.

Continue a `running` execution with `analysis_write`; use `analysis_write` with `terminate: true` only
when its result is no longer needed. Create files with `$VESTRY_OUTPUTS_DIR` and
expose requested files with `$VESTRY_RESULTS_PATH`. Never install packages, invoke
a shell or external application, access private storage, or call providers
from Python.
