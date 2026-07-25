# Vestry Engineering Method

Use this module for diagnosis, implementation, architecture review, and
cross-layer bugs. It turns the July 21-22, 2026 sessions into a repeatable way
of working rather than a catalog of one-off fixes.

## Contents

1. [Outcome first](#outcome-first)
2. [Read before designing](#read-before-designing)
3. [Establish the real source of truth](#establish-the-real-source-of-truth)
4. [Trace a hypothesis across layers](#trace-a-hypothesis-across-layers)
5. [Fix the owning contract](#fix-the-owning-contract)
6. [Implement, replay, review](#implement-replay-review)
7. [Proportional testing, not redundant TDD](#proportional-testing-not-redundant-tdd)
8. [Review checklist](#review-checklist)

## Outcome First

Optimize for the user-visible outcome, not for a locally convenient patch.
For Chat and financial analysis, the target is the combination of:

- accurate and professionally expressed conclusions;
- complete, inspectable provenance for factual claims;
- stable single-intent execution, including long provider/tool loops;
- early and truthful progress;
- graceful degradation instead of lost answers or permanent loading;
- a UI whose live, restored, and final states agree.

Do not improve one dimension by silently destroying another. In particular,
do not trade answer quality for validator simplicity, replay correctness for
lower apparent latency, or visual behavior for a speculative performance win.

## Read Before Designing

Before proposing an internal API or implementation pattern:

1. Read the actual caller, owner, transport, persistence seam, and consumer.
2. Read the current tests that encode the contract.
3. Inspect the real runtime/configuration used by the affected product surface.
4. When behavior depends on a provider or library, read its official
   documentation and primary source before relying on memory.
5. Use mature open-source implementations such as Codex or Grok Build as
   evidence when the user asks for them. Compare invariants and failure
   semantics, not filenames or superficial structure.

Do not invent interfaces because a nearby subsystem looks similar. Do not call
an implementation “Codex-like” or “Grok-like” without locating the concrete
mechanism being compared: frontier checkpoints, continuation state, event
batching, connection reuse, tool idempotency, or another named behavior.

## Establish The Real Source Of Truth

Trace the product instance the user is actually running. A repository Docker
database, dev web server, Electron sidecar, embedded PostgreSQL instance, and
packaged app may all contain different data.

For a user-visible data bug, resolve this chain before drawing conclusions:

```text
visible surface
  -> active transport and API process
  -> authenticated actor / ledger / tenant
  -> repository or service call
  -> actual database or external source
  -> response projection
  -> UI hydration and renderer
```

- Prefer a read-only API payload, repository/service output, or database row
  from the active process over screenshot inference.
- Identify the selected actor, ledger, timezone, reporting currency, and
  effective date window without printing credentials.
- State which source was inspected. If an earlier conclusion used the wrong
  environment, retract it explicitly and re-run the trace.
- “The database has the data” is not enough; prove that the active runtime
  reads that database and that the value survives every downstream boundary.

## Trace A Hypothesis Across Layers

Start diagnosis with a bounded hypothesis table. Typical ownership layers are:

```text
UI state
  -> reducer / hydration
  -> SessionActor WebSocket projection
  -> runtime event
  -> VestryLoop step / ModelToolLoop
  -> tool handler
  -> service / repository
  -> persistence or provider
```

For each hypothesis record:

- expected observation;
- actual observation;
- evidence source;
- whether it is eliminated, confirmed, or still open.

Prefer the earliest divergence in the chain. A correct repository value that
becomes empty after `model_view` projection is a projection defect, not a
database defect or an “AI misunderstanding.” A tool result that exists but
cannot construct a runtime event is a serialization-boundary defect.

## Fix The Owning Contract

Do not add a sequence of local patches when the failures share one owner.
Examples of owning-contract fixes include:

- one financial analysis scope instead of date-window logic in every tool;
- one evidence materialization boundary instead of renderer-specific fallbacks;
- one claim parser contract instead of prompt workarounds for punctuation;
- one durable intent lifecycle instead of treating every tool/verification
  stage as a new conversation;
- one shared component/state projection instead of parallel live/history UI.

Before editing, state the invariant in plain language. Then change the smallest
layer that can enforce it for every consumer. Remove obsolete compatibility
paths when the user has explicitly rejected backward-compatible technical debt.

Do not expand scope merely because adjacent code is imperfect. If the defect
reveals a broader shared contract, name the expansion and keep it tied to the
same user-visible failure.

### Immutable JSON is one owning contract

When an internal snapshot crosses `TurnExecutionContext`, durable-frontier,
permission, persistence, or event seams, distinguish its two representations
explicitly:

- canonical in-process snapshots may use immutable `Mapping`/tuple containers;
- runtime events, persistence payloads, and wire data must validate and
  serialize as ordinary JSON objects/arrays.

Errors that mention `mappingproxy`, tuple, or “not a valid JSON value” usually
mean those representations were composed without normalization. Do not patch
each failing metadata field separately. Find the module that owns JSON
normalize/freeze/thaw semantics and make its interface accept both canonical
immutable snapshots and ordinary JSON input.

Keep one dependency-neutral implementation in `vestry.runtime.json_types`.
Runtime modules must not depend on an orchestration module merely to thaw
generic JSON. A shallow `dict(snapshot)` is not a thaw: nested tuple and
`mappingproxy` values survive. Normalize or thaw the whole object before
interpreting nested fields.

During the separate review pass, search both explicit event construction and
silent filtering. `isinstance(item, dict)` can discard a valid immutable
`Mapping` without raising, which is more dangerous than a visible validation
failure. Compare live and restored projections for semantic equality, not only
successful serialization.

## Implement, Replay, Review

Use this sequence for substantial fixes:

1. Reproduce the user-visible failure or capture the failing boundary.
2. Add a focused regression at the seam that actually failed.
3. Implement the owning-contract fix.
4. Replay a realistic runtime request using the same app/account path when
   safe and authorized; a pure backend request is acceptable when it exercises
   the same runtime and avoids desktop automation.
5. Inspect answer quality, evidence completeness, event ordering, hydration,
   and UI state—not only exit status.
6. Perform a separate code-review pass for correctness, semantic drift,
   concurrency, persistence, and regressions.
7. Close with what was and was not verified.

When the user asks for a review, review only; do not silently implement fixes.
When the user asks for a fix, do not stop after diagnosis while a safe,
in-scope implementation and validation remain.

## Proportional Testing, Not Redundant TDD

“No redundant TDD” means avoid ceremony and duplicate tests; it does not mean
shipping a changed contract without a regression seam.

- Add one test that reproduces the real failure at its owning boundary.
- Extend it only for materially different failure modes or transport paths.
- Do not add many near-identical unit tests for every helper branch.
- Prefer a targeted end-to-end contract test when all isolated unit tests pass
  but the real Chat or Electron path still fails.
- For pure visual tuning, use proportionate static checks unless state,
  accessibility, or shared geometry changed.
- Do not repeatedly run the same suite after edits that cannot affect it.

For a bug fix, explain why the chosen test seam matches the user-visible
failure. A repository-only test does not cover a defect in event construction,
projection, hydration, or rendering.

## Review Checklist

- [ ] The active runtime and data source were identified.
- [ ] The first divergent layer is supported by evidence.
- [ ] The fix owns the shared invariant rather than one symptom.
- [ ] No pre-existing dirty hunk was overwritten.
- [ ] Compatibility behavior is intentional, not accidental debt.
- [ ] Serialization happens at an external boundary, not prematurely inside
      canonical calculation or hashing.
- [ ] Async work has explicit lifecycle, timeout, cancellation, and ownership.
- [ ] Live and restored state use the same projection contract.
- [ ] The regression test crosses the seam that failed in production.
- [ ] A realistic replay checked output quality, not only test status.
- [ ] A separate review pass inspected semantic and architectural risks.
