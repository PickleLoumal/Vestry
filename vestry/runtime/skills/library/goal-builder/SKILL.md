---
name: goal-builder
display_name: Goal builder
domain: personal_finance
version: "11"
priority: 96
description: "Builds and changes factor-only, funding-only, or combined factor-and-funding Vestry Goals from plain language using the canonical Goal contract, real ledger observations, and approval-gated proposals."
when_to_use: "Use for creating or revising a Goal definition, changing Goal lifecycle, binding or funding a Goal account, contributing/releasing Goal funds, or archiving a Goal."
allowed_tools:
  - Skill
  - analysis_exec
  - ask_user_question
  - market_fx_rates
  - vql_propose
---

# Goal builder

Create or change a Goal through the canonical tools and approval cards.

## Choose the method

Start from the user's purpose, timing and flexibility. Assess feasibility against
the resources and obligations that matter to this Goal; risk willingness does
not establish financial capacity. Choose relevant calculations and scenarios,
state their assumptions, and explain meaningful tradeoffs. Use supplied context
and ask only when missing information changes the decision.

Use financial methods when they help; `pf-savings-goals` covers contribution
planning and savings-rate adjustments. A target or deadline does not by itself
make a Goal a savings plan.

## Read authoritative state

Read `vql` relation `goal.definition` before changing an existing Goal and
`vql` relation `goal.catalog` when selecting or changing factors. Read
`vql` relation `goal.default` when existing Goals or shared funding affect the decision.
Choose other reads for missing evidence; existing Goal definitions are not
factor templates. Ask only for missing decisions that materially change the plan
or command.
For creation or a definition revision, resolve
`vql_propose` with `domain="goal"` and `action="define"` and call its returned
versioned ref with `use_tool`.

## Choose useful monitoring

Select the factor combination, windows and thresholds for this Goal. Explain what
each adds to the decision and the basis for its thresholds; consider overlap.
There is no required factor or count. Funding-only is valid when tracking factors
adds no useful information. Use catalog meanings, and explain material risks the
available metrics cannot represent.

Factors track ledger observations, not self-reported projections. Explain unknown
health when observations are absent. Keep factor health, funding progress,
lifecycle and data availability separate; do not invent a combined score.
Priority orders Goals for presentation; it does not reserve or allocate cash.

## Submit the command

A Goal definition is immutable. A revision replaces the whole definition.
Tool schemas own field names, enums and validation. Use canonical decimal strings
for amounts and boundaries.

Save an agreed monthly plan in `funding_plan.start_date`, `target_date` and
`monthly_contribution`, with its currency and target amount. It records intent;
it does not schedule transfers. Keep dates and amounts out of memo-only storage.

When the user has selected an account while creating a Goal, include
`funding_binding` on the create proposal, with the resolved account id and explicit
`include_account_balance` choice. One approval creates the Goal and binds this
account atomically. Show the chosen account and balance-inclusion basis on this
same card. Do not interrupt the user with a later binding proposal or move money
during creation.

For an existing Goal, an explicit bind request plus one resolved account is
complete intent. Propose binding directly without a second confirmation or balance
probe. Read `workflow.md` for rebind, funds transfer or archive operations.

Use exactly one terminal proposal per turn. Include its returned
`[proposal:<group_id>]` token once as its own paragraph. Explain material financial
reasoning before the card. After the card, use at most one short review sentence.
Do not claim execution before card approval.
