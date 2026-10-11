---
name: pf-net-worth
display_name: Net worth
domain: personal_finance
version: "4"
priority: 80
description: "Produce an evidence-backed point-in-time net-worth statement and comparable change analysis from canonical balances and explicit external assets or liabilities."
when_to_use: "Use for net worth, assets and liabilities, balance-sheet composition, account coverage gaps, or change between comparable balance snapshots."
allowed_tools:
  - quant_get_balance
  - quant_account_snapshot
  - ledger_accounts_read
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Net worth

Confirm the as-of date, reporting currency, included household/entity scope,
and whether jointly owned or off-ledger items belong in the statement. Use
`quant_get_balance` with account breakdown as the canonical ledger source for
net worth, assets, liabilities, and liquid assets. Use `ledger_accounts_read`
to identify ledger coverage and `quant_account_snapshot` only for a specific
account the user asks to inspect. Never reconstruct current balances from
transaction activity.

Treat property, vehicles, private-company interests, pensions, external
brokerage accounts, loans, and other off-ledger items as unavailable unless the
user supplies a current amount or asks for a cited public estimate. Use
`web_search` only for that explicit public estimate and label its date,
methodology, and uncertainty. Use `market_fx_rates` for an explicit cited
conversion; retain the original currency and rate date.

Use `analysis_exec` to combine canonical balances with current-turn
user-provided external items, normalize currencies, calculate subtotals,
composition ratios, liquidity, and changes between genuinely comparable dated
snapshots. A current balance plus historical cash flow does not prove
historical net worth. If the previous snapshot has a different scope, disclose
the difference or use comparison scope rather than presenting a clean growth
rate.

Return the as-of date and scope, assets and liabilities by category/account,
totals, net worth, liquid assets, off-ledger assumptions, coverage gaps, and—
only when supported—a change bridge to a comparable prior snapshot. A requested
CSV, chart, or spreadsheet is generated as a sourced analysis artifact.

## Analysis contract

Use the `analysis_exec` tool contract and the always-loaded Evidence authoring
contract for inputs, results, and citations. Analysis does not authorize ledger
changes, private-storage access, package installation, or calls to external
providers from analysis code. Missing observations remain unavailable; keep
assumptions explicit rather than substituting them for source facts.
