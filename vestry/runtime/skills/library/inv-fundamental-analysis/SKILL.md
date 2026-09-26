---
name: inv-fundamental-analysis
display_name: Fundamental analysis
version: "2"
priority: 80
description: "Build a cited public-company fundamental assessment from filings, issuer materials, canonical prices, and reproducible financial analysis."
when_to_use: "Use for a deep fundamental review of financial statements, business quality, growth, returns on capital, capital allocation, valuation, or investment risks."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Fundamental analysis

## Required domain method

Read [domain-method.md](domain-method.md) before performing this analysis. It is
mandatory and owns the business-quality, financial, peer, valuation-context,
reconciliation, scenario, and evidence-output methodology.

Confirm the issuer/security, reporting currency, as-of date, fiscal periods,
horizon, and decision question. Use `web_search` for exact filings, issuer
materials, segment disclosures, guidance, capital allocation, competitors, and
current events, preferring regulator and issuer sources. Use
`market_quote_history` for dated price and return context, `market_fx_rates` for
explicit cross-currency normalization, and `market_macro_indicators` only for a
named macro exposure. Never claim private consensus or uncited fundamentals.

## Required analysis

- Reconcile revenue, gross profit, operating income, taxes, net income, diluted
  shares, operating cash flow, capital expenditure, free cash flow, cash, debt,
  working capital, and material off-balance-sheet obligations across comparable
  periods.
- Explain growth by segment, geography, price, volume, organic activity, and
  acquisitions where the evidence supports those splits.
- Assess margin structure, operating leverage, earnings-to-cash conversion,
  stock-based compensation, dilution, accounting changes, one-time items,
  receivables, inventory, deferred revenue, and debt maturity/liquidity risk.
- Calculate ROE, ROA, ROIC, turnover, coverage, leverage, growth, and valuation
  metrics only from cited, definition-compatible observations.
- Evaluate business model, industry economics, moat evidence, pricing power,
  customer/supplier concentration, management execution, reinvestment runway,
  and the record of dividends, repurchases, M&A, and debt allocation.
- Triangulate value with methods supported by the evidence. Keep market price,
  historical multiples, peer observations, DCF assumptions, and analytical
  conclusions distinct. Omit an unsupported method instead of manufacturing a
  complete-looking estimate.

Use `analysis_exec` for period normalization, margins, common-size statements,
growth rates, returns on capital, working-capital diagnostics, cash conversion,
peer comparisons, valuation ranges, and bear/base/bull sensitivities. Align
fiscal calendars, units, currency, share counts, price dates, and metric
definitions before comparing scopes.

## Output

Return an executive view, business and industry context, statement analysis,
quality-of-earnings assessment, balance-sheet and liquidity review, growth and
capital-allocation record, competitive position, valuation range, thesis and
counter-thesis, catalysts, risks, monitoring KPIs, and an evidence appendix.
State which observations are unavailable and how that limits confidence. For a
requested chart, table, or report file, create it only with `$VESTRY_OUTPUTS_DIR` in
the analysis workspace, validate its numbers in the same execution, and expose
it with `$VESTRY_RESULTS_PATH`.

## Analysis contract

Use only Vestry tools and current-turn evidence. Resolve searchable reads by
exact `tool_search` and `use_tool`. Pass only required inputs shaped as
`{name, selection, evidence_ref}` to `analysis_exec`, choosing `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Read each selection with
`$VESTRY_DATA_DIR` and inspect `anchor` for canonical semantics. Publish
derived quantities with `$VESTRY_RESULTS_PATH`, including unit, currency where applicable,
precision, rounding, period, and `scope_relation="comparison"` for cross-scope
work. The runtime binds the complete inherited data manifest and execution receipt explicitly. Continue
running work with `analysis_write`. Never install packages, use CLI,
read private storage, or call an external provider from Python.
