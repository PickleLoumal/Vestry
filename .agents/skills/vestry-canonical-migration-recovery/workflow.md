# Recovery workflow

## Phase 1 — Identify the real runtime

1. Record the installed Vestry version from the app bundle/build metadata and
   confirm it with the fatal dialog or backend log.
2. Resolve the data home from the installed desktop source/configuration. On
   current macOS production builds it is normally under
   `~/Library/Application Support/Vestry`, but never rely on that guess alone.
3. Read `~/Library/Logs/@vestry/desktop/vestry-backend.log` (or the path resolved
   by the installed app) and capture the complete migration exception.
4. Identify the embedded PostgreSQL process, port, binary/version, and the
   `vestry_ledger` and `vestry_rag` databases without printing credentials.
5. Read both revision tables and any RAG data-migration status tables.

Do not treat a screenshot alone as sufficient evidence. For 0.2.4, the dialog
`parent categories are assigned to transactions` identifies the first rejected
preflight, not necessarily the only repair needed.

## Phase 2 — Read the exact contracts

From source matching the installed or forward-fix build, read:

- the failing Alembic revision and every fail-closed preflight;
- its `down_revision`, upgrade order, and downgrade behavior;
- the desktop backup/restore implementation;
- the sidecar migration orchestration and rollback behavior;
- the RAG prepare/finalize or hard-cut implementation when revisions cross
  databases;
- domain write services for any Journal, FX, proposal, category, subscription,
  installment, budget, source-identity, or automation row being repaired.

Historical recovery notes are leads, not authority. Schema and runtime code on
the user's machine decide the repair.

## Phase 3 — Read-only inventory

Run the migration's own predicate as read-only SQL and inventory every affected
object. Continue through the remaining preflight predicates manually so the
repair plan is not limited to the first raised exception.

First run the read-only extractor from this skill against the exact migration:

```bash
python3 <skill-base>/scripts/list_migration_gates.py \
  <matching-checkout>/alembic/versions/20260807_0085_canonical_transaction_aggregate.py
```

Use its output as a coverage index, then read the SQL around every returned
line. The extractor finds gates; it does not decide whether a database passes.
Follow [preflight-catalog.md](preflight-catalog.md) and record `pass`, `finding`,
or `not present in this version` for every gate family.

For each finding record:

- stable IDs and owner/ledger boundary;
- row counts and before values;
- all foreign-key references;
- relevant JSON/text snapshot references;
- whether the change is structural, lifecycle, classification, or financial;
- evidence that makes the proposed target deterministic;
- unresolved choices requiring the user.

Never expose unrelated transaction descriptions in the report.

## Phase 4 — Verified recovery point

With writers stopped, create a fresh snapshot through the version-compatible
Vestry backup implementation. It must contain both `vestry_ledger` and
`vestry_rag` plus the portable files expected by that version.

Verify:

- safe archive paths and the manifest schema;
- every manifest SHA-256;
- both database dumps are present;
- `pg_restore --list` succeeds with the matching PostgreSQL runtime;
- file ownership/permissions and a separately calculated archive SHA-256.

Record the snapshot path and digest in the repair manifest. Never prune this
snapshot as part of the repair.

## Phase 5 — Isolated rehearsal

1. Create a private temporary data root.
2. Start a separate PostgreSQL instance using the installed build's major
   version and non-live port/socket.
3. Restore both databases. Create only dump-required roles/extension support in
   the clone; do not weaken the live database.
4. Reproduce the original migration failure.
5. Draft repair SQL or service calls with exact before-state assertions, exact
   row-count assertions, and a single transaction.
6. Apply only deterministic structural repairs. For semantic mappings, first
   complete [repair-manifest.md](repair-manifest.md) and obtain user approval.
7. Run the required cross-database order. For the 0085 contract in the matching
   source this is normally: writers quiesced → RAG `prepare` → Ledger Alembic
   upgrade → RAG `finalize` → RAG `status=completed`. Read the actual code before
   executing; do not assume the order survived later versions.
8. Continue through database head. If the next preflight fails, return to the
   inventory and approval phases.

Do not write live data until one clean clone run starts from the verified
pre-repair snapshot, applies the complete approved repair set, reaches the
intended Ledger and RAG heads, passes integrity checks, and starts the packaged
sidecar. Incrementally patching the live database one fatal dialog at a time is
not an accepted workflow.

## Phase 6 — Rehearsal validation

Run [validation-checklist.md](validation-checklist.md). In addition, start the
matching packaged sidecar against the clone with GUI, automations, auto-posting,
and external writes disabled. Require its ready signal and healthy Ledger/RAG
checks. Shut it down cleanly afterward.

If the installed build performs a large chat hard-cut before health-ready,
measure it in the clone. Do not assume Electron's health timeout is enough.

## Phase 7 — Live approval and execution

Present the full manifest, including before/after financial meaning and every
transaction-to-category mapping. Ask the user to approve that exact manifest.

After approval:

1. prove Vestry and every writer are stopped;
2. create and verify another immediate pre-write snapshot;
3. re-run all before-state assertions against live data;
4. abort if IDs, counts, revisions, or values differ from the rehearsal;
5. apply the exact rehearsed repair atomically;
6. execute the exact migration/cutover sequence;
7. run live validation before restarting the app;
8. create a post-repair snapshot;
9. close the maintenance PostgreSQL runtime;
10. launch the real installed app and verify its dynamic health endpoint.

## Phase 8 — Startup-only follow-ups

Separate a new startup failure from the completed Ledger repair.

- If a native RAG hard-cut exceeds Electron's health timeout, do not reimplement
  its projection. Use the installed build's native migration in a process not
  subject to the GUI timeout.
- If Electron killed a non-resumable cutover and left partial state, stop. With
  explicit approval, restore only the affected database from the verified
  post-Ledger/pre-start snapshot, then run the native cutover once to completion.
- If endpoints later return 500, inspect connection ownership and
  `idle in transaction` sessions. Do not blame or rerun 0085 without evidence.

## Phase 9 — Closeout

Provide the completion contract from `SKILL.md`. Keep the verified pre- and
post-repair snapshots. Clean only the exact isolated clone after user approval.
