# Validation Checklist

Run this checklist before `propose_budget_plan`:

- The target month was fetched with `budget_get_plan`.
- Recent diagnostics used complete months and include category monthly amounts.
- The user selected a primary goal.
- The user selected one total-budget tier.
- The goal and total-budget tier selections came from `ask_user_question`, not a plain-text reply prompt.
- `fixed_candidate` categories were confirmed with `ask_user_question` before fixed treatment.
- Sparse categories were not zeroed or cut without `ask_user_question` confirmation.
- Variable category targets do not exceed the default historical average buffer unless explicitly approved.
- Periodic or exceptional categories have a buffer or cycle rationale.
- Category allocations are complete root-category snapshots.
- Tag allocations are complete when changed and preserved when not changed.
- Category and tag allocation sums are independently within `total_amount`.
- Housing follows fixed-category suggestions unless the user explicitly changed it.
