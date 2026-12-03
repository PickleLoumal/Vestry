---
name: subscription-editor
display_name: Subscription editor
domain: personal_finance
version: "9"
priority: 94
description: "Create, update, pause, resume or delete a recurring subscription with subscription.change. Resolve an unknown plan or missing schedule terms using subscription.default."
when_to_use: "Use to create, edit, pause, resume or delete a recurring plan. Read-only spending analysis and subscription cost reviews use Finance manager."
allowed_tools:
  - Skill
  - ask_user_question
  - vql_query
  - vql_describe
aliases:
  - subscriptions
  - subscription
---

# Subscription editor

Create, update, pause, resume or delete a ledger schedule through VQL
`subscription.change`. Merchant cancellation and billing remain separate actions;
a saving from cancellation starts when the merchant cancellation takes effect.

## Resolve the request

When the user supplies or has already selected the subscription ID and the
required terms are known, submit the change directly. For example, changing the
first charge date needs the selected ID, frequency, timezone and new date.
Use the new date with the confirmed frequency and timezone in `schedule_change`.
The command accepts the business date in `parameters.as_of` and an update item in
`parameters.changes`.

If the ID or required terms are missing, look up `subscription.default` with
`active_only=false`. The scoped query is in
`Skill(skill="subscription-editor", resource="lookup.md")`.

A unique plausible result, including an obvious spelling correction, is sufficient
to prepare the change. Use `ask_user_question` to resolve multiple plausible targets
or missing required fields. Include each candidate's name, amount, schedule and
account. When an edit has no match, explain the result and ask which plan the user
meant or whether they want to create one.

Carry forward confirmed values and resolved mentions. For a pause request use
`active=false`; delete applies to an explicit request to remove the plan and keeps
posted history.

## Prepare the change

Submit `subscription.change` once for the selected subscription. Use the same
`as_of` business date for the lookup and the command, in the actor's timezone.

- Create requires confirmed `name`, `amount`, `currency`, typed `schedule`,
  `account_id`, `category_id`, `tags` and `auto_post`. Resolve the start date as
  described below. A schedule contains `frequency`, `subscription_date` and
  `timezone`.
- Update uses `subscription_id` plus metadata `patch`, typed `schedule_change`,
  `active`, or a combination. Put all requested changes to one subscription in one
  update item. For “resume and start today”, pass `active=true` and
  `schedule_change.subscription_date=as_of` together, retaining the confirmed
  frequency and timezone. The tool owns the version snapshot and execution check.
- Delete uses `subscription_id` and the command-level `as_of`.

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
