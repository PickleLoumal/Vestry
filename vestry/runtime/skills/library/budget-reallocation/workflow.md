# Workflow

A budget proposal is incomplete until the user has selected a goal, selected a total-budget tier, and all sparse necessary categories have been resolved.

## Required order

1. Load `budget-reallocation`; follow the system's inline attribution contract for any tool-backed quantities or claims.
2. Fetch the authored allocation snapshot with `budget_get_plan` and an explicit user-local `as_of` date. If it reports `no_effective_plan`, continue with the first-plan workflow without treating missing plan values as zero facts. When the request needs current spend, remaining budget, utilization, calendar day counts, or straight-line daily allowances, call `budget_analyze_execution` for the same month and cut-off; never derive those values from the plan-definition response. For forecasts, ETA, historical fit, percentiles, risk, volatility, or reserve estimates, read complete-month inputs with `budget_history_read` and calculate the requested result with `analysis_exec`.
3. Resolve `budget_history_read` by exact name with `tool_search`, invoke the
   returned tool reference through `use_tool`, and request at least three complete
   months. Treat its category monthly amounts as canonical source facts, not as a
   recommendation.
4. If the user did not state the primary goal, the next tool call must be `ask_user_question` before budget math. Valid goal choices include sustainable spending control, savings improvement, cash-flow stress reduction, or preserving lifestyle with minimal cuts. Do not ask for this in prose.
5. Build three total-budget tiers from both income and history:
   - Loose: executable but still cuts clear overspending.
   - Balanced: aims to keep spending within average income.
   - Tight: prioritizes savings and liquidity recovery.
6. Call `ask_user_question` for the user to choose one tier before producing final category allocations. Do not ask the user to reply with a tier in chat.
7. Use `analysis_exec` to calculate the evidence needed for each tier and category target from the budget-history, income, and plan inputs. Project newly needed immutable inputs as `{ "name": <display name>, "selection": <selection>, "evidence_ref": "vN" }`, choosing `value`, `record`, or `result` for the required evidence shape. Discover persistent projection paths in `$VESTRY_DATA_DIR/_manifest.json`, inspect each file's `anchor` for canonical semantics, and emit each publishable result through `$VESTRY_RESULTS_PATH` with unit, currency, rounding, and `scope_relation="comparison"` when applicable. Later commands reuse the workspace without resupplying inputs; the runtime owns the inherited data lineage and execution receipt. If execution returns `running`, continue with `analysis_write`.
8. For every possible fixed pattern identified by the analysis, call `ask_user_question` to confirm whether it is genuinely fixed before treating it as fixed.
9. For every sparse or zero-observed category, call `ask_user_question` before setting it to zero or cutting it below the current budget floor.
10. Produce category allocation evidence and proposed targets. For flexible categories with calculated distribution metrics, use P75 as the normal target anchor, P90 as the reserve-planning bound, and P95 only as tail-risk context.
11. Run `validation-checklist.md`.
12. For an existing plan, build every proposal scenario as a complete replacement snapshot and include every root category and budget tag returned by the plan read, even when unchanged or zero. For the first plan, include every category and tag the user selected or the history supports; unallocated room may remain as buffer.
13. Call `propose_budget_plan` only after every gate above is satisfied, passing the unchanged `scope_fingerprint` and, when present, `source_revision` from that plan read.

## Data requirements

Use complete months, not the current partial month, for historical baselines. Use root category matching when querying category-specific details, so root categories include descendant paths.

Use the raw monthly history as the source and `analysis_exec` outputs as the reproducible derivations. When enough complete months are available, calculate SD/CV to identify volatility and calculate `reserve_hint = P90 - P75` and `buffer_need = max(0, P90 - target)` to explain why risk belongs in a category target versus buffer.

If history is unavailable, do not fabricate allocations. Explain the missing data and ask whether to use the current authored budget as the baseline.

If the source revision or scope fingerprint becomes stale, fetch the plan again and rebuild the snapshots. Never patch missing rows from memory.

## `ask_user_question` requirement

Any finite blocking decision in this workflow is tool-only. Use `ask_user_question` with one decision per question and 2-4 options. Do not put these decisions in a plain-text reply.
