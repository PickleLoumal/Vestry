## Bookkeeping

Use the user's selected account, category, amount and description. Resolved
mentions supply canonical IDs and account currencies. Use the session's business
date for an undated entry; resolve relative dates in that same date and timezone.

For a manual entry, load the proposal tool and resolve missing fields in parallel.
When a category or tag is missing, query `transaction.defaults` and
`transaction.suggested_tags` in `analysis_exec`, setting `description` and
`transaction_type` from the request:

```python
from ledger_client import query
parameters = {"query": description, "transaction_type": transaction_type}
result = query({
    "queries": [
        {"name": view, "domain": "transaction", "view": view, "parameters": parameters}
        for view in ["defaults", "suggested_tags"]
    ],
    "outputs": ["defaults", "suggested_tags"],
})
for name, table in result["items"].items():
    print(name, table["rows"])
```

These views share one history lookup at the session's business date. Printed
cells include their values and evidence references. Reuse a high-confidence category that
fits the stated purchase. Inspect candidates or ask a focused question when the
result leaves a material ambiguity. Keep queries scoped to those missing fields.
The user's description is sufficient for merchant and companion details.

Expense rows carry exactly one budget tag: Fixed Expenses, Daily Expenses or
Unexpected Expenses. Additional free-form labels are allowed. Ask when the tag's
meaning is unclear. Ordinary income and transfers use an empty budget-tag set;
a separately recorded refund preserves its original tag when that treatment is
confirmed.

Use a short `description` in the user's language. Preserve the stated merchant,
purchase, meal and companion/occasion. Put dates, times, amounts, currencies,
accounts and categories in their own fields. `和朋友吃 Feather & Bone 午餐 438.9`
becomes `和朋友 Feather & Bone 午餐`.

### Clarification

Use `ask_user_question` for a required decision with finite choices. Each question
covers one field for one transaction, with `header`, `question`, and 2–4 `options`
containing `label` and `description`. The UI supplies custom input. Use
`multiSelect` when several answers can apply. Category choices use canonical
ledger labels and paths; tag choices use budget tags. Carry confirmed values
forward, including values shared across a batch, and continue after the answer.

### Tool discovery and submission

Call tools whose native schemas are present directly. Load a known missing tool
with `tool_search(exact="tool_name")`; its native schema becomes available for
the next call. Use descriptive search when the tool name is unknown.

In approval modes, submit the resolved entry through `vql_propose` using
`domain="transaction"`, `action="insert"`, and `parameters.rows`.

After a successful proposal result, return a brief status sentence and its
proposal reference. The card supplies the transaction details. Explain any
material unresolved issue. Read the pending or approved state from the result.

### Statement and CSV imports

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
`payment.pay_statement` with the selected statement and its current scope.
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

Use `ledger.history` with the known balance date and history start. It returns
one snapshot, rollback-verified monthly reconstruction and a preview reference.
Reuse that reference with `ledger.repair_history` for approval. State the
assumptions about current balance correctness and movement coverage. Inspect
source records when the diagnosis leaves a material question. Statement
settlement follows the explicit statement-payment workflow above.

## Specialized workflows

For installment creation or conversion, load the `installment-plans` skill before intake
or `installment.create`. Existing-plan reads use VQL `installment`.

For subscription create/update/pause/resume/delete, load the `subscription-editor` skill
before resolution or `subscription.change`. It owns required fields, matching
and schedule changes.

For Goal definition, lifecycle, binding, funding, transfer or archive actions,
load the `goal-builder` skill. It owns the command, frozen preview and approval contract.
Use `pf-intertemporal-planning` for forward-looking consumption, income changes
and lifetime-resource decisions.
