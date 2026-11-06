---
name: budget-reallocation
display_name: Budget reallocation
domain: personal_finance
version: "7"
priority: 82
description: "Prepare budget changes and advise on allocations using the user's objective and current plan."
when_to_use: "Create or change category allocations or a total budget. Use Finance manager for budget execution and spending analysis."
allowed_tools:
  - ask_user_question
  - vql_propose
  - analysis_exec
  - analysis_write
---

# Budget reallocation

Read `workflow.md` to prepare a budget proposal. For a specified adjustment,
read the current definition, apply the requested changes and submit the plan.
Preserve the user's chosen amounts, scope and unaffected allocations.

For advice or a broad redesign, compare affordability, variability, commitments
and the user's priorities. Read the history needed for that decision. Compute
statistics when the observations support them and they change the recommendation.
Explain material changes, their funding source and remaining unallocated room.
Ask for choices that determine the proposed action and reuse those already made.
