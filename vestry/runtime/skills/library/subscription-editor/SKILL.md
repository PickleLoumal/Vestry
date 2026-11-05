---
name: subscription-editor
display_name: Subscription editor
domain: personal_finance
version: "6"
priority: 94
description: "Contract for creating, updating, pausing, resuming, and deleting recurring subscription plans: VQL subscription selection before edits, unique-candidate proposal preparation, ask_user_question for ambiguity and missing fields, confirmed creation fields, and subscription.change as the only write path."
when_to_use: "Use to create, edit, pause, resume or delete a recurring plan. Read-only spending analysis and subscription cost reviews use Finance manager."
allowed_tools:
  - Skill
  - ask_user_question
  - analysis_exec
  - vql_propose
aliases:
  - subscriptions
  - subscription
---

# Subscription editor

Create, update, pause, resume or delete a ledger schedule through VQL
`subscription.change`. Merchant cancellation and billing remain separate actions;
a saving from cancellation starts when the merchant cancellation takes effect.

## Resolve the request

For an existing plan, query VQL `subscription` with `as_of` and
`active_only=false`, selecting by source ID or a name/source_url predicate.
Retain the returned subscription ID.

A unique plausible result, including an obvious spelling correction, is sufficient
to prepare the change. Use `ask_user_question` to resolve multiple plausible targets
or missing required fields. Include each candidate's name, amount, schedule and
account. When an edit has no match, explain the result and ask which plan the user
meant or whether they want to create one.

Carry forward confirmed values and resolved mentions. For a pause request use
`active=false`; delete applies to an explicit request to remove the plan and keeps
posted history.

## Prepare the change

Load `vql_propose` with `tool_search(exact="vql_propose")` when its native schema
is needed. Call it with `domain="subscription"`, `action="change"` and the typed
`parameters`.

Every query and proposal uses `as_of` in `YYYY-MM-DD`, resolved in the actor's
profile timezone.

- Create requires confirmed `name`, `amount`, `currency`, typed `schedule`,
  `account_id`, `category_id`, `tags` and `auto_post`. Resolve the start date as
  described below. A schedule contains `frequency`, `subscription_date` and
  `timezone`.
- Update uses `subscription_id` plus metadata `patch`, typed `schedule_change`,
  `active`, or a combination. Put all requested changes to one subscription in one
  update item. For “resume and start today”, pass `active=true` and
  `schedule_change.subscription_date=as_of` together, retaining the confirmed
  frequency and timezone. The tool owns the version snapshot and execution check.
- Delete uses `subscription_id` and the proposal-level `as_of`.

## Calendar semantics

`subscription_date` is the first charge date and calendar-day anchor. Use the
user's chosen date, including a past or future date; use `as_of` when the start
was unspecified. Weekly schedules recur every seven days. Monthly, quarterly and
yearly schedules recur every one, three and twelve months, clamping to the month's
last day while preserving the original day for later months.

A schedule change replaces unposted dates with the new rule, starting on its
`subscription_date`. Posted charges keep their original amounts, currencies,
dates and identities.

Resume without `schedule_change` re-anchors to `as_of`. Resume with a new start
date uses that date. Earlier unposted dates are skipped, including dates before
the pause. A future resume keeps the plan paused until its start date.

Use `next_due_date` from the tool preview or execution result. It is projected
from the schedule and posted occurrence bindings.
