---
name: pf-finance-manager
display_name: Finance manager
domain: personal_finance
version: "31"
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

- Monthly surplus is ledger income minus included expense. Savings rate divides
  that surplus by positive income. Earmarking principal reduces available cash;
  the debt balance changes when payment posts. If asked for both amounts,
  publish the ledger surplus and the cash available after the reserve.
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

For dated surplus or liquidity, use the `financial.projection` relation. Its
calendar defaults to the month containing `as_of`. Omit both bounds for that
month. Custom windows include their first and last dates. The ledger basis
reads the liquid balance at close of `as_of`, included flows since
`start_date` and known future events through `end_date` (up to 365 days). Use
`opening` only for a standalone hypothetical case with both balances supplied.
Use `projection_events` for occurrence keys and `projection_days` for the path.
Query sibling views together with the same parameters to share a snapshot.

- **Known rates or a revised budget.** Supply one undated base in `daily` and
  dated replacements such as travel. Send dates, never hand-count days. For
  every eligible expense put the occurrence key in `included` or `additional`
  according to the user's budget. Resolve ambiguous coverage before concluding.
  Enter only incremental events. Record principal separately from interest.
  A settlement changes cash on its own date. Unknown timing stays unknown.
- **Changing one condition.** Use `vql_query.revise` on the current version.
  Specify a result ID to select between alternatives. Add new rates with `daily`.
  Change a named rate with its original unit and the current user's quantity
  `ref` when available. Use `add_events` for a new payment and `settlements` for
  a new cash date. Move an expense into or out of daily spending with its
  key in `included` or `additional`. Use `branch=true` for an earlier alternative.
  Compare saved result IDs via `program.reuse`.
- **Delivery.** Read `ending_surplus` and `ending_cash` separately. For a
  request for amounts, dates or scheduled items add `deliver` alongside the
  projection or revision. Select summary keys in `fields` and set `language`
  to `zh` or `en`. Set `deliver.include_events=true` for the dated ledger events.
  For a comparison use named projections in `program.queries` and select their
  common summary fields in `program.deliver`.
  For coverage check `minimum_cash`, `first_shortfall`, `reserve_headroom` and
  `issues`. For the maximum payment, supply `payment_test` with `payment_date`
  and read `payment_capacity`, `binding_date` and `minimum_at_capacity`.
  When the user asks what happens above the maximum, set the positive
  increment in `payment_test.excess`. Include `tested_payment`, `tested_minimum`
  and `tested_shortfall` in the same delivery. Delivery ends the turn.
  To explore all dates read `projection_days.payment_capacity`
  and `binding_date` on the candidate date before adding it. The latter is the
  first close that limits this payment. This keeps all future daily closes
  at or above the reserve. A null capacity means the path is incomplete or
  already breaches the reserve. State settlement assumptions. Daily closes
  cannot establish the order of same-day payments.
- **Missing daily budget.** The known flows establish how much remains **before
  daily spending**. Give that amount under that name. If estimating from the
  household's actual pace or budget, state that basis alongside the conditional
  estimate. Attribute a shortfall only to a contribution computed on that basis.
- **A previous estimate.** Reuse its bound value. For an older plain-text plan,
  establish the original dated projection before applying changes.

For a spending cut, identify what can still change within the period. Only
compare with allocations when the question is about the budget. For a
reallocation, identify the funding category and the remaining gap.

## Credit-card and installment payments

For cash needed before a receipt, use the obligations payable before its arrival.
Use the payment dates and amounts already given. If an obligation's due date is
unknown, show how including it changes the cash requirement. To calculate an
additional funding gap, offset cash already available in that currency.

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
