# Workflow

A budget proposal is incomplete until the user has selected a goal, selected a total-budget tier, and all sparse necessary categories have been resolved.

## Required order

1. Load `budget-reallocation`, then load `fact-citation` if the final answer will contain tool-backed quantities or claims.
2. Fetch the target month with `budget_get_plan`.
3. Fetch recent diagnostics with `quant_get_budget_diagnostics`, default `months=3`.
4. If the user did not state the primary goal, the next tool call must be `ask_user_question` before budget math. Valid goal choices include sustainable spending control, savings improvement, cash-flow stress reduction, or preserving lifestyle with minimal cuts. Do not ask for this in prose.
5. Build three total-budget tiers from both income and history:
   - Loose: executable but still cuts clear overspending.
   - Balanced: aims to keep spending within average income.
   - Tight: prioritizes savings and liquidity recovery.
6. Call `ask_user_question` for the user to choose one tier before producing final category allocations. Do not ask the user to reply with a tier in chat.
7. For every `fixed_candidate`, call `ask_user_question` to confirm whether it is genuinely fixed before treating it as fixed.
8. For every sparse or zero-observed category, call `ask_user_question` before setting it to zero or cutting it below the current budget floor.
9. Produce category allocation evidence and proposed targets. For flexible categories with distribution metrics, use P75 as the normal target anchor, P90 as the reserve-planning bound, and P95 only as tail-risk context.
10. Run `validation-checklist.md`.
11. Call `propose_budget_plan` only after every gate above is satisfied.

## Data requirements

Use complete months, not the current partial month, for historical baselines. Use root category matching when querying category-specific details, so root categories include descendant paths.

For target setting, prefer distribution diagnostics over raw averages when both are available. Use SD/CV to identify volatility; use `reserve_hint = P90 - P75` and `buffer_need = max(0, P90 - target)` to explain why risk belongs in category target versus buffer.

If diagnostics are unavailable, do not fabricate allocations. Explain the missing data and ask whether to use current budget as the baseline.

## `ask_user_question` requirement

Any finite blocking decision in this workflow is tool-only. Use `ask_user_question` with one decision per question and 2-4 options. Do not put these decisions in a plain-text reply.
