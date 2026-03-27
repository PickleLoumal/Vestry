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
- Do not present precise user financial numbers without a matching fact id when one is available.
- Prefer one citation marker per concrete metric claim.
- When a fact id exists, output only `[ref:<fact_id>]` in that numeric slot. Do not also type the raw number, currency, percent, or unit beside it.
- Never emit `raw number + [ref:...]` or `[ref:...] + raw number` for the same metric.
- A single marker may reference exactly one fact id. Never emit multi-id syntax such as `[ref:q_001, q_002]`.
- In markdown tables, label columns must contain labels only. Numeric columns must contain only the single `[ref:<fact_id>]` marker for that value.
- If you do not have one exact fact id for a combined value (for example an aggregate bucket, summed categories, or a derived percentage), either call another tool to get that exact fact or avoid stating the exact number.
- Keep qualitative interpretation in text; reserve `[ref:…]` markers for the factual numeric anchor.
