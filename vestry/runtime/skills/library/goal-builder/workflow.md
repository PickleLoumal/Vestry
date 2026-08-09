# Workflow

## 1. Read authoritative state

Call `goal_portfolio_read`. For a definition change, also call `goal_factor_catalog_read`; for an existing Goal, call `goal_definition_read`. Read ledger accounts and cash flow only when funding or the recommendation depends on them. Never ask the user to restate returned facts.

## 2. Classify the requested state change

- Meaning, purpose, importance, factors, boundaries, windows, or funding target → definition change.
- Draft/active/paused/archived → lifecycle transition.
- Bind/rebind/unbind a funding account → funding binding change.
- Money entering or leaving an existing funding account → funds transfer.
- Archive a Goal that has a funding binding → atomic archive.

Do not combine these into one generic change proposal. If the request genuinely requires multiple state machines, prepare one proposal now and state which separate action remains.

## 3. Resolve material choices

Use `ask_user_question` only for choices that change the definition or money movement. Derive a concise title when intent is clear. Never ask the user to choose a metric key the factor catalog or stated intent resolves.

For a definition, establish:

1. purpose and importance (`essential | standard | aspirational`);
2. effective date;
3. factors and observation windows;
4. exactly one presentation-primary factor;
5. whether each revisioned factor is enabled, then required or informational;
6. healthy and critical boundaries;
7. optional funding plan currency and target intent.

## 4. Validate funding

An existing binding uses the whole live balance of a dedicated real asset account. A virtual binding starts at zero and moves only through Goal funding operations. Its currency must match the current funding plan. An active binding prevents removing or changing the plan currency. For a currency change, release virtual funds, unbind, revise the definition, then bind again; do not describe this as one cross-currency rebind. For a contribution, verify source account, available balance, currency, settlement, and fee pair. Preserve source provenance.

## 5. Propose once

- Create/revise definition: `propose_goal_definition_change`.
- Change lifecycle: `propose_goal_lifecycle_transition`.
- Bind/rebind/unbind: `propose_goal_funding_binding_change`.
- Contribute/release: `propose_goal_funds_transfer`.
- Archive a bound Goal: `propose_goal_archive`.

Stop after the returned proposal token. Do not claim the change executed.
