---
name: pf-tax-planning
display_name: Tax planning
version: "2"
priority: 72
description: "Build an educational, jurisdiction-specific tax planning model from current official rules and explicit income, expense, entity, and timing evidence."
when_to_use: "Use for estimated taxes, withholding or reserves, deductions, retirement contributions, entity-election illustrations, year-end timing, or tax payment planning."
allowed_tools:
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - ledger_transactions_query
  - market_quote_history
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Tax planning

Before applying this Skill, call `Skill` again with
`{"skill":"pf-tax-planning","resource":"domain-method.md"}`. The companion
domain method is mandatory for method selection, calculations, validation, and
interpretation.

Tax rules are high-stakes and change over time. Confirm the jurisdiction,
taxpayer/entity type, tax year, filing status, accounting method, residency,
income sources, payment history, and requested decision. Use `web_search` for
current statutes, tax-authority guidance, official forms and instructions,
deadlines, thresholds, contribution limits, rates, and inflation adjustments.
Prefer the competent tax authority and government sources; identify the tax
year and retrieval date for every rule.

Use canonical Quant and Ledger reads for the user's recorded income, expenses,
cash flow, balance, and relevant source transactions. Ledger categories are
bookkeeping facts, not automatic tax classifications. Ask the user to confirm
business purpose, substantiation, ownership, entity treatment, prior-year tax,
withholding, and off-ledger items. Use `market_quote_history` only for an
explicit dated security-price premise and `market_fx_rates` only for a cited
currency conversion.

Use `analysis_exec` for income and deduction schedules, bracketed tax
illustrations, self-employment or payroll components, safe-harbor comparisons,
quarterly payments, reserve needs, retirement contribution scenarios, entity-
election comparisons, timing alternatives, and sensitivity. Encode the cited
rule and tax year in the assumptions. Do not reuse stale limits, assume a
deduction is eligible, classify workers, or promise savings or penalty
avoidance from incomplete facts.

Return scope and missing facts, current-year projection, payment/reserve
calendar, candidate deductions with substantiation questions, retirement and
entity scenarios when requested, year-end choices, deadlines, risks, questions
for a qualified tax professional, and source appendix. Label the result as
educational planning rather than a return, filing instruction, or legal
opinion. A requested schedule, CSV, or spreadsheet is a sourced artifact.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
must be `{name, selection, evidence_ref}`: choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. User tax facts and assumptions require
current-turn evidence references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains `{schema_version, selection, data, anchor}`. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source, authority, tax year,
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
