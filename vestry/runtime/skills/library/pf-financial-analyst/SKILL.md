---
name: pf-financial-analyst
display_name: Financial analyst
domain: personal_finance
version: "4"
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

Return the analysis needed to resolve the question, with its scope, source
baseline, calculations and implications. Ratios, forecasts, valuation, scenarios
and monitoring belong only where requested or necessary to that decision. For a
requested financial model, report, chart, CSV, or spreadsheet, create one sourced
artifact in the owned analysis workspace and validate its key checks in the same
execution.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
