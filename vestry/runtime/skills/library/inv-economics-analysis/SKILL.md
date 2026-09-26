---
name: inv-economics-analysis
display_name: Economics analysis
version: "2"
priority: 58
description: "Analyze economic conditions, policy, financial conditions, and cross-asset implications from dated primary evidence and reproducible calculations."
when_to_use: "Use for economic-cycle analysis, inflation and labor trends, monetary or fiscal policy, yield curves, recession risk, or macro market implications."
allowed_tools:
  - market_macro_indicators
  - market_quote_history
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Economics analysis

## Required domain method

Read [domain-method.md](domain-method.md) before performing this analysis. It is
mandatory and owns economic-vintage definitions, cycle and policy ordering,
formulas, reconciliation, scenarios, limitations, and evidence output.

Confirm the geography, as-of date, forecast horizon, market question, and
comparison period. Use `market_macro_indicators` for canonical dated macro
observations. Use `web_search` for primary releases, revisions, policy
statements, minutes, fiscal documents, and methodology notes from government,
central-bank, regulator, and exchange sources. Record release time, observation
period, revision/vintage status, frequency, seasonal adjustment, and unit.

Analyze growth and demand, labor, inflation, policy, yield-curve and real-rate
dynamics, money and credit conditions, fiscal impulse, business and household
sentiment, and cross-country divergence only where evidence is available. Use
`market_quote_history` for aligned asset-price reactions and
`market_fx_rates` for an explicit cited currency comparison. Do not treat a
generic cycle playbook, fixed threshold, or historical relationship as a
current fact.

Use `analysis_exec` for changes, annualization, curve spreads, real rates,
rolling trends, diffusion measures, vintage-aware comparisons, cross-market
alignment, and transparent scenario or recession-risk models. Identify every
model input, weight, lookback, and limitation. An official published
probability remains attributed to its producer; a Vestry scenario is labeled
as analysis rather than an official forecast.

Return the current regime, evidence dashboard, changes since the comparison
period, policy and financial-condition assessment, base/upside/downside paths,
asset and sector implications, catalysts, risks, invalidation signals, and
source appendix. A requested chart, table, CSV, or spreadsheet is a sourced
analysis artifact.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
must be `{name, selection, evidence_ref}`: choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. Current user assumptions require current-turn
evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains `{schema_version, selection, data, anchor}`. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source, unit, period,
vintage, and scope semantics. Publish derived values with `$VESTRY_RESULTS_PATH`,
including unit, currency when applicable, precision, rounding, and comparison
scope. The runtime binds the complete inherited data manifest and execution
receipt automatically. Use any installed language or CLI that preserves the
required numerical semantics, including for apparently simple differences;
Python `decimal` is a suitable default for exact arithmetic.

Continue a `running` execution with `analysis_write`; use `analysis_write` with `terminate: true` only
when its result is no longer needed. Create files with `$VESTRY_OUTPUTS_DIR` and
expose requested files with `$VESTRY_RESULTS_PATH`. Never install packages, invoke
a shell or external application, access private storage, or call providers
from Python.
