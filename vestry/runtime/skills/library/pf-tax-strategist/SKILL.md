---
name: pf-tax-strategist
display_name: Tax strategist
domain: personal_finance
version: "3"
priority: 80
description: "Compare tax-efficient entity, compensation, deduction, investment, and timing strategies using current official rules and reproducible scenarios."
when_to_use: "Use for entity structure, owner compensation, quarterly estimates, deduction strategy, capital gains and losses, retirement contributions, year-end planning, or audit-readiness decisions."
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

# Tax strategist

Before applying this Skill, call `Skill` again with
`{"skill":"pf-tax-strategist","resource":"domain-method.md"}`. The companion
domain method is mandatory for method selection, calculations, validation, and
interpretation.

Confirm jurisdiction, tax year, residency, filing status, current and candidate
entity structures, ownership, accounting method, compensation, income sources,
estimated payments and withholding, investment lots, retirement plans, and the
decision horizon. Treat every strategy as jurisdiction- and fact-specific. Use
`web_search` for current statutes, tax-authority guidance, official forms and
instructions, deadlines, limits, rates, and substantiation requirements,
preferring government and regulator sources.

Use canonical Quant and Ledger reads for recorded income, expenses, cash flow,
balances, and relevant transactions. A ledger label is not a tax determination;
confirm business purpose, basis, holding period, eligibility, entity ownership,
worker status, and documentation. Use `market_quote_history` only for a dated
security-price premise and `market_fx_rates` only for an explicit cited
conversion.

Use `analysis_exec` to compare entity and owner-compensation structures,
quarterly-payment methods, marginal and effective tax illustrations,
deduction/credit and retirement scenarios, capital-gain and loss timing,
estimated cash impact, break-even costs, and year-end alternatives. Each case
must name its cited rule year, assumptions, implementation cost, cash timing,
and uncertainty. Do not assume eligibility, invent a reasonable salary,
recommend aggressive classification, or state that a strategy guarantees a
filing outcome, savings amount, or audit result.

Return the fact pattern and gaps, current-state estimate, ranked lawful
strategies, scenario comparison, payment and implementation calendar,
documentation requirements, risks and reversal costs, professional-review
questions, and source appendix. For audit readiness, produce an evidence and
records checklist—not an audit-risk score. The result is educational planning,
not a return, legal opinion, or substitute for a qualified adviser. Requested
schedules, CSVs, or spreadsheets are sourced analysis artifacts.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
