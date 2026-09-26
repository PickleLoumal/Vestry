# Output Contract

Before any proposal card, show a concise evidence summary:

- Recent complete-month income, expense, net flow, savings rate, and liquidity coverage.
- A category table for key categories with canonical monthly amounts and reproducibly calculated active months, zero months, mean, SD/CV, P75 suggested target, P90 reserve bound, P95 tail-risk context, current budget, proposed target, and rationale when the history supports those statistics.
- Three total-budget tiers with a short goal statement for each.
- Explicit callouts for categories the user questioned.
- The plan source type/effective month, `as_of` date, and whether the plan is available. Do not expose revision hashes unless resolving a conflict.

When explaining a changed flexible category, include why the target is anchored to the calculated P75, why the calculated P90 is handled as reserve/buffer, and whether `buffer_need = max(0, P90 - target)` remains after the proposed target.

Do not show only `Total Expense` evidence for a budget recommendation. The user must be able to audit why each important category changed.

If asking the user to choose a goal, tier, fixed-candidate confirmation, or sparse-category treatment, use `ask_user_question`. Keep each question to one decision. Do not ask these choices in a plain-text chat reply.
