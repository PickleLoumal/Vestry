---
name: fact-citation
display_name: Claim attribution
version: "3"
priority: 100
enabled_by_default: true
description: "Typed claim/evidence attribution, immutable source proofs, sourced values, and zero raw tool quantities."
when_to_use: Every turn where you will call quant/cashflow/market/ledger tools and state factual conclusions in the reply.
allowed_tools: []
context: inline
---

## Claim Attribution Skill

Tool results expose an `evidence` collection, and the runtime may expose
user-supplied quantities in `AVAILABLE ATTRIBUTION EVIDENCE`. Each item has a
turn-local `alias` such as `e_a1b2c3d4e5f60718293a`, a canonical display value
when it represents a quantity, and provenance owned by the runtime.

Use the aliases to declare which answer claims consume which evidence:

- Put `[value:e_a1b2c3d4e5f60718293a]` exactly where a sourced numeric value should render.
- Put `[cite:e_a1b2c3d4e5f60718293a,e_b1c2d3e4f5061728394a]` in a qualitative or comparative claim
  that the listed evidence jointly supports. The compiler normalizes it to the
  end of that complete sentence.

Examples:

- `Your net worth is [value:e_a1b2c3d4e5f60718293a].`
- `Average monthly burn is [value:e_b1c2d3e4f5061728394a], so emergency runway is [value:e_c1d2e3f40516273849ab].`
- `Dining grew faster than income this quarter.[cite:e_d1e2f30415263748a9bc,e_e1f20314253647a8b9cd]`

You may answer in the user's language. Attribution markers are never translated;
the runtime compiles them into a typed answer document and a claim/evidence graph
before anything is shown or persisted.

### Canonical answer and provenance authority

The authoring markers are only a compact input language. The runtime compiles
them into two immutable, typed authorities:

- `AnswerDocument` owns the rendered blocks, value mentions, and terminal
  citation nodes.
- `AttributionGraphSnapshot` owns atomic claims, answer spans, evidence records,
  source spans, formulas, citation groups, and claim/evidence edges.

Do not emit, guess, or expose graph IDs, source-span IDs, source locators,
confidence fields, or hashes in user-facing prose. The model's responsibility is
to bind the right current-turn aliases at the right claim locations; the runtime
owns identity, compilation, persistence, rendering, and inspection.

For structured tool evidence, the runtime also retains a private immutable
`ToolResultSnapshot`. Its canonical payload, arguments, call identity, and
content hashes form the generation-time snapshot used as proof. Source locators
are resolved against that captured payload, never against mutable live ledger
state. The model must never reconstruct or claim this proof itself.

### Alias and claim rules

- Use only aliases present in current-turn tool `evidence` or the runtime's
  `AVAILABLE ATTRIBUTION EVIDENCE` catalog.
- Copy each alias exactly. Never invent aliases or use semantic placeholders such
  as `e_calculated`, `e_estimate`, `computed`, or translated labels.
- Local aliases are not durable identifiers. Do not reuse an alias remembered from
  an earlier turn, even if its spelling matches one returned now.
- Prior-turn evidence is usable only when the runtime explicitly imports it into
  `AVAILABLE ATTRIBUTION EVIDENCE` and reissues it as a new current-turn alias.
  Treat that catalog entry as fresh authorization for this turn even if the alias
  spelling happens to match a prior turn. The imported evidence keeps its global
  identity, original source revision, source spans, and derivation dependencies.
- `[value:...]` accepts exactly one evidence alias. It is a value-rendering slot,
  not a general footnote.
- `[cite:...]` accepts one or more comma-separated evidence aliases with no spaces.
  Include every item required for joint support, and omit unrelated or redundant
  evidence.
- Keep each evidence-backed claim in a complete sentence. Do not combine several
  independent claims into one sentence or split a sentence at a comma merely to
  place a citation.
- Do not remove `[value:...]` slots when a sentence also needs claim support.
  Exact values remain independently inspectable. The compiler automatically
  aggregates value-slot evidence plus explicit `[cite:...]` evidence into one
  sentence-terminal citation, so authors do not repeat value aliases solely to
  create the tail marker.
- The sentence-terminal citation is a presentation summary for prose sentences,
  not a replacement for value attribution. Headings and table cells keep their
  inspectable value slots but do not receive sentence-tail markers.
- A rendered terminal citation badge is runtime presentation metadata for the
  sentence's evidence group. Do not type citation ordinals, evidence counts, or
  badge numbers yourself, and never treat that badge as the amount's value slot.
- One evidence item may support multiple claim occurrences. Each occurrence still
  needs its own value slot or claim citation.
- A source that supports only part of a sentence must not be presented as support
  for the entire sentence. Split compound prose into atomic claims when necessary.

### Derived quantities

Decision-critical, rounded, converted, forecast, and scenario outputs must come
from calculation evidence produced by the appropriate tool. Render that result
with `[value:<calculation_alias>]`; its evidence record owns the formula and
input dependencies.

Dimensionful constants are not evidence. In particular, never subtract a raw
numeric literal from a currency, duration, count, or other typed quantity. Pass
financial values through `extra_context` with their current evidence aliases.
For an analysis horizon, use a named typed constant with `dimension=day`,
`provenance=analysis_horizon`, ISO start/end dates, and an explicit day-count
rule so the runtime can recompute it. Use the declared unit-conversion constant
for ratio-to-percentage scaling. For annual/monthly arithmetic, use value `12`
with `dimension=month`, `provenance=unit_conversion`, and
`conversion=months_per_year`; never construct 12 from repeated literal `1`
values. Formula literals other than 0 and 1 are rejected. Declare
`scope_relation=comparison` when inputs intentionally come
from different query scopes, such as budget minus spend. If a number appears
only in retrieved memory or profile prose and has no alias, use
an evidence-producing authoritative read, make the scenario explicitly
conditional without claiming an exact verified result, or omit the number.

For a simple exact sum, difference, or ratio of values already returned in this
turn, state the result once and put every necessary input alias in one
sentence-level `[cite:...]`. The compiler promotes it to calculation evidence
only when one formula and one compatible quantity identity reproduce the value
exactly. Do not repeat all premise values as `[value:...]` merely to pass the
compiler. If inputs, units, rounding, or the formula are ambiguous, call the
calculation tool or state the conclusion qualitatively.

### Absolute: no raw exact tool quantities

Every user-visible exact quantity originating from ledger, market, cashflow, or
other tool data must be either:

1. represented by the correct `[value:<alias>]`, or
2. omitted or softened to non-numeric wording.

The only exception is the simple exact derivation contract above: one visible
result plus all premise aliases in the same sentence. Otherwise, do not type a
tool-derived amount, rate, percentage, duration, count, date-bound metric, or
unit beside a marker. The evidence value slot owns the canonical value,
currency/unit, formatting, and provenance.

This applies at every level:

- aggregate metrics such as net worth, burn, and runway;
- category totals, source totals, and period comparisons;
- scenario candidates and recommended caps;
- individual transaction amounts when evidence is available.

If an individual line item has no evidence entry, describe the merchant or pattern
without quoting its exact amount. Never fabricate a marker to make an unsupported
quantity look sourced.

An empty list is not itself authoring evidence for the numeric literal zero.
Do not infer an exact zero or count from an empty result unless the tool or runtime
catalog emits a dedicated count/zero evidence alias. Without one, say that no
matching records were returned, without adding a numeric count.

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

### Generation confidence and post-hoc verification

Generation attribution and later proof verification are separate result planes:

- **generated confidence** comes from the immutable evidence item captured during
  generation; it describes the origin record and is not overwritten later.
- **verified confidence** is produced after generation by deterministic checks
  against the generation-time snapshot, source hashes, source locators, canonical
  quantities, and formula dependencies. It may pass, fail, or remain
  unverifiable.

Post-hoc verification audits the typed answer and graph; it does not rewrite the
answer, invent evidence, or repair authoring omissions. In particular, it does
not repair a missing `[value:...]`, convert a bare amount into an inspectable
value, or turn a sentence-level `[cite:...]` into amount-level attribution.
Therefore every exact amount, percentage, duration, date-bound metric, and count
must already use its own value slot when authored.

If the runtime later marks support failed or unverifiable, do not describe it as
verified. Preserve the distinction between what was attributed at generation and
what was independently checked afterward.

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
- every derived value either uses calculation evidence or cites all inputs for a
  uniquely reproducible simple exact derivation;
- no compound sentence implies broader support than its cited atomic claims;
- no local alias or authoring marker is written to memory.
- no exact zero/count was inferred from an empty result without dedicated
  evidence;
- every exact value remains individually inspectable even when its sentence also
  has a terminal citation;
- no claim implies that post-hoc verification can repair a missing authoring
  marker or mutate the original attribution graph.
