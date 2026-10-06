# Goal funding operations

Read authoritative state with `goal_definition_read`. The selected account must
belong to this ledger and match the funding-plan currency.

- Creation may include the chosen funding binding in the same proposal. A later
  definition revision replaces the definition, not its account binding.
- Standalone binding, rebind and unbind use `propose_goal_funding_binding_change`.
- Contribution and release use `propose_goal_funds_transfer` only when the Goal read
  shows an active binding. Otherwise prepare binding first and preserve transfer
  intent in the explanation; never imply it was executed.
- Archive a bound Goal with `propose_goal_archive`; archive an unbound Goal through
  `propose_goal_lifecycle_transition`.

`include_account_balance=true` counts the whole live account balance toward the
Goal. False counts only attributed contributions. Use this existing distinction
for a total-balance target versus new accumulation; do not invent a second balance.
Virtual bindings start at zero. Bound money is real ledger money; contributions
reduce the real source account. Retain transfer source provenance and validate
available balance, currencies, settlement and fee pairs through the canonical tools.

An active binding prevents changing the plan currency. To change currency, release
virtual funds, unbind, revise the plan, then bind again with separate approvals.
For a rebind, use the tool's funds-disposition contract. Do not copy obsolete rebind
rules from prior proposals. A binding does not itself authorize a transfer.
