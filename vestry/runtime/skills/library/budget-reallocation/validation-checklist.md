# Validation Checklist

Run this checklist before `propose_budget_plan`:

- The target month was fetched with `budget_get_plan` at an explicit `as_of`; either an available plan or an explicit `no_effective_plan` result was observed.
- The proposal carries the same `scope_fingerprint` and, when present, `source_revision` returned by that plan read.
- `budget_history_read` used complete months and returned category monthly amounts.
- Every derived statistic or tier value came from `analysis_exec`, used only the needed immutable inputs, and carries the complete inherited data manifest and execution receipt explicitly bound by the runtime.
- Distribution metrics were calculated only when the history supported them: P75 for suggested targets, P90 for reserve planning, P95 for tail-risk context.
- SD/CV volatility was considered before permanently raising a flexible category target.
- Any uncovered `buffer_need = max(0, P90 - target)` is explained or covered by buffer.
- The user selected a primary goal.
- The user selected one total-budget tier.
- The goal and total-budget tier selections came from `ask_user_question`, not a plain-text reply prompt.
- Possible fixed patterns were confirmed with `ask_user_question` before fixed treatment.
- Sparse categories were not zeroed or cut without `ask_user_question` confirmation.
- Variable category targets do not exceed the evidence-supported historical range unless explicitly approved.
- Periodic or exceptional categories have a buffer or cycle rationale.
- Existing-plan category allocations are complete root-category snapshots.
- Existing-plan tag allocations are complete replacement snapshots, including unchanged and zero rows.
- Category and tag allocation sums are independently within `total_amount`.
- No category was treated as fixed from its name; every possible fixed pattern was confirmed from history evidence and user input.
