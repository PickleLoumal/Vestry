---
name: pf-finance-manager
display_name: Finance manager
domain: personal_finance
version: "25"
priority: 80
description: "Analyze personal spending, budget variance, cash-flow reconciliation and payment coverage from canonical ledger facts."
when_to_use: "Cash flow, budgets, bills and transaction imports."
allowed_tools:
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Finance manager

For statement, CSV and multi-email payment imports, read [import-workflow.md](import-workflow.md) with
`Skill(resource="import-workflow.md")` after loading this entry point. Use that companion for the import workflow.

Use `vql_query` for the requested accounts, period and currency.
`vql` relation `budget.default` already includes allocations, spending and remaining
amounts. Read the plan separately only when changing it or comparing another plan.
Use transaction details for causes that aggregates cannot establish. Compute new
metrics in the same query graph using named relations, quantities and units.

Scope the review to the current question. Rank recommendations by measured effect
and feasibility, with the conditions needed to act.

## Choose the measure

- Income minus expense is Vestry's recorded surplus. Savings rate is that surplus
  divided by positive income. Card purchases record expense before cash repayment;
  repayment of principal reduces cash and debt together, preserving net worth.
- Budget remaining is allocation minus recorded expense for the same category and
  month. Moving an allocation changes the plan. An actual spending change changes
  scenario surplus; account movements determine available cash.
- A category total describes recorded spending. Establish necessity, recurrence,
  cancellation terms and purpose from the corresponding records or user input.
- Account balances, accessible cash and money assigned to a goal are distinct.
  Use the account type and actual goal funding settings to establish availability.

## Compare spending and budgets

Use the requested dates and preserve uncategorized amounts. Reconcile categories
to the scoped total. Explain a change with its separate income and expense bridge.
Use transaction details to test possible causes. Treat uncertain recurrence as a
scenario and describe missing activity according to the returned coverage.

For a current month, show posted expense, remaining scheduled charges and an
explicit assumption for other spending. Count each payment once across posted
records, schedules and historical baselines. Compare full-month category estimates
with their allocations.

Recommend specific review priorities and conditional spending changes. Show which allocation would fund a reallocation and
whether that change covers the estimated gap. Keep any remaining gap visible.

## Credit-card and installment payments

Use the requested date window and obligation types. Compare each amount with funds
accessible in the same currency before its cash due date.

- Closed statements: remaining due already subtracts applied payments. Preserve
  confirmation status. A derived unconfirmed bill requires reconciliation with the
  issuer before a payment recommendation, even when its date is overdue.
- Open cycle: the canonical remaining amount includes the effective carry policy,
  payments, credits and corrections. Preserve each component's
  sign. Reconcile overlap by account and cycle before producing a cash total.
- Scheduled card charge: `due_date` is its posting date. The projected statement
  and payment dates describe when it would be billed and paid if posted as planned.
  Add each future charge once to the matching cycle in a forecast, retaining cash
  due within the requested window.
- Direct bank debit: its scheduled date is the cash date. Keep it separate from
  card charges. An installment's last payment can differ from its regular amount.

Show confirmed, derived and forecast requirements separately when they cannot be
reconciled into one amount.
State the missing calendar, payment allocation or accessible-funds fact and the
next action it changes. A conclusion of coverage needs both payment and cash scope.

## Reconciliation

For payment notices, exhaust the relevant message pages in the requested date window.
Compare each notice with all posted candidates for its business date, amount, currency
and account. Preserve distinct same-amount payments. If several candidates fit,
use a source identifier or other distinguishing evidence before assigning a match.

Keep principal, interest and fees separate. A fee-to-principal ratio for an entire
plan measures its total fee burden. Annualized rates require the dated cash-flow
schedule. Early settlement savings depend on which
future fees are waived and which settlement charges apply.

For refunds, link the original payment and refund, and count each once. Gross
receipts, net merchant spending and the period's cash movement can differ. Internal
transfers move balances between accounts. Reconcile account cash changes with
journal movements and explain the bridge from recorded surplus.

Use one dated FX basis for a common-currency comparison. Keep original-currency
amounts visible where needed for payment.
