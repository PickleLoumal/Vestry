# Complete migration-gate audit

The screenshot or backend exception reports only the first gate reached. Audit
the exact migration source and the user's database across every family below
before requesting live-write approval. Later versions may add gates; the source
extractor is authoritative for the version, while this catalog supplies the
semantic review structure.

## 1. Schema and topology

- partial or mismatched Automation/RAG schemas;
- multiple ledgers for one owner;
- pending proposal owners without exactly one canonical ledger;
- cross-ledger or cross-type category parent links;
- missing tables, extensions, roles, grants, RLS, views, or constraints required
  by the new projection.

Do not merge ledgers. Inventory business rows, currencies, direct FKs, JSON/text
snapshots, and actor ownership. Only a proven empty, unreferenced duplicate can
be proposed for deletion, and it still requires approval.

## 2. Currency, accounts, and ambiguous legacy transactions

- non-canonical ISO currency codes;
- journal-less rows with missing/wrong-ledger accounts;
- account/transaction currency mismatches;
- ambiguous expense, income, or transfer topology;
- missing settlement legs or unprovable FX context.

Preserve original currency and amount. Any settlement reconstruction requires
the exact rate source, date, rounding, Journal/Postings, FX context, and balance
impact in the manifest.

## 3. Journal lineage and lifecycle

- current roots pointing to missing, cross-ledger, non-posted, or non-terminal
  Journals;
- lifecycle audit metadata gaps;
- branches, cycles, cross-ledger revision links, or multiple posted revisions;
- orphan roots/chains without durable delete evidence;
- duplicate or conflicting stable transaction UUID claims;
- revisions unowned, unclassified, or claimed by multiple roots.

Never sever or invent lineage to pass a gate. Reconstruct only from durable
audit/source evidence and validate the entire chain.

## 4. Category and business classification

- parent categories directly assigned to transactions;
- invalid ledger/type ownership;
- retired business tags;
- tag budgets or other non-canonical classification policies;
- conflicts between Journal, transaction projection, related subscription,
  installment, budget, or proposal snapshots.

Use [parent-category-repair.md](parent-category-repair.md) for the 0.2.4 first
blocker. Classification changes require user-approved ID/path mappings.

## 5. Source identity

- manual roots carrying conflicting source identity;
- provider/entity projection conflicts;
- provider/account occurrence collisions;
- too many or invalid canonical source identities;
- source identity ledger ownership or RLS/grant failures.

Preserve durable external identity and refund/update relationships. Do not keep
retired user tags merely because they once encoded source metadata; migrate only
to a proven canonical identity contract.

## 6. Proposal state

- pending canonical or legacy proposals without one exact ledger;
- inconsistent group, item, current-revision, or historical-revision states;
- approval snapshots that cannot map losslessly across Ledger and RAG.

Use the active proposal state machine. Expiry must preserve the full audit
record and must never execute a proposal.

## 7. Automation migration

- in-flight runs carrying retired tools;
- config, grant, snapshot, or instruction references that are ambiguous;
- conflicting legacy/canonical capabilities;
- partial Automation schema or missing cross-database objects.

Do not string-replace ambiguous instructions. Require a provable typed mapping
or stop for a product hotfix.

## 8. Post-migration verification gates

- Postings with invalid ledger/account/category/currency ownership;
- invalid FX-to-Journal ownership;
- roots disagreeing with current Journal owner;
- constraint, index, trigger, view, security-invoker, grant, or RLS mismatches;
- counts, source identities, tag removal, or projection semantics that fail the
  migration's own rollback checks.

These are as important as preflight gates. A migration that reaches the upgrade
body and rolls back is not a partially successful repair.

## 9. Cross-database RAG and startup gates

- RAG prepare/finalize status and manifest fingerprint drift;
- legacy proposal/approval or Automation references in persisted chat state;
- partial or non-resumable chat hard-cut state;
- packaged health-ready timeout during a large deterministic RAG projection;
- connection-pool exhaustion or startup background tasks after migration.

Keep Ledger repair, RAG cutover, and later runtime failures as separate stages
with separate evidence and rollback points.

## Required coverage table

```text
Gate source line | Exact message | Family | Read-only predicate run |
Result | Affected count/IDs | Proposed repair | Approval | Clone outcome
```

Every extracted gate must appear in this table. A gate can be marked not
applicable only with source/schema evidence. The complete repair is ready for
live execution only after a fresh clone from the original verified snapshot
passes the whole table, reaches database head, and starts the packaged sidecar.
