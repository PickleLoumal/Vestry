# Evidence map

Read these anchors from the checkout or packaged source matching the affected
build. Paths may move; search by revision/function name when necessary.

## Canonical Ledger migration

- `alembic/versions/20260807_0085_canonical_transaction_aggregate.py`
  - fail-closed preflight predicates;
  - parent-category leaf requirement;
  - Journal/FX/source-identity invariants;
  - verification and non-downgrade contract.
- The immediate predecessor and successor revisions, including their
  `revision` and `down_revision` declarations.

Do not copy a predicate from memory. Read the affected version's exact SQL.

## Desktop backup and startup

- `vestry/desktop/backups.py`
  - two-database snapshot creation;
  - safe extraction, manifest hashes, `pg_restore --list`, restore behavior;
  - snapshot retention.
- `vestry/desktop/serve.py`
  - data-home/runtime resolution;
  - environment export;
  - backup-before-migration;
  - migration rollback and ready sequencing.
- `desktop/src/main.ts` and packaged Electron configuration
  - log path, sidecar lifecycle, health timeout, and dynamic port behavior.

## Cross-database and long RAG migrations

- `scripts/migrate_rag_legacy_state.py`
- `vestry/infrastructure/rag/rag_legacy_state_cutover.py`
- `vestry/infrastructure/rag/chat_hardcut_migration.py`
- their targeted tests.

Confirm whether the affected version runs these automatically or requires an
operator phase. Keep writers stopped across any prepare → Ledger → finalize
sequence.

## Domain semantics

Read the active services/repositories that normally write:

- transactions, Journal revisions, Postings, and FX contexts;
- hierarchical categories and category budgets;
- proposals and lifecycle transitions;
- subscriptions/installments and auto-post source identities;
- ledger integrity reports.

Prefer those contracts over ad hoc SQL. If direct SQL is necessary for a
pre-migration state the current service cannot represent, reproduce the service
invariants explicitly and validate every downstream projection.

## Historical incident boundary

The previous 0.2.3 recovery established useful hypotheses—duplicate empty
ledger, stale proposals, ambiguous FX rows, parent-category assignments, and a
large RAG hard-cut—but none is presumed on another user's 0.2.4 database. The
0.2.4 screenshot proves only the parent-category preflight currently fails.
