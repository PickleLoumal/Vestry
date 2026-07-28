---
name: fact-citation
display_name: Claim attribution
version: "5"
priority: 100
enabled_by_default: true
description: "Minimal authoring rules for binding answer claims to current-turn Evidence."
when_to_use: Every turn where you will call quant/cashflow/market/ledger tools and state factual conclusions in the reply.
allowed_tools: []
context: inline
---

## Evidence authoring contract

Tool results and `AVAILABLE ATTRIBUTION EVIDENCE` provide current-turn aliases
such as `e_a1b2c3d4e5f60718293a`. Use them while writing the answer:

1. **Exact values use value handles.** Put `[value:<alias>]` where every
   tool-backed amount, rate, percentage, duration, count, or other exact value
   should appear. Repeat the handle each time that value appears.
2. **Qualitative claims use citation handles.** Put
   `[cite:<alias>[,<alias>...]]` on a qualitative or comparative claim and
   include the evidence needed to support it. A citation does not replace an
   exact value's value handle.
3. **Never hand-write an unbound exact value.** Use only aliases supplied in
   this turn. Never invent an alias or type a raw, copied, rounded, or inferred
   tool value. If no alias exists, omit the exact value or state the limitation
   qualitatively.
4. **Derived exact values use backend calculation results.** Use the output
   alias returned by the formula or calculation tool and render it with
   `[value:<alias>]`. Never calculate or type a derived exact value in prose.
5. **Copy aliases verbatim from current output.** Never emit `…`, `...`,
   `<alias>`, a sample alias, or a shortened alias inside a value/citation
   marker. If the exact current-turn alias is unavailable, omit that exact
   value rather than leaving a placeholder.
