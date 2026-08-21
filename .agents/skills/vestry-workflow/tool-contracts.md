# Vestry Professional Tool Contracts

Use this module for every new or changed Vestry tool that reads, searches,
projects, filters, aggregates, explains source data, or proposes an
approval-gated action. It is the common contract beneath Ledger, Quant, Budget,
Scout, Travel, user-document, and other domain tools.

The objective is not merely to make a provider call succeed. A professional
tool produces a typed, source-preserving result that can survive model
projection, citation, persistence, replay, deterministic verification, and L2
inspection without changing meaning.

## Contents

1. [Architectural boundary](#architectural-boundary)
2. [Typed producer contract](#typed-producer-contract)
3. [Canonical query scope](#canonical-query-scope)
4. [Source and occurrence identity](#source-and-occurrence-identity)
5. [Canonical quantities and facts](#canonical-quantities-and-facts)
6. [Typed availability](#typed-availability)
7. [Executable derivations](#executable-derivations)
8. [Compiled execution snapshot](#compiled-execution-snapshot)
9. [Generation-time snapshots](#generation-time-snapshots)
10. [Evidence adapter and model projection](#evidence-adapter-and-model-projection)
11. [Deterministic post-hoc verification](#deterministic-post-hoc-verification)
12. [L1 and typed L2](#l1-and-typed-l2)
13. [Approval-gated action tools](#approval-gated-action-tools)
14. [Schema, codegen, and migrations](#schema-codegen-and-migrations)
15. [Implementation and review protocol](#implementation-and-review-protocol)
16. [Anti-patterns](#anti-patterns)
17. [Review checklist](#review-checklist)

## Architectural Boundary

Keep five responsibilities separate:

```text
source-owned producer/projector
  -> query coordinator
  -> typed result adapter
  -> canonical evidence + immutable tool snapshot
  -> model projection / L1 / typed L2 / post-hoc verification
```

- The source-owned producer decides domain truth. A subscription producer owns
  recurrence and paid slots; a statement producer owns settlement and
  suppression; a search producer owns provider result normalization.
- The query coordinator applies the requested scope, merges compatible typed
  results, sorts, and summarizes. It does not reinvent source-domain logic.
- The adapter validates and serializes the result at the boundary. It must not
  infer missing business facts from labels or UI copy.
- The shared attribution runtime owns source hashes, evidence IDs, call/run
  identity, persistence, replay, and claim binding.
- The renderer presents captured meaning. It is not a second calculation or
  live lookup engine.

Reuse a mature subsystem's standards and shared runtime Interfaces, not its
module ownership or a large source-specific extractor. Do not merge unrelated
domains merely because one already has canonical evidence support. Prefer a
small typed producer plus a small adapter over another evidence god module.

## Typed Producer Contract

Define the result before writing the handler. Prefer Pydantic models,
dataclasses, enums, and discriminated unions over open-ended dictionaries.

A result contract normally includes:

- query scope and scope fingerprint;
- typed records or a discriminated union of source variants;
- canonical facts/quantities;
- source and occurrence identities;
- typed availability and projection issues;
- optional executable summaries/derivations;
- a generation-time detail snapshot for inspection.

For a union, keep source-specific fields on the correct variant. Do not flatten
subscription cadence, installment payment number, statement settlement, and
web URL semantics into a generic `payment` or `result` bag.

Action tools use an action-discriminated union when variants accept different
fields. A provider-visible branch must not advertise a field that its internal
command model forbids. Validation failures return a bounded, value-free field
path and stable error code so the model can repair the actual field without
guessing from a contradictory generic message.

Validate the same contract at REST and Chat/tool seams. A tool handler should
not return a looser shape than the public response model merely because the
model can consume JSON.

## Canonical Query Scope

Every scoped tool declares the identity of the query it actually executed.
Use a domain-specific scope when a generic analysis scope carries assumptions
that do not belong to the domain.

Applicable scope fields include:

```text
actor / tenant / ledger / entity identity
as_of and timezone
horizon_start / horizon_end or start_date / end_date
source types
filters and inclusion/exclusion policy
currency / unit / hierarchy grain when applicable
canonical scope fingerprint
```

Rules:

- Resolve actor, tenant, ledger, timezone, and `as_of` from the active runtime,
  not from display text or a convenient default database.
- Make hidden time dependencies explicit. Replaying the same arguments must
  not silently mean a different date window.
- Canonicalize the exact scope fields with stable key ordering and JSON
  semantics before hashing.
- Include ledger/entity identity. The same dates and filters in two ledgers are
  different scopes.
- Store the canonical scope payload and its fingerprint together. Verification
  must recompute the fingerprint from the payload instead of trusting either
  string independently.
- Comparisons across scopes declare both scopes and comparison semantics; they
  do not forge one shared fingerprint.

## Source And Occurrence Identity

Every record must remain addressable after merging and sorting.

Use the identities that actually exist:

- `source_type` identifies the producer family;
- `source_id` or `entity_id` identifies the stable source entity;
- `occurrence_key` identifies one scheduled/event occurrence;
- `transaction_id`, statement ID, quote ID, document span, or provider result
  ID binds the canonical source record when that identity exists;
- source revision/content hash binds the immutable captured representation.

Do not invent a transaction ID for a forecast, subscription schedule, quote, or
aggregate. Bind those values to their real occurrence/entity identity instead.
Conversely, when a quantity comes from a transaction, retain and verify the
real transaction ID; a matching amount and date are not a strong substitute.

Entity scope and temporal scope remain separate:

```text
entity_scope   = subscription:<id>
temporal_scope = 2026-08-10
occurrence_key = subscription:<id>:2026-08-10
```

## Canonical Quantities And Facts

Every visible fact carries enough meaning to prevent accidental equivalence:

- exact canonical value (`Decimal` internally for money);
- quantity dimension and unit;
- currency where applicable;
- typed semantic key: metric, entity, fact period, aggregation/grain, scenario,
  and canonical unit;
- source authority class, independent from semantic identity;
- display value derived from, not independent of, the canonical value;
- explicit deterministic presentation transforms for every additionally
  supported rendering, including quantum, rounding mode, and notation scale.

Keep exact types through domain calculation and hashing. Convert Decimal,
date, UUID, and immutable containers to JSON-safe values only at the external
wire/event/persistence boundary.

Do not treat matching rendered strings as proof that two quantities have the
same meaning. Unit, measure, entity, temporal scope, and source identity must
also agree.

Never overwrite the canonical Decimal with a rounded display. Producers may
declare an exact display transform; consumers must recompute it exactly and
abstain on collisions. Do not authorize epsilon or nearest-value matching.

## Typed Availability

Never silently convert an incomplete producer frontier into a complete answer.

Use an explicit state such as:

```text
available
partial
unavailable
```

Include typed issues with source type, source ID when known, stable reason
code, and bounded explanation.

- `available`: every requested source family was projected successfully;
- `partial`: at least one record is usable and at least one requested record or
  source failed;
- `unavailable`: no requested record can be represented safely.

The model-facing projection must retain availability. Do not publish a total
as complete when its inputs are partial. Either emit a clearly partial typed
summary with complete issue metadata or omit the summary; never let the model
infer completeness from a bare number.

An empty but successfully queried result is `available` with zero records, not
automatically `unavailable`.

## Executable Derivations

A derived number is professional only when its inputs and operation are
machine replayable.

Store:

- output evidence ID;
- every input evidence ID and/or canonical locator;
- expression or typed operation;
- evaluator version;
- precision and rounding policy where relevant;
- output unit and scope identity.

For a sum, emit the actual input locators and an executable expression such as
`x0 + x1 + x2`. A prose `calculation_method = "sum"` is useful metadata but is
not a formula.

Do not derive a complete total from an incomplete input frontier. Validate
unit, currency, entity, and temporal compatibility before evaluation.

## Compiled Execution Snapshot

Read the repository-wide `Tool execution snapshot` contract in
`../../../CONTEXT.md` before changing registry compilation, provider exposure,
tool search, execution, permission, resume, or durable frontier behavior.

Compile one immutable request-scoped execution view from the canonical
`ToolRegistry`. It binds the versioned catalog, exact provider declarations,
admission request, handlers, capability and resource policy, display metadata,
and result/evidence contract under one content-derived snapshot identity.

The provider request, `tool_search` / `use_tool` addressing, tool-call
resolution, scheduling, permission pause, permission resume, persistence, and
attribution must all use that same snapshot-owned API. Do not rebuild a partial
registry later in `ModelToolLoop`, invent an open-schema fallback for a missing
definition, or keep a second handler map as a compatibility path. Searchable
capabilities remain executable from the snapshot even when the provider sees
only the search/use indirection.

Unsupported addressing, a missing binding, or a mismatched durable snapshot ID
fails at the owning boundary. Do not compensate with speculative handler
wrappers or permissive `additionalProperties` declarations. Attribution may
wrap a handler only as a complete one-for-one binding without changing its
contract identity. A direct callable or transitive service change that affects
behavior advances the explicit tool `contract_version` so the snapshot identity
remains meaningful.

## Generation-Time Snapshots

The scheduler and runtime handler share one typed invocation outcome. Preserve
these distinctions through provider output, runtime events, persistence, and
replay:

- blocked, input-rejected, or preparation-failed before the handler starts;
- handler started and failed, timed out, or was cancelled;
- handler completed but output/evidence validation rejected publication;
- a write completed but a controlled post-hook suppressed publication;
- a dependency is retryably unavailable versus an invariant failure that must
  abort the runtime path;
- side effects are impossible, possible, or require reconciliation.

The result contract has two ordered validation phases. The producer result is
validated before `error=true` can classify the invocation outcome. Successful
results then cross ToolDef-owned evidence attachment and, when declared, a
separate materialized-result validator. A domain failure cannot bypass its
typed producer contract, and a producer validator must not fabricate runtime
`evidence`, `summary`, or `tool_name` fields to validate a shape that does not
exist yet.

Do not reconstruct these facts from `error`, `kind`, or summary strings. Model,
UI, audit, telemetry, and durable payloads are projections of the same typed
outcome. Public projections never include exception messages or exception class
names. Skill manifests do not execute hook scripts; only process-owned typed
hook adapters may block before execution or suppress publication afterward.

Persist the tool result that existed while the answer was generated.

The source snapshot binds, where available:

- interaction/run ID;
- session and user/actor identity;
- call ID and tool name;
- canonical arguments and arguments hash;
- canonical payload and payload hash;
- ledger/entity identity;
- capture time and canonicalization/extractor versions.

Each typed record may also include `detail_snapshot`: the source-owned fields
needed for later inspection, such as date, account, cadence, category, status,
URL, formula inputs, or quote excerpt.

Do not implement citation L2 by re-reading the live database or provider. A
later edit would make the UI disagree with the original answer and hash. A
separate current-state action is allowed only when explicitly labeled as live
state and kept distinct from the answer-time snapshot.

## Evidence Adapter And Model Projection

The evidence adapter is a narrow translation from the typed result to shared
`EvidenceObservation`/`CanonicalQuantity` contracts.

For every evidence item, preserve:

- stable locator into the immutable tool payload;
- canonical value and display value;
- typed semantic key, source authority class, and deterministic presentations;
- source type and source record key;
- entity/source/occurrence identity;
- quantity measure, unit, entity scope, and temporal scope;
- scope payload and scope fingerprint;
- raw source fields when strict replay requires them;
- calculation method and executable derivation for outputs.

The model view is bounded but semantically complete:

- include a concise number-free summary;
- retain typed availability;
- retain non-numeric identity and state needed to interpret aliased quantities
  (for example goal title/status or account identity);
- expose evidence aliases/IDs needed to cite requested facts;
- avoid dumping large raw payloads into the prompt;
- keep the full source snapshot and evidence ledger outside the compact model
  projection.

Evidence is attached in the executed handler/runtime path. Registering an
extractor in metadata without invoking it does not create provenance.

Keep continuation and evidence references in separate namespaces. An evidence
alias identifies a citable fact; it is not a persisted tool-result reference or
a page cursor. A paginated source tool must name its continuation tool and
return an opaque cursor that is replayed with the same filters. Do not add a
second fetch path merely to compensate for an unclear continuation contract.

## Deterministic Post-Hoc Verification

Post-hoc verification uses only generation-time material. It must not call the
model, query live state, or reinterpret prose.

For each cited value, recompute and check the applicable bindings:

1. run/session/call/tool identity;
2. arguments and payload hashes;
3. structured locator resolution;
4. source record key;
5. transaction ID or occurrence/entity identity;
6. canonical raw fields against the bound source record;
7. canonical value, unit, and currency;
8. temporal scope against the source date/period;
9. query scope payload and recomputed fingerprint;
10. ledger/entity scope against the snapshot when available;
11. formula inputs, expression, precision, and output.

Checking that `raw_fields` is JSON-serializable is not verification. When a
strict source binding is declared, compare canonical JSON equality with the
resolved source record.

Do not trust a stored fingerprint merely because it equals evidence metadata;
recompute it from the captured scope, compare it with the tool-result scope,
and bind it to the source record and snapshot ledger identity.

Use stable reason codes and algorithm versions. A local mismatch fails the
affected evidence; it does not erase unrelated verified content.

## L1 And Typed L2

L1 and L2 are projections of the same captured evidence item.

- L1 shows the value, concise source label, period/date, and confidence state.
- Typed L2 shows source-appropriate properties from `detail_snapshot` and
  canonical metadata.
- Different variants may render different rows: transaction, subscription,
  installment, statement, formula/aggregate, web quote, or user excerpt.
- Keep occurrence status separate from source lifecycle status. For example,
  `upcoming` and `active` are not the same field.
- Preserve category paths where hierarchy matters; do not expose only an
  opaque category ID.
- A derived L2 displays the actual expression and input evidence, not only a
  prose method label.

The live answer renderer and hydrated history renderer must consume the same
contract. A field that exists only during streaming is not complete.

## Approval-Gated Action Tools

An action tool separates decision support from mutation:

```text
canonical read -> proposal snapshot -> tool permission -> proposal-group approval
  -> revalidate snapshot -> write once
```

- Read the actionable options before proposing. Bind the proposal to exact
  source IDs, `as_of`, ledger/entity identity, canonical query scope and
  fingerprint, plus a source-owned snapshot fingerprint.
- Tool permission authorizes proposal execution only. Proposal-group approval
  is the separate ledger mutation gate; Chat prose never substitutes for it.
- Return a complete rendering contract through the executed handler:
  `answer_part=proposal_ref`, a stable `answer_token`, and the server-owned
  `proposal_group`. Persist and hydrate the same shape for live and history UI.
- Perform no ledger write while constructing or rendering the proposal.
- At approval, reload the canonical source state and fail closed when the
  snapshot fingerprint or actionable status has drifted. Do not silently
  recompute a materially different action under the old approval.
- Use idempotency keys and durable proposal/item identities so retries cannot
  duplicate a write.
- Treat proposal `409` responses by payload shape. If a newer
  `proposal_group` is present, merge it and retry with its version. If only
  `detail` is present, GET the latest group to synchronize the UI. A failed or
  not-actionable group remains non-editable.
- Session rows store proposal snapshots. When current server state is needed,
  prefer read-time hydration through the proposal service over PATCHing old
  transcript JSON. Thaw immutable JSON before rebuilding typed objects.

For financial actions, apply the stricter rules in `financial-tools.md`,
including exact Decimal/currency identity and source-specific eligibility.

## Schema, Codegen, And Migrations

When the tool contract changes:

1. update the backend typed response model;
2. validate REST and Chat/tool outputs against it;
3. update the evidence adapter and projection;
4. refresh OpenAPI and generated frontend contracts;
5. update typed L2 consumption;
6. add one focused contract/replay/UI regression at the owning seam.

Structured JSON snapshots usually do not require a database migration when the
existing persistence column stores versioned JSON and readers tolerate older
snapshots. A migration is required when changing relational columns,
constraints, indexes, enum storage, or a persisted JSON shape that old readers
cannot version or normalize safely.

Do not run Alembic by habit. First inspect whether a migration file and schema
change exist. If one exists for the local PostgreSQL runtime, apply it through
the repo venv before replaying the affected path.

## Implementation And Review Protocol

Use this sequence:

1. Read registry compiler/execution snapshot, producer, query coordinator,
   handler, extractor, result snapshot runtime, verifier, persistence seam, and
   renderer before designing the fix.
2. State the invariant and identify the earliest divergent owner.
3. Define or update the typed producer result and query scope.
4. Centralize source recurrence/filter/identity primitives before adapting the
   output.
5. Validate the boundary and attach canonical evidence.
6. Confirm compact model projection retains availability and aliases.
7. Confirm L1/L2 use the generation-time snapshot.
8. Replay post-hoc verification and deliberate identity/hash/scope mismatch
   cases.
9. Refresh generated contracts.
10. Perform a separate review for layer direction, duplicate business logic,
    false completeness, serialization drift, and live/history parity.

Use proportional tests. One realistic long-window recurrence case is better
than many helper tests; one replay test that mutates a ledger/source binding is
better than asserting only that a hash field exists.

## Anti-Patterns

Do not:

- make a query tool own recurrence, settlement, or provider truth that belongs
  to a source producer;
- merge a domain into Quant/another tool only to borrow its attribution code;
- copy a large source-specific evidence extractor;
- return loosely typed dictionaries while generated clients claim a stricter
  schema;
- publish one wide action schema whose optional fields are invalid on one or
  more internal command variants;
- discard validation field paths and stable reason codes while instructing the
  model to retry against the same declared schema;
- use a source lifecycle status as an occurrence status;
- emit only the first occurrence inside a multi-cycle horizon;
- use amount/date similarity instead of a real transaction or occurrence ID;
- hash one shape, serialize another, and verify a third;
- call a prose method description an executable derivation;
- summarize partial inputs as a complete total;
- re-read live data for citation L2 or post-hoc verification;
- declare `verified` after checking only JSON validity or stored hash equality;
- add renderer fallbacks for fields the producer should own;
- rebuild provider declarations, handlers, or policy from a second registry
  after the request-scoped execution snapshot has been compiled;
- accept a missing tool definition through an open-schema or synthetic-handler
  fallback;
- treat tool permission or Chat text as approval to mutate;
- approve against a stale action snapshot or silently substitute new options;
- emit a proposal without its stable answer token and server-owned group;
- run a database migration when only versioned JSON response/snapshot fields
  changed.

## Review Checklist

- [ ] The source producer owns recurrence, settlement, and source truth.
- [ ] The query coordinator only scopes, merges, sorts, and summarizes.
- [ ] REST and Chat validate one typed result contract.
- [ ] Source variants use a discriminated union where semantics differ.
- [ ] Actor/tenant/ledger/entity, time window, timezone, filters, and source
      types are explicit in the scope.
- [ ] The fingerprint is recomputable from the stored canonical scope.
- [ ] Every record retains its real source and occurrence/transaction identity.
- [ ] Quantities include exact value, unit, measure, entity, and temporal scope.
- [ ] Rounded/abbreviated displays are producer-declared transforms; raw
      canonical Decimal identity is preserved.
- [ ] Availability is typed; partial inputs cannot masquerade as complete.
- [ ] Derived values list executable formulas and real input locators/evidence.
- [ ] The handler attaches evidence on the actual execution path.
- [ ] One compiled execution snapshot owns provider exposure, addressing,
      handlers, policy, permissions, resume, and result/evidence metadata.
- [ ] No second registry or permissive missing-definition fallback can drift
      from the snapshot used for the provider call.
- [ ] The immutable tool snapshot binds call, payload hash, and ledger/entity.
- [ ] Post-hoc verification compares raw fields, locator, source key, identity,
      value, temporal scope, scope fingerprint, and formula where applicable.
- [ ] L1 and typed L2 render the same generation-time evidence snapshot.
- [ ] Live and hydrated history preserve the same evidence semantics.
- [ ] Action tools read before proposing and bind exact source/scope/snapshot
      identity.
- [ ] Tool permission and proposal-group approval are distinct gates.
- [ ] Approval revalidates drift, is idempotent, and writes only after approval.
- [ ] Proposal rendering survives persistence, replay, `409` hydration, and
      failed/not-actionable states.
- [ ] OpenAPI/generated clients and focused contract/replay/UI tests are
      refreshed.
- [ ] Migration necessity was decided from the persistence contract, not habit.
