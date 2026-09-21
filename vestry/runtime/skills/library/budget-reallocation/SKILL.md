---
name: budget-reallocation
display_name: Budget reallocation
version: "3"
priority: 82
description: "Constrains personal budget reallocation with Budget Fit Framework gates, complete-month category history, explicit analysis, three total-budget tiers, and approval-safe budget proposals."
when_to_use: "Use when the user asks to reallocate, rebalance, redesign, adjust, or propose a budget, especially category allocations, monthly budget targets, spending caps, or budget proposals based on recent spending."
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

Budget proposal protocol for reallocating monthly category and tag budgets. This skill treats Vestry's **Budget Fit Framework** as a hard gate: a correct budget is one the specific user can adhere to, that reduces unplanned spending, advances the selected goal, and lowers cash-flow stress. Do not optimize only for historical forecast accuracy.

Use this skill before answering requests such as “重新分配预算”, “调整 category allocations”, “based on recent spending, propose a budget”, or “why is this budget allocation wrong?”

## Distribution semantics

`budget_history_read` returns canonical complete-month category amounts without statistical interpretation. Compute any distribution metrics in `analysis_exec` and bind every emitted value to the history input. When the history supports them, use:

- `P75` is the suggested target for normal recurring spend.
- `P90` is the reserve-planning bound.
- `P95` is tail-risk evidence, not the default target.
- `SD` and `CV` distinguish stable categories from volatile categories.
- `reserve_hint = P90 - P75` estimates flexible reserve room.
- `buffer_need = max(0, P90 - target)` estimates uncovered reserve need.

Volatile categories should usually place excess need into buffer instead of permanently raising the category target.

## Companion files

Use the files in this skill's base directory as progressive disclosure:

- `workflow.md` — Mandatory workflow and proposal gate order.
- `fit-framework.md` — Hard Budget Fit Framework checks derived from the research paper.
- `allocation-rules.md` — Category type, cap, floor, sparse-category, and tier rules.
- `output-contract.md` — Required evidence and user-facing output shape.
- `validation-checklist.md` — Final checks before `propose_budget_plan`.

For a full budget recommendation, read `workflow.md`, `fit-framework.md`, `allocation-rules.md`, `output-contract.md`, and `validation-checklist.md` before answering or calling `propose_budget_plan`.

## Mandatory summary

1. Call `budget_get_plan` for the target month with an explicit `as_of` date to read the authored allocation snapshot and proposal revision. When it reports `no_effective_plan`, treat that only as permission to propose the first plan; do not invent current-plan financial facts. Call `budget_analyze_execution` separately when current spend, remaining budget, utilization, calendar day counts, or straight-line daily allowances are needed. It does not publish forecasts, ETA, historical fit, percentiles, risk, volatility, or reserve estimates; obtain complete-month inputs from `budget_history_read` and calculate those with `analysis_exec`.
2. Resolve searchable `budget_history_read` by exact name, invoke it through `use_tool`, and read at least 3 recent complete months. It returns raw monthly category amounts only.
3. Use the most suitable installed language through `analysis_exec` to calculate category activity, sparsity, averages, percentiles, SD/CV, reserve estimates, tier totals, or other recommendation inputs. Project newly needed immutable inputs as `{ "name": <display name>, "selection": <selection>, "evidence_ref": "vN" }`, choosing `value` for one canonical quantity, `record` for a complete evidence row, or `result` for the complete immutable read result. Discover persistent projection paths in `$VESTRY_DATA_DIR/_manifest.json`, inspect each file's `anchor` for canonical semantics, and publish results through `$VESTRY_RESULTS_PATH` with unit, currency, rounding, and `scope_relation="comparison"` when applicable. Later commands reuse the workspace without resupplying inputs; the runtime owns the inherited data lineage and execution receipt. If execution returns `running`, continue with `analysis_write`. Do not present these temporary calculations as canonical ledger metrics.
4. If the primary budget goal is missing, the **next tool call must be `ask_user_question`**. Never ask this in a plain-text chat reply.
5. Present three total-budget tiers: loose, balanced, tight.
6. The total-budget tier choice must be collected with **`ask_user_question`**. Never ask the user to type the tier choice in chat.
7. Sparse-category and possible fixed-pattern confirmations must be collected with **`ask_user_question`** before zeroing, cutting, or fixed treatment.
8. Only call `propose_budget_plan` after the validation checklist passes. Copy `scope_fingerprint` and, when present, `source_revision` from the same `budget_get_plan` result. Existing plans require complete replacement snapshots; a `no_effective_plan` read may create the first plan without a source revision. `propose_budget_plan` is a searchable capability: resolve its schema with `tool_search` (`exact: "propose_budget_plan"`) — ideally in parallel with the diagnostic reads — and invoke it through `use_tool`.

Do not call `propose_budget_plan` directly from a fresh reallocation request unless the user already selected a goal, selected a total-budget tier, and resolved sparse necessary-category questions in the same context.

## Ask-user gate

For this skill, finite choices are tool-only. If you need the user's choice of goal, budget tier, fixed-pattern confirmation, sparse-category treatment, or whether a category can be set to zero, call **`ask_user_question`**. Do not ask these questions in prose, bullets, markdown, or a closing sentence.
