---
name: subscription-editor
display_name: Subscription editor
domain: personal_finance
version: "5"
priority: 94
description: "Contract for creating, updating, pausing, resuming, and deleting recurring subscription plans: subscription_search matching before edits, unique-candidate proposal preparation, ask_user_question for ambiguity and missing fields, explicit no-defaulting create fields, and propose_subscription_change as the only write path."
when_to_use: "Use to create, edit, pause, resume or delete a recurring plan. Read-only spending analysis and subscription cost reviews use Finance manager."
allowed_tools:
  - Skill
  - ask_user_question
  - subscription_search
  - propose_subscription_change
  - ledger_subscriptions_read
aliases:
  - subscriptions
  - subscription
---

# Subscription editor

Operational protocol for subscription create/update/pause/resume/delete intents. The proposal path is **`propose_subscription_change`**.

These operations change Vestry's ledger schedule. They do not contact the merchant,
cancel a service contract, or stop merchant billing. A cost-saving estimate starts
when the merchant cancellation takes effect, not when the ledger plan is paused.

## Hard constraints

1. Before changing an existing plan, use **`subscription_search`** with an explicit ledger business `as_of` date to search existing subscriptions by name/source_url, then use **`propose_subscription_change`** once the target and required fields are known. `propose_subscription_change` is a searchable capability: resolve its schema with `tool_search` (`exact: "propose_subscription_change"`) and invoke it through `use_tool`.
2. A unique plausible search result, including an obvious spelling correction, can proceed to a reviewable proposal. Ask `ask_user_question` only when multiple plausible targets or missing identity information prevent selecting one subscription. The proposal card supplies the final approval.
3. Missing required subscription fields for create/update/pause/resume/delete require `ask_user_question` rather than guessing or asking in a normal chat reply.
4. Prefer pause over delete unless the user explicitly asks to delete; delete only removes the subscription plan, not history.
5. `propose_subscription_change` prepares a pending proposal only. Never claim a subscription was created, changed, paused, resumed, or deleted until proposal approval succeeds; the proposal card is the approval surface.
6. `subscription_date` is the subscription date and the calendar-day anchor. For monthly, quarterly, and yearly schedules, its day is reused for later occurrences and clamped to the target month's last day when necessary.
7. Never calculate or carry a mutable next-due field. The tool preview and execution response project `next_due_date` from the versioned schedule and posted occurrence bindings.

## Operation contracts

- Every search and proposal requires explicit `as_of` in `YYYY-MM-DD`, resolved in the actor's profile timezone.
- Create requires explicit `name`, `amount`, `currency`, typed `schedule`, `account_id`, `category_id`, `tags`, and `auto_post`; no agent-side defaulting. A schedule contains `frequency`, `subscription_date`, `timezone`, with no independent day or month fields.
- Every frequency uses only `subscription_date` and `timezone`. Weekly means every 7 days; monthly, quarterly and yearly mean every 1, 3 and 12 months from that date. Month-end clamping preserves the original day for later months. Never provide independent weekday or month fields.
- Update uses `subscription_id` plus metadata `patch`, typed `schedule_change`, `active`, or any combination. `active=true` resumes and `active=false` pauses. Schedule and status fields never belong inside `patch`. The tool snapshots the current version into the approval payload and rejects execution if that version becomes stale.
- A schedule change replaces all unposted dates from the old rule immediately. Its first charge is on the new `subscription_date`, even when that date is in the future; old rules remain only to identify posted history.
- Put every requested change to the SAME subscription in ONE `update` item. For “resume and start today”, pass `active=true` and `schedule_change.subscription_date=as_of` together, retaining the confirmed frequency/timezone. Never split that intent into separate cards or calls. Duplicate subscription IDs in one call are rejected before proposal creation.
- The action variants are `create`, `update`, and `delete`; separate `pause`/`resume` tool actions do not exist. Delete accepts only `subscription_id` and the proposal-level `as_of`.
- Creation and resume start on the user's chosen date, including yesterday or tomorrow; use `as_of` only when no start date was specified. The first charge is due on that start date. A resume without `schedule_change` re-anchors to `as_of`. Resume skips all earlier unposted dates, including those before the pause. Posted charges retain their original amounts, currencies, dates and identities. Future resumes remain paused until that date.
- Use the confirmed frequency and timezone; every calendar position comes from subscription_date. Do not ask for a start date that already defaults to today, and do not invent a separate billing calendar or mutable next-due field.

## Match resolution

1. Run `subscription_search` with the user's naming (brand, service, source URL fragment) and explicit `as_of`. Search includes paused subscriptions by default; do not hide the resume target with `active_only=true`.
2. One plausible result → prepare one card for that `subscription_id`, displaying its actual name.
3. Multiple candidates, or only weak/partial matches → present them through `ask_user_question` with identifying details (name, amount, current schedule, account) and let the user pick.
4. No match on an edit/pause/delete intent → tell the user nothing matched and ask whether they meant to create a new plan instead; do not silently create one.
