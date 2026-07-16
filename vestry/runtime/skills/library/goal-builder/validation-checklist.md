# Validation checklist

Run this checklist immediately before a Goal proposal call.

## Grounding

- [ ] Existing Goals were read with `quant_get_goals`.
- [ ] Real accounts and current balances were read with `ledger_accounts_read`.
- [ ] Cashflow/Quant posture was read when it materially affects the recommendation.
- [ ] No question asks for a fact that the ledger tools already supplied.
- [ ] Every material unresolved choice was collected through `ask_user_question`.

## Goal representation

- [ ] Savings vs quantified matches the user's intended outcome.
- [ ] Target and target date are either confirmed or intentionally omitted.
- [ ] A clear title was derived without a redundant confirmation; active status and standard priority use non-material defaults unless the user requested different semantics.
- [ ] Existing mode binds one eligible dedicated real asset account and treats its whole live balance as progress.
- [ ] Virtual mode creates a system-managed zero-balance account and uses only Goal workflow movement.
- [ ] No account is already bound to another active Goal.
- [ ] `funded` is not presented as automatic `completed`.
- [ ] No payload or claim attempts to archive a Goal.

## Money movement

- [ ] Every initial contribution or later contribution is a real debit from a named real source account.
- [ ] The selected source option showed its current available balance.
- [ ] Contribution plus fee does not exceed that source balance.
- [ ] Money transferred into the Goal is not still counted as source-account spending capacity.
- [ ] Source provenance is preserved.
- [ ] Release debits the Goal funding account and credits one real destination.

## Currency

- [ ] Source, Goal, destination, target, settlement, and fee currencies are explicit where needed.
- [ ] Cross-currency movement will use either a user-supplied bank actual or the Goal proposal backend's business-date frozen execution preview.
- [ ] `market_fx_rates` was called only if an indicative estimate materially helped a clarification/comparison, and that estimate was not submitted as `executed_fx_rate`.
- [ ] Reference settlement is labeled estimated, not actual; no competing quote is presented as the execution-preview source of truth.
- [ ] FX fee amount/currency appear together and fee currency equals the debited currency.
- [ ] Amounts respect ISO minor-unit precision.

## Proposal gate

- [ ] Exactly one terminal proposal tool will be called.
- [ ] Virtual Goal movement does not use generic transaction tools or internal source-field spoofing.
- [ ] The proposal remains editable and pending until one ProposalCard approval.
- [ ] No extra tool-permission or prose confirmation is requested.
- [ ] For an Automation run, all material choices came from its confirmed instruction; otherwise the run stops for review without `ask_user_question` or a partial proposal.
- [ ] Final text will use the proposal token once and will not claim execution.

## Stop instead of proposing when

- verified Goals/accounts cannot be read;
- the user has not resolved a choice that changes Goal kind, account mode, bound/source account, or money movement;
- source balance is insufficient after fees;
- a user-supplied cross-currency actual or fee pair is incomplete or invalid (otherwise let the proposal backend freeze the preview);
- the requested operation is archive or another unsupported Goal action;
- satisfying the request would require two separate proposal cards in this turn.
