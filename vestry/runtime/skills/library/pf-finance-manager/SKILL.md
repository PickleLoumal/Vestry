---
name: pf-finance-manager
display_name: Finance manager
domain: personal_finance
version: "27"
priority: 91
description: "Analyze personal spending, budget variance, cash-flow reconciliation and payment coverage from canonical ledger facts."
when_to_use: "Load before querying spending, comparing budgets, forecasting cash or reconciling bills."
allowed_tools:
  - vql_query
  - vql_describe
  - analysis_exec
  - analysis_write
---

# Finance manager

For transaction imports from a file or email, read [import-workflow.md](import-workflow.md).

Use `vql_query` for the requested accounts, period and currency.
`vql` relation `budget.default` already includes allocations, spending and remaining
amounts. Read the plan separately only when changing it or comparing another plan.
Use transaction details for causes that aggregates cannot establish. Compute new
metrics in the same query graph using named relations, quantities and units.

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

## Answer the financial question

For a spending lookup, total the posted rows for the requested category path, dates,
currency and inclusion rules. For all expenses, filter `transaction_type=expense`.
The narrower `entry_kind=expense` drops foreign purchases. Group by currency or use
the reporting amount. Get the total and count before narrowing to examples. Name a purchase if it explains the total. For example, “这周买菜花了
186 港元，其中 120 港元用来买鱼。” Use the actual cells for both figures.
Once the scoped total is established, finish the lookup.

For a comparison, align the two periods and measures. Give the difference, then
identify the records that account for it. Check the direction of each claimed driver against the signed
difference. Keep uncategorized amounts in the bridge.
If payment timing or incomplete coverage changes the interpretation, explain how.
A booking date establishes when the charge posted. Establish the travel or service date from the itinerary before attributing a difference to timing. For example, “两个月的会费一样，差额来自这次续费加租的储物柜。”

For a forecast, place the estimate alongside the assumption that drives it. Build
from posted amounts, remaining scheduled charges and an explicit basis for other
spending. Count each payment once. For a proposed cut, specify the period, what
spending would change and what income stays fixed. If the user supplies a baseline,
calculate their scenario on that basis. Label any alternative drawn from different dates. Show another case when it changes
the decision. Compare projected spending with allocations when assessing a budget;
for a reallocation, identify the funding category and any gap left.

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

Identify the two independent sources first. A statement calculated from those same
transactions checks the arithmetic within the ledger. To confirm a bank match,
obtain the issuer's line. Give the match or open difference, identify any exceptions
and name the missing evidence once. For recurrence, report the pattern in the
observed period. For example, “账本里只找到这一次扣款。还缺银行结单上的商户名，暂时只能核到账本这一侧。”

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
