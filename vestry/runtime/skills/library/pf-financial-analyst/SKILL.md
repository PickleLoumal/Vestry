---
name: pf-financial-analyst
display_name: Financial analyst
version: "2"
priority: 72
description: "Analyze household, business, or public-company financial data with source-aware ratios, variance analysis, forecasts, valuation, and decision scenarios."
when_to_use: "Use for financial-statement analysis, ratios, budgets and variances, cash-flow forecasting, financial models, investment analysis, or due diligence."
allowed_tools:
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - ledger_transactions_query
  - budget_get_plan
  - budget_analyze_execution
  - budget_history_read
  - market_quote_history
  - market_fx_rates
  - market_macro_indicators
  - web_search
  - analysis_exec
  - analysis_write
---

# Financial analyst

Before applying this Skill, call `Skill` again with
`{"skill":"pf-financial-analyst","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

First identify the subject: the user's Vestry ledger, a business dataset, a
public company, or a proposed investment. Confirm entity, date range, as-of
date, accounting basis, fiscal calendar, reporting currency, comparison or
budget baseline, and requested decision. Do not mix household ledger facts,
business records, and public-company disclosures without an explicit bridge.

For Vestry data, use the narrowest canonical Quant, Ledger, and Budget reads.
Use `budget_history_read` only for comparable completed-month history and keep
current-month pace separate. For public-company or open-world facts, use
`web_search`, preferring issuer, regulator, exchange, and government sources.
Use market tools only for dated prices, macro premises, or explicit FX
conversion. Preserve source authority, periods, units, definitions, and
availability.

Use `analysis_exec` for statement normalization, common-size and trend
analysis, ratios, working-capital and cash conversion, quality of earnings,
budget variance and bridges, forecasts, integrated models, DCF/comparable
valuation, IRR/MOIC, scenarios, and sensitivities. Reconcile cash and accrual
semantics, signs, fiscal periods, instant versus duration facts, currency,
one-time items, and partial inputs. Never convert missing facts to zero or
reuse a generic threshold as company-specific evidence.

Return the scope and data quality, executive findings, source statements or
ledger baseline, ratio and trend analysis, variance drivers, forecast or
valuation where requested, scenarios, risks, decision implications, monitoring
items, and evidence appendix. For a requested financial model, report, chart,
CSV, or spreadsheet, create one sourced artifact in the owned analysis
workspace and validate its key checks in the same execution.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
must be `{name, selection, evidence_ref}`: choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. User datasets and assumptions require
current-turn evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains `{schema_version, selection, data, anchor}`. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source, ledger/entity,
currency, unit, period, and scope semantics. Publish derived values with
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
