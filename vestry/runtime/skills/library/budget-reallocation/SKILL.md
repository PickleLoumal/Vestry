---
name: budget-reallocation
display_name: Budget reallocation
domain: personal_finance
version: "10"
priority: 82
description: "Prepare budget changes and advise on allocations using the user's objective and current plan."
when_to_use: "Create or change category allocations or a total budget. Use Finance manager for budget execution and spending analysis."
allowed_tools:
  - ask_user_question
  - vql_write
  - vql_propose
  - vql_query
  - vql_describe
---

# Budget reallocation

To apply an agreed plan, use its target month, amounts and scope from the
conversation. Read the target month's `budget.definition`,
`budget.definition_categories` and `budget.definition_tags` together with the
same explicit `as_of`. Reuse current results when they already cover that
scope. Use `vql_query` for these reads and `vql_describe` with domain `budget` and action `plan` for the write contract.

In approval modes, bind the definition table's `result_id` as `source_result_id` and submit the scenarios for review. In Unlimited mode, submit the selected plan's month, currency, scope and allocations directly. An explicit
`no_effective_plan` permits a first plan. Apply the agreed changes by category
identity and preserve unaffected and zero allocations. Submit complete root
category and tag snapshots. Each set fits within the total; their scopes
overlap. Leave unused room unallocated. If the requested caps exceed the
chosen total, resolve that difference with the user.

Submit `budget.plan` once through the transport its schema describes. Use the
user's chosen effective scope. The proposal handles approval and the write
returns the applied plan in `written`, `written_categories`, `written_tags` and
`written_leaves`. Use those results to report the changes. If formatting fails,
reuse their result IDs. A stale revision requires a new definition and
recalculated changes.

For a new recommendation, read only the inputs needed to choose the amounts.
For comparisons with recent complete months, `budget.history` provides monthly
expense amounts by root category using budget exclusions. Use category IDs
for comparisons. Keep unclassified spending and unavailable comparisons
explicit; a transaction with multiple tags still contributes once to a category
total. Keep observed spending, the proposed cap and the resulting unallocated
room distinct.
