# Household finance management domain method

## Scope and required inputs

Fix the household, accounts, currency, as-of date, and comparison periods before
calculating. Exclude confirmed movements between accounts within that same ownership
scope from income and spending. A payment-channel label such as "transfer" does
not establish ownership, purpose, salary, business revenue, or consumption. Keep
unknown-purpose flows separate; distinguish posted, pending, and forecast items.
Use canonical balances and product-owned metrics when available; use transaction
detail only for a custom grouping or reconciliation.

Classify cash flows consistently into income, essential fixed spending, essential
variable spending, discretionary spending, debt service, saving/investing, taxes,
and one-time items. Preserve uncategorized amounts as an explicit bucket.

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
- Emergency reserve, operating float, committed near-term cash, goal balances, and
  investable excess are mutually exclusive allocations of eligible liquid assets.
- Plan, actual, variance, normalized run rate, and scenario are distinct measures.

## Ordered analysis workflow

1. Fix household/account scope, dates, currency, status, and comparison baseline.
2. Reconcile available export counts and gross totals with parsed rows, then
   construct separate bridges for net cash and economic categories. Reconcile
   opening/closing balances only if the source actually supplies them. Preserve
   status, ownership, refund, currency, and declared-period boundaries.
3. Classify income and spending with uncategorized amounts visible.
4. Compare actual cash flow, budget, recurring obligations, reserve, debt, and goals.
5. Build only requested custom groupings or scenarios and trace them back to the
   reconciled baseline.

## Formulas and decision rules

- Net cash flow equals inflows less outflows for the stated scope. Savings rate
  equals saving and investing divided by the selected net or gross income basis;
  state the basis and avoid treating debt principal as consumption.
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

Lead with the requested decision or exception, then show scope/date/currency,
baseline, category and cash bridges, recurring obligations, reserve/idle-cash
components, scenario effect, and the small number of actions that materially change
the result. Each derived value identifies formula, period, classification, and
evidence-backed inputs; unresolved categories remain explicit.
