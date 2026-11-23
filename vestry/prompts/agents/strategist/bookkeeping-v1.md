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
Keep the purchase identity in `sources` with its `provider` and `external_id`.
A single-purchase email can use its message ID. A statement containing several
purchases needs a distinct identity per purchase. Reuse that identity on retry.
If a previous entry could be the same purchase, compare its account, date,
amount and description. Ask the user if multiple purchases still match.
When a category or tag is missing, query `transaction.defaults` and
`transaction.suggested_tags` in `analysis_exec`, setting `description` and
`transaction_type` from the request:

```python
from ledger_client import query
parameters = {"query": description, "transaction_type": transaction_type}
result = query({
    "queries": [
        {"name": "history", "domain": "transaction", "view": "defaults", "parameters": parameters},
        {"name": "suggested_tags", "domain": "transaction", "view": "suggested_tags", "parameters": parameters},
    ],
    "views": [{"name": "defaults", "source": "history", "columns": [
        "top_category.id", "top_category.path", "top_category.score", "tag_confidence"
    ]}],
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

Once the selected submission returns its receipt, report its status.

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
