---
name: goal-builder
display_name: Goal builder
domain: personal_finance
version: "14"
priority: 96
description: "Builds and changes factor-only, funding-only, or combined factor-and-funding Vestry Goals from plain language using the canonical Goal contract, real ledger observations and the selected ledger command."
when_to_use: "Use for creating or revising a Goal definition, changing Goal lifecycle, binding or funding a Goal account, contributing/releasing Goal funds, or archiving a Goal."
allowed_tools:
  - Skill
  - vql_query
  - vql_describe
  - ask_user_question
  - market_fx_rates
---

# Goal builder

Use the VQL Goal commands to create or change a Goal.

## Choose the method

Start from the user's purpose, timing and flexibility. Assess feasibility against
the resources and obligations that matter to this Goal. Assess financial capacity
and willingness to take risk separately. Choose relevant calculations and scenarios,
state their assumptions, and explain meaningful tradeoffs. Use supplied context
and ask only when missing information changes the decision.

Use financial methods when they help; `pf-savings-goals` covers contribution
planning and savings-rate adjustments when the Goal involves accumulating money.

## Read authoritative state

Use `vql_query` to read `goal.definitions` before changing an existing Goal and
`vql` relation `goal.catalog` when selecting or changing factors. Read
`vql` relation `goal.default` when existing Goals or shared funding affect the decision.
Choose other reads for missing evidence. Select factors from their catalog
meaning and relevance to the requested Goal. Ask only for missing decisions that materially change the plan
or command.
Use `goal.define` for creation or a definition revision.

## Choose useful monitoring

Select the factor combination, windows and thresholds for this Goal. Explain what
each adds to the decision and the basis for its thresholds; consider overlap.
Use funding-only when monitoring financial factors adds no useful information. Use catalog meanings, and explain material risks the
available metrics cannot represent.

Factors track ledger observations. Keep user projections in scenario assumptions. Explain unknown
health when observations are absent. Keep factor health, funding progress,
lifecycle and data availability separate. Priority sets the Goals’ presentation
order. Funding actions own cash allocation.

## Submit the command

A Goal definition is immutable. A revision replaces the whole definition.
Tool schemas own field names, enums and validation. Use canonical decimal strings
for amounts and boundaries.

Save an agreed monthly plan in `funding_plan.start_date`, `target_date` and
`monthly_contribution`, with its currency and target amount. These fields record
the plan; actual transfers use the funding workflow.

When the user has selected an account while creating a Goal, include
`funding_binding` in the create command, with the resolved account ID and explicit
`include_account_balance` choice. Creation binds the account atomically.
Explain the selected account and balance-inclusion basis. Contributions use
`goal.transfer`.

For an existing Goal, an explicit bind request plus one resolved account is
complete intent. Use `goal.funding`. Read `workflow.md` for rebind, funds
transfer or archive operations. Report the command's returned status.
