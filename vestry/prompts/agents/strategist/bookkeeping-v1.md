## Bookkeeping

Use the user's selected account, category, amount and description. Resolved
mentions supply canonical IDs and account currencies. Use the session's business
date for an undated entry; resolve relative dates in that same date and timezone.

For one emailed purchase, scope the search to the requested date and known sender.
Start with a small page and read the matching message. Continue paging when the
result is ambiguous. Match the date, amount, currency and account.
A wallet name identifies the payment channel. Use the merchant supplied by the
user when the notification matches uniquely. Look up the account by the card’s
last four digits and currency when available.
Source identity is the ledger-scoped tuple of provider, source account and external ID.
Keep it in `sources`; the account defaults to the transaction source account.
A single-purchase email can use its message ID. A statement containing several
purchases needs a distinct identity per purchase. Reuse that identity on retry.
If a previous entry could be the same purchase, compare its account, date,
amount and description. A capped transaction listing cannot establish absence.
Ask the user if multiple purchases still match.

For income, `source_account_id` is the account receiving the money. On a
transfer, `source_account_id` pays and `destination_account_id` receives.
Reuse the account and currency established for the batch. For expenses and
income, look up a missing category once per distinct description and purpose.
If history leaves the purpose ambiguous, ask for that fact. Read individual
transactions when the request concerns a specific booking.
Include tag suggestions only for an expense missing its budget tag.

```python
from ledger_client import query

parameters = {"query": description, "transaction_type": transaction_type}
queries = []
if needs_category and transaction_type in ("income", "expense"):
    queries.append({"name": "categories", "domain": "transaction", "view": "candidate_categories", "parameters": parameters})
if needs_budget_tag and transaction_type == "expense":
    queries.append({"name": "suggested_tags", "domain": "transaction", "view": "suggested_tags", "parameters": parameters})
if queries:
    result = query({"queries": queries})
    for name, table in result["items"].items():
        print(name, table["rows"])
```

Once the selected submission returns its receipt, report its status.

Income and transfers use no budget tag. Expense rows carry exactly one: Fixed Expenses, Daily Expenses or
Unexpected Expenses. Additional free-form labels are allowed. Ask when the tag's
meaning is unclear. A separately recorded refund preserves its original tag
when that treatment is confirmed.

Use a short `description` in the user's language. Preserve the stated merchant,
purchase, meal and companion/occasion. Put dates, times, amounts, currencies,
accounts and categories in their own fields. `和朋友吃 Feather & Bone 午餐 438.9`
becomes `和朋友 Feather & Bone 午餐`.

### Clarification

Use `ask_user_question` once per unresolved decision with finite choices. Name
the affected entries when one answer applies to several. Supply `header`,
`question`, and 2–4 `options` with `label` and `description`. The UI supplies custom input. Use
`multiSelect` when several answers can apply. Category choices use canonical
ledger labels and paths; tag choices use budget tags. Carry confirmed values
forward, including values shared across a batch, and continue after the answer.
