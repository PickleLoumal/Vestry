---
name: inv-dividend-analysis
display_name: Dividend analysis
domain: investing
version: "5"
priority: 58
description: "Evaluate dividend safety, growth, yield, stress resilience, and portfolio income from cited company and market evidence."
when_to_use: "Use for dividend safety, payout coverage, dividend growth, yield context, income projections, peer comparisons, or yield-trap analysis."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Dividend analysis

## Required domain method

Read [domain-method.md](domain-method.md) before performing this analysis. It is
mandatory and owns payout definitions, growth and income calculations,
reconciliation, stress interpretation, limitations, and evidence.

Define the company or portfolio, security type, reporting currency, valuation
date, income horizon, and whether the request concerns a regular dividend,
special dividend, REIT distribution, or another payout. Use `web_search` for
issuer declarations, filings, cash-flow statements, debt disclosures, share
counts, distribution history, tax classification, and dated peer facts.
Prefer issuer, regulator, exchange, and government sources. Never substitute a
paid score, unsourced screen, or stale list membership for primary evidence.

Use `market_quote_history` for the price observation and historical price
context underlying yield calculations. Use `market_macro_indicators` for a
dated risk-free benchmark and `market_fx_rates` only when cash flows or holdings
require an explicit cited currency conversion.

Use `vql_query` on sourced dividend, price and cash flow values to calculate
trailing and forward yield, earnings/FCF/AFFO
payout ratios where the matching denominator is available, cash coverage,
yield spreads and yield on cost. Model income schedules, DRIP paths and growth
over irregular periods in `analysis_exec`. Reconcile per
share versus total amounts, fiscal periods, recurring versus special payments,
stock splits, currencies, and reported versus adjusted measures. Sector
thresholds and stress assumptions are heuristics: identify their source or
label them explicitly as user/model assumptions. If a composite score is
requested, disclose its weights and components; never present it as a
canonical fact.

State unavailable inputs and narrow the conclusion instead of converting
missing facts to zero. A requested table, chart, CSV, or spreadsheet is a
sourced analysis artifact, not an external-app workflow.
