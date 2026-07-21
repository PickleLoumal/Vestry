# Workflow

Follow this sequence. Skip a step only when the current turn or tool data already resolves it.

## 1. Load and read before asking

1. Follow the system's inline attribution contract for tool-backed quantities and claims; it does not require a separate `Skill` call.
2. Call `quant_get_goals` to learn active Goals, bound account ids, current progress, funding mode, target state, and funding-source provenance.
3. Call `ledger_accounts_read` to learn eligible real asset accounts, currencies, and current available balances.
4. Call `quant_get_cashflow` and `quant_get_balance` when recommending a target, contribution, or source would otherwise ignore recurring cash needs or liquidity. Use `quant_account_snapshot` to verify a selected account when its latest balance/activity matters. Use `quant_deep_scan` only for a quantified metric Goal or a materially broader posture decision.

Do not ask the user to restate data returned by these tools. If the required read path fails, retry the safe read once; if it still fails, stop and explain that the Goal cannot be safely prepared from verified ledger state.

## 2. Classify the intent

- Choose **savings** when the outcome is a pool of money for travel, emergency reserve, purchase, deposit, or open-ended saving.
- Choose **quantified** when the user explicitly wants a ledger/Quant metric such as runway, savings rate, debt ratio, or another measurable operating threshold.
- If the same sentence could reasonably mean either, call `ask_user_question` with the ledger-grounded recommendation first.
- If the user wants to add or release money from an existing savings Goal, route to the existing-Goal funds branch instead of creating another Goal.
- Archive requests are outside this tool contract. Do not imply either Goal proposal tool can archive.

## 3. Resolve only material unknowns

Use `ask_user_question` for every unresolved choice below. Default to one question per call and continue after its answer. At most two tightly coupled questions may share one call; each remains a separate question object.

Potential choices, asked only when material:

1. Goal interpretation or purpose.
2. Fixed target vs open-ended saving. Target amount is optional.
3. Deadline vs no deadline. Target date is optional.
4. Existing dedicated account vs virtual Goal account.
5. Which eligible existing account to bind, or whether to fund a new virtual Goal now.
6. Source account for a real initial contribution.
7. Contribution amount and any bank-confirmed cross-currency settlement/fee.

Do not ask merely to confirm a title, initial `active` status, or standard priority. Derive a concise title from a clear purpose and use those non-material defaults. Ask only when the user's wording implies a materially different status/priority or the title would change the Goal's meaning.

### Unattended Automation runs

An Automation run cannot conduct this interactive intake. Treat the Automation's confirmed instruction as a frozen choice snapshot. If Goal kind, account mode, target policy, bound/source/destination account, transfer amount, or user-supplied FX/fee facts remain materially unresolved, do not call `ask_user_question`, do not guess, and do not prepare a partial proposal. End the run with a concise “needs review” result. When the snapshot is complete, the confirmed capability grant allows the proposal handler to run without another tool-permission prompt; it still produces one pending ProposalCard and never posts the ledger automatically.

Never ask the user for:

- their list of Goals;
- account names, ids, currencies, or balances available from the ledger;
- whether an account is already bound to an active Goal when `quant_get_goals` reveals it;
- a market FX rate that `market_fx_rates` can quote;
- information that does not change the proposal.

## 4. Recommend the account mode

### Existing real account

Recommend **existing** only when the ledger shows a clearly dedicated eligible asset account and counting its whole live balance matches the user's intent.

- Exclude accounts already bound to another active Goal.
- Explain that the whole balance becomes progress immediately.
- Explain that it remains a normal real account: income, spending, and transfers continue to change Goal progress.
- Do not include `initial_contribution` in an existing-mode create proposal. If the user also wants to fund it, complete the one requested proposal first and leave the separate contribution for a later explicit action.

### Virtual system Goal account

Recommend **virtual** when no dedicated account exists, the user wants clean separation/provenance, or a real initial transfer should be bundled into the new Goal proposal.

- The account starts at zero.
- An optional `initial_contribution` is a real debit from one selected source account, not an opening balance or allocation.
- Future contributions/releases use the Goal workflow only.

## 5. Select and validate real funding

When asking for a source account:

1. Offer only eligible real asset accounts, excluding virtual Goal accounts.
2. Show account identity, currency, and current available balance in every option.
3. Put the recommended source first and explain the recommendation using current balance and cashflow context.
4. Do not treat aggregate liquid assets as the source account's spendable balance.
5. Re-read the selected account with `quant_account_snapshot` when the choice/amount follows a long interaction or the balance may have changed.
6. Require `contribution amount + fee <= source available balance` in the debited currency.
7. State the invariant in the proposal reasoning: transferring the full available source balance leaves that source at zero. Never continue to count the transferred money as source-account spending capacity.

The Goal workflow records source provenance. Preserve the selected account id and never replace it with a generic “savings” source.

## 6. Cross-currency branch

When debited and credited account currencies differ:

1. Keep `amount` in the debited currency and `settled_amount` in the credited currency.
2. Preserve a user-provided bank actual settlement or executed rate.
3. If no bank actual is known, omit settlement/rate from the proposal input and let the Goal proposal backend freeze its business-date reference settlement as the single execution preview source of truth. Keep it editable and do not pre-compute a competing quote.
4. Call `market_fx_rates` only when a dated estimate is materially needed in a clarification choice or comparison before proposing. Cite it, label it as indicative, and never copy it into `executed_fx_rate` or present it as the bank actual/frozen execution preview.
5. Supply both `fx_fee_amount` and `fx_fee_currency`, or neither. The fee currency must equal the debited account currency.
6. Validate ISO minor-unit precision for source, settlement, target, and fee amounts.

Never re-quote silently at approval time and never describe a reference quote as the bank's actual settlement.

## 7. Build exactly one proposal

Choose one terminal call:

- **Create/edit Goal:** one `propose_goal_change` call.
  - Derive a concise title when the user's purpose is clear. Use active status and standard priority as non-material defaults; ask only if different semantics are unresolved.
  - Savings virtual initial funding belongs inside `savings.initial_contribution`, so Goal creation and the real debit remain one editable proposal card.
  - Savings existing mode binds the selected account and uses its live balance; do not fabricate an initial transfer.
  - Quantified mode supplies an explicit metric/operator/target and no savings payload.
- **Fund/release an existing savings Goal:** one `propose_goal_funds_transfer` call.
  - Contribution debits the selected real source and preserves provenance.
  - Release debits the Goal funding account and credits the selected real destination.

Do not call both proposal tools in one builder completion. Do not call a generic transaction proposal for virtual Goal movement. Read `validation-checklist.md` before the terminal call.

## 8. Stop after the card

The proposal handler prepares the card without an additional chat tool-permission prompt. The same is true for an Automation with a confirmed capability grant. Once the tool returns, place its proposal token exactly once, use only the concise text permitted by `output-contract.md`, and stop. The transfer or Goal change is pending until the user approves that one card.
