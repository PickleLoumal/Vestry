---
name: inv-dividend-analysis
display_name: Dividend analysis
version: "2"
priority: 58
description: "Evaluate dividend safety, growth, yield, stress resilience, and portfolio income from cited company and market evidence."
when_to_use: "Use for dividend safety, payout coverage, dividend growth, yield context, income projections, peer comparisons, or yield-trap analysis."
allowed_tools:
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Dividend analysis

## Required domain method

Read [domain-method.md](domain-method.md) before performing this analysis. It is
mandatory and owns payout definitions, growth and income calculations,
reconciliation, stress interpretation, limitations, and evidence output.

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

Use `analysis_exec` to calculate trailing and forward yield, earnings/FCF/AFFO
payout ratios where the matching denominator is available, cash coverage,
dividend-growth CAGRs, yield spreads, income schedules, yield on cost, DRIP
illustrations, peer comparisons, and user-defined stress cases. Reconcile per
share versus total amounts, fiscal periods, recurring versus special payments,
stock splits, currencies, and reported versus adjusted measures. Sector
thresholds and stress assumptions are heuristics: identify their source or
label them explicitly as user/model assumptions. If a composite score is
requested, disclose its weights and components; never present it as a
canonical fact.

Return an executive assessment, payout and balance-sheet support, dividend
history and growth, yield context, stress results, yield-trap evidence, peer
comparison, income projections when requested, risks, and monitoring triggers.
State unavailable inputs and narrow the conclusion instead of converting
missing facts to zero. A requested table, chart, CSV, or spreadsheet is a
sourced analysis artifact, not an external-app workflow.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
object must be `{name, selection, evidence_ref}`: choose `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. User portfolio amounts and
scenario assumptions must use current-turn evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains
`{schema_version, selection, data, anchor}`. Read the selected JSON from
`$VESTRY_DATA_DIR` and inspect
`anchor` for source, unit, scope, and period semantics. Publish derived values
with `$VESTRY_RESULTS_PATH`, including unit, currency when applicable, precision,
rounding, and comparison scope. The runtime binds the
complete inherited data manifest and execution receipt explicitly.

If execution returns `running`, continue it with `analysis_write`. Use
`analysis_write` with `terminate: true` only when the result is no longer needed. Create files only
with `$VESTRY_OUTPUTS_DIR` and expose requested files with `$VESTRY_RESULTS_PATH`. Never
install packages, use external application, access private
storage, or call providers from Python.
