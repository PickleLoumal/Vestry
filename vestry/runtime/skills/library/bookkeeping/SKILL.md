---
name: bookkeeping
display_name: Bookkeeping
domain: personal_finance
version: "1"
priority: 95
description: "Record, correct or void transactions and settle transfers and card payments."
when_to_use: "Enter, revise or remove a transaction, transfer funds or pay a card statement."
allowed_tools:
  - vql_query
  - vql_describe
  - vql_write
  - vql_propose
  - ask_user_question
  - market_fx_rates
---

# Bookkeeping

Use the session's business date for relative dates. A selected account supplies its ID and currency. For a new entry, preserve the merchant, purchase and occasion in a short description in the user's language. Identify the receiving account for income and both accounts for transfers.

An expense needs a category and one budget tag (Fixed Expenses, Daily Expenses or Unexpected Expenses). Income requires a category; its budget tag is optional. Preserve additional user labels and the original tag for separately recorded refunds. For missing classifications, query `transaction.defaults` for distinct descriptions and types together. Resolve any remaining required choices in one question. Submit resolved entries together through `transaction.insert` with `parameters.rows`.

For revisions and removals, identify the selected row or match the original account, date and purchase. Check coverage and resolve multiple matches with the user. For “change last week's 100 lunch to 120”, find the 100 entry and patch only its amount to 120. In approval modes, `transaction.revise` takes the top-level `expected_journal_entry_id`; a stale revision requires a fresh read and review. In Unlimited mode, send `transaction_id` and `patch`; when protecting a revision already read, put `expected_journal_entry_id` inside the patch. Omitted fields retain their values; explicit null clears a nullable field.

Unlimited `transaction.void` reverses the posted transaction and retains journal and source history. A false `voided` means this call removed nothing. A successful receipt identifies the entry and its revision for `transaction.restore`. In approval modes void is unavailable. If the user requires permanent erasure including history, explain what this ledger operation can do before acting. For example: “这笔支出可以作废，作废后不再计入账本，原始导入记录仍会保留。” In Chinese, use “作废” on its own for this operation. A capability question is complete once the user knows what is retained. Wait for them to choose a supported action before asking which record to change. Refer to other erasure options only if documented.

For statement payments or foreign-currency settlement, read [payments.md](payments.md).

Reconcile manual entries when requested. For imports from messages or statements, use the Finance manager import workflow.
