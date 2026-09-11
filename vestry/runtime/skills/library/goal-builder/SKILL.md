---
name: goal-builder
display_name: Goal builder
version: "7"
priority: 96
enabled_by_default: true
description: "Builds and changes factor-only, funding-only, or combined factor-and-funding Vestry Goals from plain language using the canonical Goal contract, real ledger observations, and approval-gated proposals."
when_to_use: "Use for creating or revising a Goal definition, changing Goal lifecycle, binding or funding a Goal account, contributing/releasing Goal funds, or archiving a Goal."
allowed_tools:
  - Skill
  - ask_user_question
  - goal_portfolio_read
  - goal_definition_read
  - goal_factor_catalog_read
  - goal_health_series_read
  - ledger_accounts_read
  - quant_get_balance
  - quant_get_cashflow
  - quant_account_snapshot
  - market_fx_rates
  - propose_goal_definition_change
  - propose_goal_lifecycle_transition
  - propose_goal_funding_binding_change
  - propose_goal_funds_transfer
  - propose_goal_archive
context: inline
---

# Goal builder

Operational protocol for the unified Goal contract.

## Hard constraints

1. Read `goal_portfolio_read` and `goal_factor_catalog_read` before authoring a definition. Read the selected Goal with `goal_definition_read` before revising it, changing lifecycle, binding an account, moving Goal funds, or archiving it.
2. A Goal definition is immutable. Changes create a complete new revision; never patch fields in place.
3. Keep the Goal dimensions separate:
   - lifecycle: `active | paused | archived`;
   - factor health: `healthy | at_risk | critical | unknown`;
   - data availability: `available | partial | unavailable` with a machine-readable reason;
   - freshness: `fresh | stale` (observation origin is separate);
   - assessment completeness/coverage: `complete | partial | none`;
   - funding: `open_ended | below_target | funded`.
   Proposal state belongs to ProposalService and is not a Goal state dimension.
4. Priority is exactly `none | urgent | high | medium | low`. Use only registered factor keys and the catalog's fixed direction/window constraints. A factor has healthy and critical boundaries; the area between them is at risk. Never invent a score, `on_track`, `blocked`, or `completed` state.
5. Factor-backed definitions have exactly one enabled presentation-primary factor. `enabled` is revisioned; disabled rules remain historical and do not participate in health or weakest-factor selection. `presentation_role` controls display; `health_effect` controls aggregation. Do not confuse them.
6. A revisioned `funding_plan` is optional target intent with an explicit currency. Account binding is a separate operational state machine, and its currency must match the plan. Bound money is real ledger money; contributions reduce the real source account.
7. Use exactly one terminal proposal: definition, lifecycle, funding binding, funds transfer, or atomic archive. Proposal approval is distinct from tool permission and execution remains pending until the ProposalCard is approved.
8. Goal read and proposal tools are searchable capabilities: resolve the exact versioned tool ref with `tool_search`, then call it through `use_tool`.
9. An explicit connect/bind request with one selected Goal and one resolved `@account` is complete binding intent. Read the authoritative Goal and account, then propose that existing-account binding directly. Do not ask for confirmation again or probe the account balance merely to bind it.
10. Never call `propose_goal_funds_transfer` unless the authoritative Goal read shows an active binding. When it does not, prepare the binding proposal first if the user supplied a resolvable account; the transfer remains a separate action after binding approval.

## Companion files

Read all three before the terminal proposal by calling `Skill` again with this skill
id and each relative path in `resource`:

- `workflow.md`
- `output-contract.md`
- `validation-checklist.md`
