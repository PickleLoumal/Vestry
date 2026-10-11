---
name: budget-reallocation
display_name: Budget reallocation
domain: personal_finance
version: "6"
priority: 82
description: "Analyze and propose personal budget allocations using current plans, spending and the user's objective."
when_to_use: "Create or change category allocations or a total budget. Use Finance manager for budget execution and spending analysis."
allowed_tools:
  - ask_user_question
  - budget_analyze_execution
  - budget_get_plan
  - propose_budget_plan
  - budget_history_read
  - quant_get_expenses
  - quant_get_income
  - quant_get_cashflow
  - quant_get_balance
  - analysis_exec
  - analysis_write
---

# Budget reallocation

Use the user's stated objective and limits. Read `workflow.md` when preparing a
budget proposal. An execution review or a subscription cost comparison does not
require a new budget, three tiers, a goal choice or a proposal.

Use the current allocation and relevant complete-month history to explain a
proposed change. Request only history needed for that decision; an explicit
transfer between two allocations does not need a statistical study. Repeated
amounts suggest a pattern but do not establish a fixed obligation. Low activity
does not establish that a category can be removed.

For a broad redesign, compare affordability, variability, commitments and the
user's priorities. Calculate distribution statistics only when enough observations
support them and they change the recommendation. A percentile is a description
of observed spending, not a universal target or guaranteed reserve bound.

Show material changes, their funding source and effect on the requested objective.
Keep unallocated room visible. Ask for a missing choice only if it changes the
proposed action; reuse choices already provided. Follow shared calculation and
citation contracts rather than rereading separate output checklists.
