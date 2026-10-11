---
name: pf-financial-planning
display_name: Financial planning
domain: personal_finance
version: "4"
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

Answer the requested planning decision with the baseline, calculations and
conditions it needs. A full plan can include monthly cash flow, reserves,
targets, scenarios and monitoring; those are not mandatory sections for a
narrow question. Recommendations do not mutate a budget or ledger. A requested
plan, table, chart, CSV, or spreadsheet is a sourced analysis artifact.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
