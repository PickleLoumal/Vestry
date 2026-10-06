# Goal funding from the personal ledger

Read `goal_portfolio_read` for the current goal definitions, factor values,
thresholds, funding and account bindings. Use its as-of dates. Read other sources
only for inputs absent from that result or needed for the requested scenario.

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

Show the effect of the requested funding choice on each goal. Do not allocate the
same cash to two goals. Explain any gap between recorded surplus and available
cash, and identify what must be known to close it. Add competing goals, returns,
inflation or external rules only when the user asks for them and the data supports
that analysis. Produce the requested comparison without inventing a broader plan.
