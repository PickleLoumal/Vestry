# Household finance management domain method

## Scope and required inputs

Fix the household, accounts, currency, as-of date, and comparison periods before
calculating. Exclude confirmed movements between accounts within that same ownership
scope from income and spending. A payment-channel label such as "transfer" does
not establish ownership, purpose, salary, business revenue, or consumption. Keep
unknown-purpose flows separate; distinguish posted, pending, and forecast items.
Use canonical balances and product-owned metrics when available; use transaction
detail only for a custom grouping or reconciliation.

Use the ledger's actual categories for a spending breakdown. Fixed obligations,
essential spending, optional spending and one-time items require transaction or
contract detail, or the user's confirmation. If those facts are absent, keep the
classification unknown. Prioritize categories to review by their measured size;
propose a cut conditionally instead of asserting how much is cancellable. Preserve
uncategorized amounts as an explicit bucket.

## Canonical domain definitions

- Posted transactions, pending transactions, forecasts, and recurring obligations
  are different states. Only confirmed internal transfers are asset movements
  rather than household income/spending. Channel totals are not economic categories.
- Preserve the source's gross inflows/outflows. Refund receipts are cash inflows,
  not new earned income; original refunded payments remain in a gross export.
  Net cash movement, net merchant payments, and verified personal consumption
  are different measures. Do not call an unclassified payment proxy true spending.
- Use original identifiers, explicit refund links, and refund status amounts to
  establish refund scope. A full-refund status covers the original amount; a
  partial-refund status covers only its stated amount. Do not subtract receipts
  for a different population, or count both status refunds and receipt rows twice.
  Period cash refunds and refunds against period purchases can differ. Show an
  unmatched bucket when linking cannot be established; don't invent a match.
- Declared export coverage and first/last observed activity are different. A late
  first payment does not make a declared full month partial. Missing activity
  does not prove a missing export or inactivity outside this payment channel.
- Use the transaction identifier for duplicate checks; separate identifiers may
  describe an original payment and its refund. Inspect merchant AND item/memo
  before classifying a multipurpose platform; expose uncertain categories instead
  of asserting every payment there is dining or household consumption.
- Canonical balances and stable product metrics retain Vestry's definitions;
  transaction detail supports reconciliation and custom groupings, not redefinition.
- Plan, actual, variance, normalized run rate, and scenario are distinct measures.

## Method selection

1. Fix household/account scope, dates, currency, status, and comparison baseline.
2. For a recorded-spending breakdown, reconcile canonical categories to the
   scoped total, including uncategorized amounts. Rank categories to review by
   measured size; affordability, cancellability and future purpose need their
   own evidence. For export/import analysis, reconcile counts, gross movements,
   refunds and ownership before treating the rows as household consumption.
3. Compute the requested comparison or scenarios from that baseline. A budget
   variance answers whether a plan was exceeded; a savings gap answers how much
   income or expense must change. One does not establish the cause of the other.
4. Return the decision supported by those reads and calculations. Add budget,
   obligation, reserve, debt or goal-funding analysis only when needed to resolve
   that decision. Unknown record completeness remains a separate sensitivity,
   not evidence that receipts are missing or a reason to defer the calculation.

## Formulas and decision rules

- Net cash flow equals scoped income less expense. Vestry's Goal and Quant
  savings rate is net cash flow divided by income, expressed as a percentage;
  it is unavailable when income is non-positive. Use that same definition when
  comparing their targets. Savings and investment allocations are separate
  measures, not a replacement numerator for this product metric.
- Budget variance equals actual less plan for each comparable period and category.
  Show both amount and percentage only when the plan denominator is nonzero.
- For recurring obligations, show cadence, next due date, normalized monthly amount,
  and which obligations are already included in transaction history.
- Emergency reserve coverage equals liquid, uncommitted reserve assets divided by
  normalized essential monthly outflow. Keep normal operating float and near-term
  obligations separate from the emergency reserve.
- Idle cash equals eligible liquid cash less emergency reserve, operating float,
  and committed near-term payments. Floor the investable excess at zero and show
  every component of the bridge.
- Debt analysis must separate principal, interest, fees, rate type, minimum payment,
  and maturity. Compare avalanche and snowball schedules using the same cash budget.

## Validation and reconciliation

- Reconcile category totals to the scoped transaction total and opening cash plus
  net cash flow to closing cash, allowing only identified pending/timing differences.
- State the included months and denominator for monthly averages, using declared
  coverage rather than first/last transaction dates. Exclude or explicitly normalize
  a partial period before comparison.
- Recompute every stated share and ratio from its named numerator and denominator;
  a top-counterparty share cannot stand in for the share of all transfers. Check
  narrative totals and exclusions against the actual category bridge.
- Never merge currencies without dated conversion inputs and an explicit base currency.
- Reconcile recurring-obligation projections with transactions already posted so
  the same payment is not counted twice.

## Scenario interpretation and limitations

Use custom summaries for merchant, category, weekday, account, or event analysis.
For scenarios, change only explicit drivers such as income, rent, debt payment,
one-time costs, or savings contribution and roll balances forward period by period.
Do not annualize an incomplete period silently, treat historical averages as
commitments, or compare debt/investment options without liquidity and timing effects.

## Evidence-bearing output requirements

Lead with the requested decision or exception. Select the relevant methods above;
a narrow comparison does not require a full household report. Show the scope,
baseline and calculations that resolve the question, with the assumptions needed
to interpret them. For spending priorities, distinguish a ranked review of the
recorded categories from a confirmed plan to cancel particular payments. The
latter needs transaction or contract details. Each derived value retains its
formula, period and evidence-backed inputs; unresolved categories remain explicit.
