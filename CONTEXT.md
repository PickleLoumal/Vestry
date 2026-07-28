# Vestry domain context

## Financial analysis scope

A Financial analysis scope is the immutable set of assumptions shared by every
ledger query in one analysis: calendar window, actor time zone, reporting
currency, category view, and exclusion policy. Results from different scopes
must not be combined. The scope fingerprint is the stable machine identifier
used to enforce that invariant.

## Category view

A Category view declares the aggregation grain of category analysis:

- `root` rolls every leaf into its top-level category.
- `leaf` groups by the selected ledger category ID.
- `full_path` groups by the complete hierarchy path.

Category filtering and Category view are separate concepts. Filtering selects
transactions; Category view controls how selected transactions are grouped.

## Financial metric availability

A derived financial metric is either `available`, with its numeric value and
calculation inputs, or `unavailable`, with a reason. Missing calculation context
must never be encoded as a numeric zero or a large sentinel value.

## Attributed tool run

An Attributed tool run owns tool calls, evidence aliases, formula derivations,
and result projections for one actor-scoped analysis. Chat and the local tool
playground are adapters over the same run semantics.

## Generation-time proof

A Generation-time proof is the private, immutable `ToolResultSnapshot` bound to
the exact Attributed tool run and tool call that produced canonical evidence.
An answer may cite evidence from an earlier run in the same actor-owned session;
verification therefore resolves proofs from each evidence item's stable origin
identity, never from the answer's current interaction ID. Proof resolution is
limited to the exact origin-run/call closure referenced by the answer graph.

## Cross-turn evidence

Cross-turn evidence is canonical evidence reused by a later answer without
changing its evidence ID, source revision, source spans, confidence, formula
dependencies, or Generation-time proof identity. A later Attributed tool run
may expose a synthesis alias for that same evidence, but the alias is only a
model-facing handle and does not create a new evidence record or proof.

## Quantity formula

A Quantity formula combines exact evidence values while preserving each input's
dimension, unit, and currency identity. Its producer must reject incompatible
arithmetic before publishing calculation evidence. A rejected formula is local
to that derived claim; it does not invalidate other evidence or results in the
same Attributed tool run.

## Deterministic quantity binding

Deterministic quantity binding is the finalization step that converts a
provider-written visible quantity into a current-run evidence value marker.
Binding requires canonical quantity identity, an explicit matching unit, and
one unique evidence candidate. Evidence carrying an entity, category, or
account scope additionally requires that exact scope for its first binding.
Later copies may reuse an established binding unless they name a conflicting
known scope. Ambiguous, mismatched, or untyped values remain visible but
unbound with an explicit claim-local verification flag. Compilation,
verification, and evidence-graph defects never retract a non-blank answer:
affected claims are delivered as unverifiable or unsupported with zero
confidence, and a system-wide verifier outage is surfaced as an explicit
verification flag. Only the absence of answer text or a failure before an
answer draft exists prevents answer publication.

## Payment obligation

A Payment obligation is the canonical read-only projection of one amount that
is due or overdue. Its source remains a subscription, installment, or finalized
credit-card statement; the projection does not become a new source of truth.
Every obligation carries a stable source identity, occurrence identity, due
date, account identity, exact currency quantity, and a source-specific detail
snapshot. A future obligation has no transaction ID until it is posted.

## Obligation query scope

An Obligation query scope is the immutable identity of one upcoming-payments
read: ledger/entity identity, actor time zone, as-of date, horizon start/end,
overdue policy, and source filters. Its scope fingerprint travels with every
obligation and summary so results from different ledgers or windows cannot be
combined or verified against each other. Ordering is deterministic by due date
and stable obligation identity. Projection failures are explicit `partial` or
`unavailable` states and never silently become complete numeric totals.

## Duplicate review group

A Duplicate review group is a unique connected set of ledger transactions that
may represent the same economic event. Pair matches are internal evidence;
review groups are the public analysis result.

## Dream profile evaluation

A Dream profile evaluation is the durable result of one profile consolidation
attempt. It records the exact current-fact snapshot, evaluated claims,
conflicts, stale claims, evidence references, automation provenance, and the
decision to either create a candidate update or make no change. A no-change
evaluation is an auditable outcome but never creates a Dream profile revision.
Only a committed update evaluation may create a revision.
