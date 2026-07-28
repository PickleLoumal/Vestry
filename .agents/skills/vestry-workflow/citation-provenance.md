# Vestry Citation And Provenance

Use this module whenever a fact, quantity, date, formula, citation marker,
Guardian decision, confidence label, or source hovercard is touched.
For tool-produced evidence, apply the producer, scope, snapshot, and replay
rules in [tool-contracts.md](tool-contracts.md) first; this module governs how
that canonical evidence becomes claims, citations, and verification outcomes.

## Contents

1. [Product objective](#product-objective)
2. [`fact-citation` is always loaded](#fact-citation-is-always-loaded)
3. [End-to-end evidence chain](#end-to-end-evidence-chain)
4. [Canonical evidence contract](#canonical-evidence-contract)
5. [Model projection](#model-projection)
6. [Claim and marker contract](#claim-and-marker-contract)
7. [Formula and quantity semantics](#formula-and-quantity-semantics)
8. [User evidence](#user-evidence)
9. [Fail-soft verification](#fail-soft-verification)
10. [Cache is not a provenance explanation](#cache-is-not-a-provenance-explanation)
11. [Review checklist](#review-checklist)

## Product Objective

Citation exists to make a high-quality answer inspectable. It must not turn the
answer into validator-shaped prose, force the model through impossible
contracts, or destroy a useful response because one marker is imperfect.

Optimize together for:

- factual and numerical accuracy;
- correct units, scope, and entity identity;
- professional natural-language output;
- visible source traceability;
- claim-local uncertainty;
- reliable long-run behavior.

Prompt instructions are not a substitute for a coherent data and validation
contract.

## `fact-citation` Is Always Loaded

The complete current `fact-citation` protocol is a server-enforced synthesis
dependency.

- Keep it in `ALWAYS_LOADED_SKILL_IDS` or the equivalent deterministic path.
- Do not depend on classifier recommendation or the model voluntarily calling
  `Skill` before it can cite facts.
- Exclude it from ordinary discovery/recommendation UI and “Reviewed N items”
  counts so it is not loaded twice or presented as optional.
- Missing/invalid protocol loading fails clearly; do not silently fall back to
  a short stale prompt.
- When provenance architecture changes, update the skill protocol, runtime
  injection, compiler/validator, examples, and tests as one contract.

## End-To-End Evidence Chain

Verify every link:

```text
source snapshot / user statement
  -> service or tool result
  -> evidence materialization
  -> canonical evidence ledger
  -> compact model projection
  -> answer marker / value token
  -> claim compiler
  -> deterministic verification / critic
  -> runtime event and persistence
  -> WS/SSE normalization
  -> live and history renderer
```

A fact existing in the repository or tool output is not sufficient. It must
remain identifiable and valid at the model, verifier, persistence, and UI
boundaries.

## Canonical Evidence Contract

Every evidence-backed quantity or fact should carry the applicable fields:

- stable evidence ID;
- semantic metric/fact ID;
- canonical value and JSON-safe serialized value;
- explicit quantity identity: currency, percentage, ratio, count, duration,
  date, or scalar;
- human display value;
- source kind and source revision/content hash;
- locator into the immutable source snapshot;
- actor/entity/ledger scope;
- analysis `scope_fingerprint` including ledger identity;
- `as_of`, start/end dates, timezone, reporting currency, and aggregation grain
  when relevant;
- calculation method and input evidence IDs for derived quantities;
- confidence/verification state and reason when not fully verified.

Do not hash one shape, serialize another, and verify a third. Normalize at the
wire/persistence boundary while preserving canonical quantity semantics and
stable content hashes.

## Model Projection

`evidence_only` is a safety projection, not permission to erase the tool's
meaning.

- The executed handler must materialize evidence; a ToolDef extractor field is
  inert unless the runtime actually invokes it.
- Include a concise, number-free qualitative summary and explicit availability
  state so the model understands what the result represents.
- Retain full source/evidence detail in the evidence ledger or source snapshot.
- Give the model the bounded subset required for the current analysis rather
  than every category/tag fact by default.
- Do not leak uncited bare numbers through nested/raw fields.
- Do not project a valid result into `{summary_text: ""}` and then classify it
  as “no data.”

Test repository/service -> handler -> evidence attachment -> model projection,
not each piece in isolation.

## Claim And Marker Contract

- Every standalone tool-derived number in the answer, including headings,
  tables, captions, and comparison labels, is written as the exact canonical
  display value required by `fact-citation`, with identifying scope beside it.
- Narrative/source citations and numeric value bindings remain distinct where
  the renderer/contract distinguishes them.
- Headings and Markdown table cells go through the same citation-aware renderer
  as paragraphs.
- Claim segmentation must understand Chinese and English punctuation without
  turning a trailing `[cite:…]` into a citation-only claim that the validator
  then rejects for lacking visible text.
- The compiler and prompt must agree about marker placement. Never demand a
  form that the parser deterministically splits into an invalid claim.
- Avoid adding regex exceptions for every observed sentence. Fix tokenization
  or the marker grammar at its owner.

## Deterministic Quantity Binding At The Existing Compiler Seam

Provider marker compliance is not the evidence integrity boundary. When a
provider copies an exact tool-backed quantity without `[value:…]`, repair it
inside the existing `AnswerAttributor` path against the current canonical
`AttributionRunSnapshot`; do not create a second evidence path.

- Keep one chain: canonical tool evidence -> current-run handle ->
  `AnswerAttributor` -> Guardian -> the existing claim assessment/confidence
  contract.
- Do not add a parallel evidence ledger, recovery graph, shadow publication
  path, or duplicated alias/value catalog at the tool frontier. In particular,
  a bounded catalog that claims to be complete after truncation is invalid.
- A first binding requires an exact canonical decimal identity, explicit
  matching unit/currency, and one uniquely resolvable candidate. Evidence with
  entity/category/account scope additionally requires that scope in the same
  answer line or table row.
- Preserve established-value reuse: when an earlier `[value:alias]` has already
  bound a quantity, a later exact or supported rounded copy may reuse it when
  no conflicting known scope is stated.
- If the later text explicitly names another known entity/category/account
  scope, do not reuse the earlier binding even when the visible number matches.
  Numeric equality never overrides a scope conflict.
- A valid exact current-run value handle may remain an explicit
  disambiguation candidate, but it never overrides a value/unit/scope
  conflict. Never manufacture a new `EvidenceItem`, source snapshot, formula,
  or confidence policy merely to repair provider authoring.
- Ambiguous, mismatched, unitless, or untyped quantities remain visible and
  unbound. Publish them through the existing claim-local
  `unsupported`/`unverifiable` confidence state and reason codes; do not hide
  the value or fail the whole answer for an authoring omission.
- Continue to fail closed for source snapshot, graph closure, evidence hash,
  formula identity, or other true integrity corruption.

## Formula And Quantity Semantics

Validate dimensional identity before publishing derived evidence.

- Addition/subtraction requires compatible quantity identities.
- `currency - scalar`, `percentage - scalar`, or unrelated-currency arithmetic
  is invalid unless an explicit conversion/semantic transform makes it valid.
- A percentage-point difference is not the same as ratio subtraction.
- Output scope must match every input scope for ordinary derivations; checking
  only that inputs match each other is insufficient.
- Cross-period/entity comparisons require an explicit comparison contract, not
  a forged same-scope fingerprint.
- Formula literals that represent user-provided financial values first become
  evidence aliases tied to the current run/source snapshot.
- An alias must match its canonical evidence value and unit before use.
- Invalid formulas fail locally; other valid calculations and the answer
  continue.

Prefer formulas from same-unit canonical values, for example budget overspend:

```text
(spent - allocated) / allocated * 100
```

Do not compute `utilization_percentage - 100_scalar` and label the output as a
verified percentage.

## User Evidence

User-provided numbers are authoritative statements, not automatically verified
external facts.

- Save an immutable query/message snapshot or a bounded source excerpt.
- Bind content hash and locator/byte span to the evidence.
- Convert a user number to a current-run alias before formula use.
- If no source snapshot is available, mark it user-asserted/unverifiable rather
  than automatically passing post-hoc verification.
- Never silently upgrade a Dream profile or memory number into ledger truth.
  Preserve its source class and confidence.

## Fail-Soft Verification

Verification is claim-local by default.

```text
verified claim -> normal verified presentation
repairable marker defect -> deterministic/local marker repair
uncertain or unverifiable claim -> preserve with lower confidence/reason
contradicted claim -> remove or rewrite that claim only
systemic source corruption -> block affected evidence family, not unrelated prose
```

- Do not clear the full draft and ask the model to rewrite everything for a
  localized bare quantity, punctuation, or marker issue.
- Do not make a non-fatal Guardian flag destroy an otherwise professional
  answer.
- Cap model revision loops. Revision must not re-run tools or change verified
  facts unless the tool frontier is explicitly reopened.
- If a verifier/critic dependency fails, terminalize the run and deliver a
  flagged answer rather than hanging.
- Surface confidence honestly; do not label uncertain claims “verified.”
- Reserve whole-answer blocking for systemic corruption where delivery would
  materially mislead the user.

## Cache Is Not A Provenance Explanation

Provider cached input is prompt-prefix computation reuse, not reuse of an old
answer. Missing amount citations or repeated prose must be traced through
protocol loading, evidence projection, model output, claim compilation, and
rendering before cache is suspected.

## Review Checklist

- [ ] `fact-citation` loads deterministically and is not double-counted.
- [ ] Tool handler actually materializes evidence before projection.
- [ ] Availability is explicit; missing does not become numeric zero.
- [ ] Every visible quantity has value, unit, locator, revision, and scope.
- [ ] `scope_fingerprint` includes ledger/entity identity.
- [ ] Derived output scope matches its inputs.
- [ ] Ratio and percentage display/canonical values agree.
- [ ] User evidence points to an immutable snapshot or is marked unverifiable.
- [ ] Chinese punctuation and trailing citations compile into one valid claim.
- [ ] Headings and tables render numeric bindings.
- [ ] Bare tool quantities are repaired only through the existing compiler and
      current canonical snapshot.
- [ ] First bindings require exact value/unit/scope identity; repeated bindings
      reject explicit scope conflicts without breaking safe citation reuse.
- [ ] No duplicate alias/value frontier catalog or parallel evidence path was
      introduced.
- [ ] Ambiguous authoring uses the existing claim confidence contract instead
      of whole-answer blocking.
- [ ] A localized failure preserves the rest of the answer.
- [ ] Critic/verifier failure terminalizes rather than stalls.
- [ ] Live and hydrated citations/hovercards are identical.
