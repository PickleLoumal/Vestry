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

## Quantity formula

A Quantity formula combines exact evidence values while preserving each input's
dimension, unit, and currency identity. Its producer must reject incompatible
arithmetic before publishing calculation evidence. A rejected formula is local
to that derived claim; it does not invalidate other evidence or results in the
same Attributed tool run.

## Duplicate review group

A Duplicate review group is a unique connected set of ledger transactions that
may represent the same economic event. Pair matches are internal evidence;
review groups are the public analysis result.
