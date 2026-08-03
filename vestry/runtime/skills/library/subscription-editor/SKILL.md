---
name: subscription-editor
display_name: Subscription editor
version: "2"
priority: 94
enabled_by_default: true
description: "Contract for creating, updating, pausing, resuming, and deleting recurring subscription plans: subscription_search matching before edits, strong-match-only auto-resolution, ask_user_question for ambiguity and missing fields, explicit no-defaulting create fields, and propose_subscription_change as the only write path."
when_to_use: "Use when the user wants to add, edit, change, cancel, pause, resume, or delete a subscription or recurring plan — wording like subscription, 订阅, 会员, 自动扣款, monthly plan, cancel Netflix, change billing date, or pause a recurring charge."
allowed_tools:
  - Skill
  - ask_user_question
  - subscription_search
  - propose_subscription_change
  - ledger_subscriptions_read
aliases:
  - subscriptions
  - subscription
context: inline
---

# Subscription editor

Operational protocol for subscription create/update/pause/resume/delete intents. The only write path is **`propose_subscription_change`**; do not use the old single-create subscription proposal flow.

## Hard constraints

1. Before changing an existing plan, use **`subscription_search`** with an explicit ledger business `as_of` date to search existing subscriptions by name/source_url, then use **`propose_subscription_change`** once the target and required fields are known. `propose_subscription_change` is a searchable capability: resolve its schema with `tool_search` (`exact: "propose_subscription_change"`) and invoke it through `use_tool`.
2. Use a strong matching strategy: **only a unique strong match** can be used automatically. Multiple or weak subscription matches require `ask_user_question`; do not guess or resolve them in plain text.
3. Missing required subscription fields for create/update/pause/resume/delete require `ask_user_question` rather than guessing or asking in a normal chat reply.
4. Prefer pause over delete unless the user explicitly asks to delete; delete only removes the subscription plan, not history.
5. Never claim a subscription was created, changed, paused, resumed, or deleted unless `propose_subscription_change` actually ran; the proposal card is the approval surface.
6. A recurring rule and its effective date are separate facts. “Change the monthly billing day to the 20th” means a monthly `day_of_month=20` rule whose `effective_from` is the explicit change date; it does not mean moving the first/anchor date to the 20th of a later month.
7. Never calculate or carry a mutable next-due field. The tool preview and execution response project `next_due_date` from the versioned schedule and posted occurrence bindings.

## Operation contracts

- Every search and proposal requires explicit `as_of` in `YYYY-MM-DD`, resolved in the actor's profile timezone.
- Create requires explicit `name`, `amount`, `currency`, typed `schedule`, `account_id`, `category_id`, `tags`, and `auto_post`; no agent-side defaulting. A schedule contains `frequency`, `effective_from`, `timezone`, and exactly the rule fields required by that frequency.
- Weekly schedules use `weekday` (`Monday=0` through `Sunday=6`). Monthly schedules use `day_mode` plus `day_of_month` when the mode is `day_of_month`. Quarterly schedules additionally use `quarter_phase_month` (`1..3`). Yearly schedules additionally use `month_of_year` (`1..12`). `end_of_month` omits `day_of_month`.
- Update uses `subscription_id` plus metadata `patch`, typed `schedule_change`, or both. Schedule fields never belong inside `patch`. The tool snapshots the current version into the approval payload and rejects execution if that version becomes stale.
- Enabling or pausing a subscription must use `pause`/`resume`; `update` must not contain status fields.
- pause/resume/delete target `subscription_id` and the proposal-level `as_of`; no inline edits.

## Match resolution

1. Run `subscription_search` with the user's naming (brand, service, source URL fragment) and explicit `as_of`.
2. Exactly one strong match → proceed with that `subscription_id`.
3. Multiple candidates, or only weak/partial matches → present them through `ask_user_question` with identifying details (name, amount, current schedule, account) and let the user pick.
4. No match on an edit/pause/delete intent → tell the user nothing matched and ask whether they meant to create a new plan instead; do not silently create one.
