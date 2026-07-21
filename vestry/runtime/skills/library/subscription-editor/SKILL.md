---
name: subscription-editor
display_name: Subscription editor
version: "1"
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

1. Before changing an existing plan, use **`subscription_search`** to search existing subscriptions by name/source_url, then use **`propose_subscription_change`** once the target and required fields are known. `propose_subscription_change` is a searchable capability: resolve its schema with `tool_search` (`exact: "propose_subscription_change"`) — ideally in parallel with `subscription_search` — and invoke it through `use_tool`.
2. Use a strong matching strategy: **only a unique strong match** can be used automatically. Multiple or weak subscription matches require `ask_user_question`; do not guess or resolve them in plain text.
3. Missing required subscription fields for create/update/pause/resume/delete require `ask_user_question` rather than guessing or asking in a normal chat reply.
4. Prefer pause over delete unless the user explicitly asks to delete; delete only removes the subscription plan, not history.
5. Never claim a subscription was created, changed, paused, resumed, or deleted unless `propose_subscription_change` actually ran; the proposal card is the approval surface.

## Operation contracts

- Create requires explicit `name`, `amount`, `currency`, `frequency`, `billing_anchor_date`, `account_id`, `category_id`, `tags`, `auto_post`, and `active`; no agent-side defaulting.
- Update uses `subscription_id` plus `patch`. Enabling or pausing a subscription must use `pause`/`resume`; `update`'s `patch` must not include `active`.
- pause/resume/delete only target `subscription_id`; no inline edits.

## Match resolution

1. Run `subscription_search` with the user's naming (brand, service, source URL fragment).
2. Exactly one strong match → proceed with that `subscription_id`.
3. Multiple candidates, or only weak/partial matches → present them through `ask_user_question` with identifying details (name, amount, frequency, account) and let the user pick.
4. No match on an edit/pause/delete intent → tell the user nothing matched and ask whether they meant to create a new plan instead; do not silently create one.
