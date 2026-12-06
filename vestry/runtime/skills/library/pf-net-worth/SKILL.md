---
name: pf-net-worth
display_name: Net worth
domain: personal_finance
version: "7"
priority: 80
description: "Produce an evidence-backed point-in-time net-worth statement and comparable change analysis from canonical balances and explicit external assets or liabilities."
when_to_use: "Use for net worth, assets and liabilities, balance-sheet composition, account coverage gaps, historical balance repair, or change between comparable balance snapshots."
allowed_tools:
  - market_fx_rates
  - web_search
  - vql_query
  - vql_describe
  - vql_propose
  - vql_write
  - analysis_exec
  - analysis_write
---

# Net worth

Confirm the as-of date, reporting currency, included household/entity scope,
and whether jointly owned or off-ledger items belong in the statement. Use
`vql` relation `financial.balance` with account breakdown as the canonical ledger source for
net worth, assets, liabilities, and liquid assets. Use `vql` relation `account.default`
to identify ledger coverage and filter its `id` column for a specific
account the user asks to inspect. Never reconstruct current balances from
transaction activity.

Treat property, vehicles, private-company interests, pensions, external
brokerage accounts, loans, and other off-ledger items as unavailable unless the
user supplies a current amount or asks for a cited public estimate. Use
`web_search` only for that explicit public estimate and label its date,
methodology, and uncertainty. Use `market_fx_rates` for an explicit cited
conversion; retain the original currency and rate date.

Use `vql_query` to compare balance snapshots at the requested dates. Use typed source
references for external values when available and VQL metrics for comparable subtotals,
composition ratios and changes. Preserve each conversion date and currency. A current balance plus historical cash flow does not prove
historical net worth. If the previous snapshot has a different scope, disclose
the difference or use comparison scope rather than presenting a clean growth
rate.

For historical wealth repair, read `ledger.history_candidates`, `ledger.history_before` and `ledger.history_after` at the same `as_of` and `coverage_start`. For `ledger.repair_history` in an approval mode, submit the returned `preview_ref`. In Unlimited mode, supply the verified `as_of` and `coverage_start`; omit optional compensation removal unless requested. Explain assumptions about current balances and movement coverage when they affect the repair.

A requested
CSV, chart, or spreadsheet is generated as a sourced analysis artifact.
