# Output contract

## Clarification turns

When a material choice is missing, the next user-facing interaction must be `ask_user_question`, not a prose question.

- Default to one question object per call.
- One question resolves one decision.
- Provide 2–4 mutually exclusive options.
- Put the ledger-grounded recommendation first and suffix its label with `(Recommended)`.
- Explain the consequence and recommendation reason in one short description.
- Do not add an Other option; the UI provides custom input.
- Continue the builder workflow after the answer instead of repeating the question in prose.

### Account option content

Every account choice must show:

1. the real account display name;
2. its currency;
3. its current available balance from `ledger_accounts_read` or a refreshed `quant_account_snapshot`;
4. whether binding it would make the whole balance Goal progress, or whether it will be debited as a contribution source;
5. a concise reason for the recommended account.

Use the exact matching `evidence[].display_value` returned for each account's
`current_balance`, and keep the exact account name and currency beside it;
`ledger_accounts_read` provides one balance evidence item per account. If that
evidence is absent, refresh with `quant_account_snapshot` or omit the exact
number instead of inventing or recomputing it. Do not show a stale opening
balance, aggregate liquid-assets number, or money already transferred out of
the source as available.

## Proposal payload contract

### Savings Goal create

Use one `propose_goal_change` call with:

- `action: create`;
- `kind: savings`;
- a concise title derived from the user's clear purpose, plus `active` status and standard priority defaults unless different semantics were materially requested or clarified;
- exactly one funding mode;
- existing mode: `existing_account_id`, no virtual currency, no initial contribution;
- virtual mode: Goal currency and optional real `initial_contribution` with source and amount; include settlement/rate only when the user supplied a bank actual, otherwise let the backend add its business-date frozen execution preview; include the fee pair when applicable.

### Quantified Goal create/update

Use one `propose_goal_change` call with an explicit metric/operator/target. Do not include savings fields.

### Existing Goal funds movement

Use one `propose_goal_funds_transfer` call with contribute or release semantics. Preserve source/destination account identity and cross-currency settlement/fee facts. Do not claim this tool archives a Goal.

## Single-card confirmation

Goal proposal tools are proposal interactions, not a second tool-permission interaction. They prepare one editable ProposalCard and leave the ledger unchanged until that card is approved once.

For an unattended Automation, all material choices must already be present in its confirmed instruction. Its capability grant removes the per-run tool-permission prompt only; it does not permit guessing missing choices or auto-approving the resulting card. If material choices are missing, return a concise needs-review result without a proposal.

After the proposal tool returns:

- include its `answer_token` (shaped like `[proposal:<group_id>]`) exactly once at the semantic card position, on its own line as a standalone paragraph;
- add at most one short review sentence;
- do not repeat amounts, accounts, FX, dates, or line items already visible on the card;
- do not ask the user to type confirm/approve;
- do not ask for another permission or confirmation;
- do not say the Goal was created, funded, released, completed, or archived while the card is pending.

Reaching a savings target sets `funded`; it does not automatically set `completed`.
