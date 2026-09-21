---
name: pf-net-worth
display_name: Net worth
version: "2"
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

Use only Vestry tools for facts. Resolve searchable reads by exact name with
`tool_search` and invoke them through `use_tool`. Every `analysis_exec` input
object must be `{name, selection, evidence_ref}`: choose `value` for one
canonical quantity or literal, `record` for its complete evidence row, or
`result` for the full immutable tool result. Current user balances, ownership
fractions, FX assumptions, and prior snapshots must use current-turn evidence
references.

Each projected JSON file listed in `$VESTRY_DATA_DIR/_manifest.json` contains
`{schema_version, selection, data, anchor}`. Read the files listed in `$VESTRY_DATA_DIR/_manifest.json` and inspect `anchor` for source,
currency, unit, ledger, and as-of semantics. Publish derived values with
`$VESTRY_RESULTS_PATH`, including unit, currency when applicable, precision, rounding,
and `scope_relation="comparison"` when scopes differ. The runtime binds the complete inherited data manifest and execution receipt
automatically.

If execution returns `running`, continue it with `analysis_write`. Use
`analysis_write` with `terminate: true` only when the result is no longer needed. Create files only
with `$VESTRY_OUTPUTS_DIR` and expose requested files with `$VESTRY_RESULTS_PATH`. Never
install packages, use external application, access private
storage, or call providers from Python.
