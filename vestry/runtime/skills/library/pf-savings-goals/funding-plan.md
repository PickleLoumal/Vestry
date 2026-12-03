# Goal funding from the personal ledger

Use `vql` relation `goal.definitions` for a Goal's definition. Read `vql` relation `goal.default` for
current bindings, comparisons or shared funding commitments. Read other sources for
missing inputs needed by the decision, and preserve their as-of dates.

Explain three separate results:

- Factor health compares each current metric with its configured threshold.
  A positive surplus does not by itself satisfy a higher savings-rate target.
- Funding progress compares recorded goal funding with the monetary target.
  A healthy metric is not money contributed to the goal.
- Bound account balances count toward funding only according to the goal's
  `include_account_balance` setting. A binding does not prove that money is
  immediately withdrawable or reserved exclusively for that goal.

For the user's future income and expense scenario, calculate periodic surplus,
cumulative surplus and funding gap. If the target is already met, show the surplus
rather than a negative required contribution. Keep the user's time horizon and
objective unchanged.

If the user asks to reserve bill payments, reconcile the cash schedule by account
and due date. Separate the resulting cash available for a goal from changes in
net worth. Paying debt principal reduces cash and liabilities together; do not
subtract it again from an income-minus-expense estimate of net-worth change.
Avoid counting both an accrued expense and its card repayment as new expense.

Account for known commitments that compete for the same funds. Explain any gap
between recorded surplus and available cash, and identify what must be known to
close it. Broaden the analysis only when it can change this funding decision.

## Build a contribution plan

Resolve whether the target means new accumulation during the plan or a total
asset balance at the deadline. Use already supplied answers. Ask one material
question when this distinction changes the required contribution. Do not replace
that question with a long purpose/priority questionnaire. Default unspecified
priority to `none`; do not ask the user for catalog keys.

Use income, spending, existing commitments, current goal funding and dates from
available evidence. Label self-reported estimates as estimates; they are not
ledger transactions or current factor observations. Do not repeat source reads
for data already present. Use one `vql_query` program with source references, scenario assumptions and metrics for related calculations:
first bind prose amounts to named values with their intended units and cadence,
then derive results from those names. A monthly income is a rate; the target
is a total. This avoids reinterpreting the same input in later expressions.

Choose calculations for the decision. Keep each ratio's numerator, denominator
and period explicit; a contribution's share of surplus is not the savings rate.

Calculate the target gap using only funding that counts toward this Goal. Derive
the monthly contribution from the gap and number of planned monthly contributions;
state the counting convention and round in the plan currency. New accumulation
starts from zero unless the user specifies qualifying starting funds.
Assess whether the contribution fits the user's constraints, using the scenario
and tradeoff reasoning in `goal-builder`.
For a fixed contribution C, affordability is `I - E >= C`. The break-even expense
is `I - C`; the break-even income is `E + C`. Use this margin to explain risk.
A smaller adverse change consumes buffer; only a change beyond it creates a shortfall.
The ratio `C / I` is a benchmark at the scenario income, not a universal minimum
savings rate. If income changes, the same savings rate produces a different cash
amount. A rate difference is percentage points; multiply it by the same income
before describing a cash difference.

For constant rates and level payments, use the native pmt, fv and nper expressions
with rates and payments on the same cadence.

Use `goal-builder` for selecting the Goal's tracking factors. A calculation used
to assess this plan need not become an ongoing factor. A trailing-window average
describes that window; it cannot guarantee an individual month's contribution.

Record the agreed start date, deadline and monthly contribution in the existing
funding plan. Distinguish a recorded plan from completed or automatic transfers.
Include the chosen funding account and balance-inclusion basis in the same create
proposal as the plan and factor combination. One approval creates and binds the
Goal atomically. Creation does not transfer money.
