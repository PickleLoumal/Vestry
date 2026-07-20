---
name: fact-citation
display_name: Claim attribution
version: "2"
priority: 100
enabled_by_default: true
description: "Evidence aliases, sourced values, claim citations, and zero raw tool quantities."
when_to_use: Every turn where you will call quant/cashflow/market/ledger tools and state factual conclusions in the reply.
allowed_tools: []
context: inline
---

## Claim Attribution Skill

Tool results expose an `evidence` collection. Each evidence item has a turn-local
`alias` such as `e_a1b2c3d4e5f60718293a`, a canonical display value when it represents a quantity,
and source/provenance metadata owned by the runtime.

Use the aliases to declare which answer claims consume which evidence:

- Put `[value:e_a1b2c3d4e5f60718293a]` exactly where a sourced numeric value should render.
- Put `[cite:e_a1b2c3d4e5f60718293a,e_b1c2d3e4f5061728394a]` immediately after a qualitative or comparative claim
  that the listed evidence jointly supports.

Examples:

- `Your net worth is [value:e_a1b2c3d4e5f60718293a].`
- `Average monthly burn is [value:e_b1c2d3e4f5061728394a], so emergency runway is [value:e_c1d2e3f40516273849ab].`
- `Dining grew faster than income this quarter.[cite:e_d1e2f30415263748a9bc,e_e1f20314253647a8b9cd]`

You may answer in the user's language. Attribution markers are never translated;
the runtime compiles them into a typed answer document and a claim/evidence graph
before anything is shown or persisted.

### Alias and claim rules

- Use only aliases present in tool output `evidence` for the current synthesis turn.
- Copy each alias exactly. Never invent aliases or use semantic placeholders such
  as `e_calculated`, `e_estimate`, `computed`, or translated labels.
- Local aliases are not durable identifiers. Do not reuse an alias remembered from
  an earlier turn, even if its spelling matches one returned now.
- `[value:...]` accepts exactly one evidence alias. It is a value-rendering slot,
  not a general footnote.
- `[cite:...]` accepts one or more comma-separated evidence aliases with no spaces.
  Include every item required for joint support, and omit unrelated or redundant
  evidence.
- Place a citation directly after the smallest self-contained claim it supports.
  Do not append one citation to a paragraph containing several independent claims.
- Do not add a redundant `[cite:...]` to a simple numeric claim already grounded
  by its `[value:...]` slot. Use `[cite:...]` when the claim's support is not fully
  expressed by its sourced value slots.
- One evidence item may support multiple claim occurrences. Each occurrence still
  needs its own value slot or claim citation.
- A source that supports only part of a sentence must not be presented as support
  for the entire sentence. Split compound prose into atomic claims when necessary.

### Derived quantities

A derived amount, rate, ratio, average, conversion, or scenario output must come
from calculation evidence produced by the appropriate tool. Its evidence record
must carry the formula and its input-evidence dependencies.

- Render the calculation result with `[value:<calculation_alias>]`.
- Never perform hidden arithmetic and attach an input alias to the result.
- Never cite only the inputs as though they directly contained the derived result.
- If no calculation evidence exists, call the calculation tool or state the result
  qualitatively without an exact quantity.

### Absolute: no raw exact tool quantities

Every user-visible exact quantity originating from ledger, market, cashflow, or
other tool data must be either:

1. represented by the correct `[value:<alias>]`, or
2. omitted or softened to non-numeric wording.

There is no third option. Do not type a tool-derived amount, rate, percentage,
duration, count, date-bound metric, or unit beside a marker. The evidence value
slot owns the canonical value, currency/unit, formatting, and provenance.

This applies at every level:

- aggregate metrics such as net worth, burn, and runway;
- category totals, source totals, and period comparisons;
- scenario candidates and recommended caps;
- individual transaction amounts when evidence is available.

If an individual line item has no evidence entry, describe the merchant or pattern
without quoting its exact amount. Never fabricate a marker to make an unsupported
quantity look sourced.

### Qualitative, comparative, and recommendation claims

Exact values are only one type of claim. Claims such as “spending accelerated,”
“this scenario preserves more runway,” or “this is the safer tested option” need
their own support:

- Cite the evidence set after the atomic claim with `[cite:...]`.
- For comparisons, include evidence for every compared side unless a dedicated
  comparison evidence item already contains the result.
- Separate evidence-backed observations from interpretive or normative advice.
  Do not attach an evidence citation in a way that makes a preference or value
  judgment look directly proven by the tool.
- A recommendation with an exact cap must render the tested cap with `[value:...]`
  and cite any additional evidence supporting the recommendation's reasoning.

### Tables and long series

- In Markdown tables, label cells contain labels only. A sourced numeric cell
  contains its single `[value:<alias>]` marker.
- Do not copy a long month-by-month series into prose. Prefer one compact table
  when each numeric cell has evidence, or cite rolled-up claims and describe the
  remaining pattern qualitatively.
- If a series lacks per-period evidence, do not restate its exact points.
- Do not repeat the same series in multiple answer sections.

### User-facing language

Do not expose internal API enums, snake_case fields, source locators, debug labels,
global evidence IDs, formula IDs, or runtime vocabulary. Use ordinary calendar and
financial language. The attribution inspector, not the prose, owns engineering
provenance details.

### Persistence boundary

Never save turn-local aliases, `[value:...]` markers, or `[cite:...]` markers to
long-term memory. Never copy them into a later answer. The runtime resolves aliases
to globally unique evidence IDs, atomic claims, answer spans, evidence spans, and
claim/evidence edges, then persists that graph. Memory may retain durable narrative
context, not the graph's local authoring syntax.

### Coverage checklist

Before finishing, verify:

- every exact tool quantity is a `[value:...]` slot or has been removed;
- every verifiable qualitative/comparative claim has the necessary `[cite:...]`
  unless its value slots already provide complete support;
- every alias exists in the current turn's `evidence` output;
- joint-support citations include all necessary evidence and no redundant items;
- every derived value points to calculation evidence with complete formula inputs;
- no compound sentence implies broader support than its cited atomic claims;
- no local alias or authoring marker is written to memory.
