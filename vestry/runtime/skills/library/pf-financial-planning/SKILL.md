---
name: pf-financial-planning
display_name: Financial planning
version: "2"
priority: 72
description: "Build an evidence-backed household or owner-operated-business financial plan covering cash flow, budgets, reserves, targets, and decision scenarios."
when_to_use: "Use for financial baselines, budgets, revenue and expense forecasts, cash planning, reserve targets, owner compensation, break-even analysis, or recurring financial reviews."
allowed_tools:
  - quant_get_balance
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - ledger_transactions_query
  - ledger_upcoming_payments_read
  - budget_get_plan
  - budget_analyze_execution
  - budget_history_read
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Financial planning

Before applying this Skill, call `Skill` again with
`{"skill":"pf-financial-planning","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Confirm whether the plan covers a household, owner-operated business, or both;
the planning as-of date; currency; time horizon; recurring and one-time cash
flows; owner draw or compensation; tax jurisdiction; reserve policy; and the
user's goals and constraints. Keep business and personal scopes separate, then
show any explicit transfer between them.

Use canonical Quant, Ledger, upcoming-payment, and Budget reads for Vestry
facts. Use `budget_history_read` for completed-month comparisons and keep the
partial current month distinct. Use `web_search` only for current external
rules, rates, deadlines, or planning research, preferring official sources.
Use `market_fx_rates` for a dated cited conversion.

Use `analysis_exec` to build the baseline, normalize recurring and lumpy cash
flows, calculate margins and break-even revenue, forecast cash, model
collections and payment timing, compare budget with actuals, derive reserve
ranges, calculate target gaps, and run downside/base/upside scenarios. Show
assumptions and sensitivity instead of treating generic percentage rules as
facts. Missing income, expense, tax, or timing data remains unavailable rather
than becoming a zero or a favorable state.

Return the current baseline, monthly plan, cash-flow forecast, reserve and
runway view, financial targets, scenario risks, prioritized decisions,
monitoring cadence, and evidence appendix. Recommendations do not mutate a
budget or ledger. A requested plan, table, chart, CSV, or spreadsheet is a
sourced analysis artifact.

## Analysis contract

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
must be `{name, selection, evidence_ref}`: choose `value` for one canonical
quantity or literal, `record` for its complete evidence row, or `result` for
the full immutable tool result. User goals, off-ledger cash flows, and planning
assumptions require current-turn evidence references.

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
