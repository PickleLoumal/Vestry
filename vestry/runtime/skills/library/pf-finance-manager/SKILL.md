---
name: pf-finance-manager
display_name: Finance manager
domain: personal_finance
version: "20"
priority: 80
description: "Analyze personal spending, budget variance, cash-flow reconciliation and payment coverage from canonical ledger facts."
when_to_use: "Cash flow, budgets, bills and transaction imports."
allowed_tools:
  - ledger_transactions_query
  - ledger_accounts_read
  - ledger_subscriptions_read
  - ledger_upcoming_payments_read
  - ledger_card_statement_read
  - ledger_merchant_spending_summary
  - quant_get_cashflow
  - quant_get_income
  - quant_get_expenses
  - quant_get_balance
  - budget_get_plan
  - budget_analyze_execution
  - analysis_exec
  - analysis_write
---

# Finance manager

For statement/CSV imports, read [import-workflow.md](import-workflow.md) with
`Skill(resource="import-workflow.md")` after loading this entry point. Resume
that workflow without loading unrelated spending-analysis instructions.

Use canonical reads for the requested accounts, period and currency.
`budget_analyze_execution` already includes allocations, spending and remaining
amounts. Read the plan separately only when changing it or comparing another plan.
Use transaction details for causes that aggregates cannot establish. Use
`analysis_exec` for new arithmetic, reusing available quantities and its contract.

Answer the current question. A spending review does not require a goal review;
a payment review does not require a budget review. Rank recommendations by
measured effect and feasibility. State conditions needed to act alongside them.

## Choose the measure

- Income minus expense is Vestry's recorded surplus. Savings rate is that surplus
  divided by positive income. Neither measure is a bank-account cash movement:
  card purchases record expense before cash repayment; repayment of principal
  reduces cash and debt together and does not reduce net worth again.
- Budget remaining is allocation minus recorded expense for the same category and
  month. It is not cash available. Moving an allocation changes the plan, not the
  expense or surplus; only an actual spending change changes the scenario surplus.
- A category total describes recorded spending. A category name or repeated amount
  does not establish necessity, recurrence, cancellation terms or the user's motive.
- Account balances, accessible cash and money assigned to a goal are distinct.
  Use the account type and actual goal funding settings; a name is not a restriction.

## Compare spending and budgets

Use the requested dates and preserve uncategorized amounts. Reconcile categories
to the scoped total. Explain a change with its separate income and expense bridge.
Use transaction details to test possible causes. Describe uncertain recurrence as
a scenario, not as a finding. No recorded activity does not prove an incomplete
export, a duplicate charge, or no future cost.

For a current month, show posted expense, remaining scheduled charges and an
explicit assumption for other spending. Do not add a scheduled payment already
posted, or add a recurring item again when it is included in the historical
baseline. Compare the resulting category estimates with their allocations. A
partial month's low utilization cannot establish that the final month fits.

Recommend specific review priorities and conditional spending changes. An expense
amount is not spare budget. Show which allocation would fund a reallocation and
whether that change covers the estimated gap. Keep any remaining gap visible.

## Credit-card and installment payments

Use the requested date window and obligation types. Compare each amount with funds
accessible in the same currency before its cash due date.

- Closed statements: remaining due already subtracts applied payments. Preserve
  confirmation status. A derived unconfirmed bill requires reconciliation with the
  issuer before a payment recommendation, even when its date is overdue.
- Open cycle: the canonical remaining amount includes the effective carry policy,
  payments, credits and corrections. It is not just new purchases and is not an
  independent bill to add to every older unpaid statement. Preserve each component's
  sign. Reconcile overlap by account and cycle before producing a cash total.
- Scheduled card charge: `due_date` is its posting date. The projected statement
  and payment dates describe when it would be billed and paid if posted as planned.
  A future charge is not yet in today's open-cycle amount. Add it once to the
  matching cycle in a forecast; exclude cash due beyond the requested window.
- Direct bank debit: its scheduled date is the cash date. Keep it separate from
  card charges. An installment's last payment can differ from its regular amount.

Show confirmed, derived and forecast requirements separately when they cannot be
reconciled into one amount. Do not label their sum a requirement or an upper bound.
State the missing calendar, payment allocation or accessible-funds fact and the
next action it changes. A conclusion of coverage needs both payment and cash scope.

## Reconcile without changing definitions

Keep principal, interest and fees separate. A fee-to-principal ratio for an entire
plan is not an annual percentage rate. Early settlement savings depend on which
future fees are waived and which settlement charges apply.

For refunds, link the original payment and refund, and count each once. Gross
receipts, net merchant spending and the period's cash movement can differ. Internal
transfers are not income or expense. Compare account cash changes with their
journal movements; do not force income minus expense to equal the change in cash.

Use one dated FX basis for a common-currency comparison. Keep original-currency
amounts visible where needed for payment.
