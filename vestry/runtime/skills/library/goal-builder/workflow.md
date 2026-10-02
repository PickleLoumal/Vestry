# Workflow

## 1. Read authoritative state

Call `goal_portfolio_read`. For a definition change, also call `goal_factor_catalog_read`; for an existing Goal, call `goal_definition_read`. Read ledger accounts and cash flow only when funding or the recommendation depends on them. Never ask the user to restate returned facts.

## 2. Classify the requested state change

- Meaning, purpose, priority, factors, boundaries, windows, or funding target → definition change.
- Active/paused/archived → lifecycle transition.
- Bind/rebind/unbind a funding account → funding binding change.
- Money entering or leaving an existing funding account → funds transfer.
- Archive a Goal that has a funding binding → atomic archive.

Do not combine these into one generic change proposal. If the request genuinely requires multiple state machines, prepare one proposal now and state which separate action remains.

## 3. Resolve material choices

Use `ask_user_question` only for choices that change the definition or money movement. Derive a concise title when intent is clear. Never ask the user to choose a metric key the factor catalog or stated intent resolves.

When the user explicitly asks to connect or bind a selected Goal to exactly one resolved `@account`, the material binding choices are already supplied. Resolve that account's authoritative id and currency, then call `propose_goal_funding_binding_change` with `action=bind`, `funding_mode=existing`, and `existing_account_id`. Do not ask the user to confirm the same Goal or account again, and do not call a balance tool as a prerequisite to binding.

For a definition, establish:

1. purpose and priority (`none | urgent | high | medium | low`);
2. effective date;
3. factors and observation windows;
4. exactly one presentation-primary factor;
5. whether each revisioned factor is enabled, then required or informational;
6. healthy and critical boundaries;
7. optional funding plan currency and target intent.

## 4. Validate funding

An existing binding uses the whole live account balance only when the Goal read returns `include_account_balance=true`; otherwise current funding consists of attributed contributions. Use the returned current funding amount, and keep it distinct from the account total balance. A virtual binding starts at zero and moves only through Goal funding operations. Its currency must match the current funding plan. An active binding prevents removing or changing the plan currency. For a currency change, release virtual funds, unbind, revise the definition, then bind again; do not describe this as one cross-currency rebind.

Before any contribution or release proposal, the authoritative Goal read must show the active funding binding. If no binding exists, do not call `propose_goal_funds_transfer`: prepare the binding proposal first when the user supplied a resolvable account, and state that the requested transfer remains a separate action after binding approval. Only after a binding exists, verify the transfer account, available balance, currency, settlement, and fee pair. Preserve source provenance.

## 5. Propose once

- Create/revise definition: `propose_goal_definition_change`.
- Change lifecycle: `propose_goal_lifecycle_transition`.
- Bind/rebind/unbind: `propose_goal_funding_binding_change`.
- Contribute/release: `propose_goal_funds_transfer`.
- Archive a bound Goal: `propose_goal_archive`.

Stop after the returned proposal token. Do not claim the change executed.
