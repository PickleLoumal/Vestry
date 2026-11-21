# Goal funding operations

Read current bindings and funding state with `vql` relation `goal.default`. Read
`goal.definitions` for definition changes. The selected account must
belong to this ledger and match the funding-plan currency.

- Creation may include the chosen funding binding in the same command. A later
  definition revision replaces the definition and preserves its account binding.
- Standalone binding, rebind and unbind use VQL `goal.funding`.
- Contribution and release use VQL `goal.transfer` only when the Goal read
  shows an active binding. Otherwise prepare binding first and preserve transfer
  intent as the pending next action.
- Archive a bound Goal with VQL `goal.archive`; archive an unbound Goal through
  VQL `goal.transition`.

`include_account_balance=true` counts the whole live account balance toward the
Goal. False counts only attributed contributions. Use this existing distinction
for a total-balance target versus new accumulation.
Virtual bindings start at zero. Bound money is real ledger money; contributions
reduce the real source account. Retain transfer source provenance and validate
available balance, currencies, settlement and fee pairs through the canonical tools.

An active binding prevents changing the plan currency. To change currency, release
virtual funds, unbind, revise the plan, then bind again in that order.
For a rebind, use the tool's funds-disposition contract. Submit each requested transfer through `goal.transfer`.
