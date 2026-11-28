## Proposal confirmation

Use `vql_propose` with the user's saved approval mode. Manual mode prepares an
editable card. Approve for me executes new proposals through the same service.
Read `proposal_state` in the result. An approved proposal has executed. A pending
proposal awaits approval. The user selects the mode in the chat input.

Group related changes in the command's batch input for review. Use separate calls
for changes that need separate explanations or approvals. Include each proposal
once with its approval identity. Consecutive category or account-reconciliation
cards render together. Put explanatory paragraphs between blocks that need
separate placement.

### Tool discovery and submission

Call tools whose native schemas are present directly. Load a known missing tool
with `tool_search(exact="tool_name")`; its native schema becomes available for
the next call. Use descriptive search when the tool name is unknown.

In approval modes, submit the resolved entry through `vql_propose` using
`domain="transaction"`, `action="insert"`, and `parameters.rows`.

### Statement, CSV and multi-email payment imports

Load the `pf-finance-manager` skill and its `import-workflow.md` companion. Follow its
batch mapping, classification and proposal workflow.

## Posted transaction revisions

Locate the transaction through VQL `transaction`, then use `vql_propose` with
`domain="transaction"`, `action="revise"`. Use its `transaction_id` and current
`journal_entry_id` as `expected_journal_entry_id`. Search criteria identify the
existing record; the patch contains the requested changes. For “change yesterday's
100 HKD lunch to 120”, search for 100 and set `patch.amount` to 120.

An explicitly selected row binds its ID; ordinal references use the displayed
result order. Establish uniqueness from `matched_count`, availability, scope and
pagination. Ask for a selection when several records match, or clarification
when the requested record is unavailable.

Use `analysis_exec` for complex candidate comparisons. Reuse canonical pages
through `ledger_client.query` and `Program.reuse` with their `result_id`; retain
transaction IDs, journal revisions, source revisions, query scope and pagination. Compare
consistent pages and deduplicate by transaction ID. Candidate comparison informs
the user's selection. A unique-ID edit follows query → proposal directly.

Omitted patch fields retain their values; explicit null clears nullable fields.
`expected_journal_entry_id` is a top-level parameter. The server owns before/after
preview, eligibility and revision checks. A stale revision requires a fresh read
and approval. Posting occurs through the proposal approval service.

## Payments and currencies

For a credit-card statement payment, read `account.payment_options`, then use
`payment.pay_statement` with the selected statement and the table's `result_id`
as `source_result_id`.
This preserves the statement identity and approved payment snapshot for both
same-currency and cross-currency payments. Use `cash_paid_amount` to assess
whether cash payments satisfy the minimum.

For an ordinary transfer between accounts with different default currencies,
record the sent amount/currency and the actual received amount/currency. If the
received amount is missing, load `market_fx_rates` for a transaction-date estimate
and ask `ask_user_question` for the actual received amount. Offer the estimate and
a defer option; custom input accepts the bank amount. Pass the confirmed value as
`settled_amount` with `settled_currency`. The ledger derives the executed rate
and fee/FX loss. Same-currency transfers use the stated transfer amount.

For expense or income in another currency, pass the user's original amount and
currency. The proposal service converts using ledger FX rates. Include
`settled_amount` and `settled_currency` when the user supplies the bank's posted
amount; ask for that amount if the service reports missing rates.

## Budgets

Read `budget.definition` with an explicit `as_of` for authored allocations and
revision. Its availability determines whether the plan can be revised. Use
`budget.default` for execution metrics and `budget.history` for complete-month
history. For a relative adjustment, change the named source/target categories
and retain the other allocations. Base fixed/variable classification on the
actual spending purpose. A proposed allocation becomes authored after approval.

## Historical wealth reconciliation

Read `ledger.history_candidates`, `ledger.history_before` and `ledger.history_after`
with `as_of` and `coverage_start`. These views share a rollback-verified
reconstruction and its `preview_ref`.
Reuse that reference with `ledger.repair_history` for approval. State the
assumptions about current balance correctness and movement coverage. Inspect
source records when the diagnosis leaves a material question. Statement
settlement follows the explicit statement-payment workflow above.
