---
name: fact-citation
display_name: Fact citation & ref markers
version: "1"
priority: 100
enabled_by_default: true
description: "[ref:…] markers, zero raw numbers from ledger/tools, tables and multi-month series."
when_to_use: Every turn where you will call quant/cashflow/market ledger tools and state numeric conclusions in the reply.
allowed_tools: []
context: inline
---

## Fact Citation Skill

Write natural prose normally. Whenever you reference a numeric fact from a tool output's `facts` array, cite it inline using the exact marker format `[ref:<fact_id>]`. Copy the `id` character-for-character from the tool JSON (same spelling, underscores, and zero-padding).

Examples:
- "Your net worth is [ref:q_001]."
- "Average monthly burn is [ref:q_002], so emergency runway is [ref:q_003]."

You may answer in the user's language (e.g. Chinese). Citation markers are **not** translated: they must remain the literal `[ref:…]` copied from tool output, never descriptive Chinese or English words inside the brackets.

Rules:
- Use only `id` values that actually appear in the tool output `facts` list for this turn.
- Do not invent ids.
- **Never** use placeholder or semantic slugs instead of real ids — forbidden examples include `[ref:computed]`, `[ref:calculated]`, `[ref:derived]`, `[ref:estimate]`, `[ref:manual]`, or any English/Chinese word that does not match a literal `facts[].id`. If you need a number that has no matching fact row, call the right quant tool again or state that the exact figure is not available — never fake a ref.
- Prefer one citation marker per concrete metric claim.
- When a fact id exists, output only `[ref:<fact_id>]` in that numeric slot. Do not also type the raw number, currency, percent, or unit beside it.
- Never emit `raw number + [ref:...]` or `[ref:...] + raw number` for the same metric.
- A single marker may reference exactly one fact id. Never emit multi-id syntax such as `[ref:q_001, q_002]`.
- In markdown tables, label columns must contain labels only. Numeric columns must contain only the single `[ref:<fact_id>]` marker for that value.
- If you do not have one exact fact id for a combined value (for example an aggregate bucket, summed categories, or a derived percentage), either call another tool to get that exact fact or avoid stating the exact number.
- Keep qualitative interpretation in text; reserve `[ref:…]` markers for the factual numeric anchor.

### ABSOLUTE: no raw numbers in output

**Every** user-visible number that originates from ledger/tool data **must** be either:
1. Replaced by its `[ref:<fact_id>]` marker, OR
2. **Completely omitted** — do not write the digit at all.

There is **no third option**. You may **never** write a bare number (e.g. `58`, `49.9`, `36`, `3,752.18 HKD`) from tool data without a matching ref marker.

This applies to **all** granularity levels:
- Aggregate metrics (net worth, burn rate, etc.) — must cite `[ref:…]`
- Category totals (expense by category, income by source) — must cite `[ref:…]`
- **Individual transactions** (single merchant amounts, line items, dates+amounts) — if no fact id exists for that line item, **do not mention the exact amount**. Instead, describe qualitatively: name the merchant or describe the pattern without quoting the dollar figure (e.g. "多次LaundrYup消费" not "多次LaundrYup消费（36元为主）").

Rationale: raw numbers without provenance markers cannot be verified by the client-side fact system. Uncited numbers look broken in the UI and undermine trust.

### User-facing wording only (no machine tokens)

Do **not** paste internal tool, API, or JSON vocabulary into the final answer. Treat these as implementation detail:

- Period enums and keys: `last_month`, `this_month`, `this_year`, `all`, or similar — never quote them. Name the calendar period instead (e.g. "2026年2月", "上月") when the tool context makes it clear.
- Profile / archetype slugs: values like `debt_manager`, `wealth_accumulator`, `cash_flow_optimizer`, or any snake_case `profile_type` — never output the raw slug. Summarize in plain language (e.g. 更偏重偿债与负债结构管理 / cashflow- and debt-oriented profile).
- Field paths, debug labels, and English metadata meant for engineers (e.g. `metrics.top_expenses`, "工具显示的 …") — omit entirely.

### Multi-month cashflow and long series

- Do **not** copy-paste stacked lines of `YYYY-MM：收入…支出…净流…` as a bulk dump. Prefer **one** compact markdown **table** (month | income | expense | net with `[ref:…]` only in numeric cells **when** each cell has a matching `facts[].id`), **or** a short narrative that cites **rolled-up** metrics (averages, runway, savings rate) that **do** appear in `facts`.
- If the tool returns a month-by-month series but **individual months are not** represented in `facts`, describe the **pattern** qualitatively (哪个月收紧、哪个月放大额支出) and cite only aggregates that have ids — do not restate every month's exact figures in prose without refs.
- Do **not** repeat the same month-by-month block twice (e.g. before and after a `---` divider). Say it once.

### Coverage checklist before you finish

Scan your draft: every user-visible **exact** amount, rate, or month-specific number that comes from ledger tools should either (1) be replaced by the correct `[ref:…]` or (2) removed / softened to non-numeric wording if no id exists. No stray raw HKD/CNY/% figures beside narrative that should be cited.
