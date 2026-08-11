# Safety contract

## Authority boundaries

The initial request authorizes read-only diagnosis. These require separate,
explicit authorization:

1. stopping a running Vestry app or sidecar;
2. creating an isolated database clone;
3. choosing category, account, amount, currency, FX, or lifecycle semantics;
4. writing the live Ledger or RAG database;
5. restoring either live database from a snapshot;
6. deleting temporary financial-data copies after verification.

Ask at the decision boundary, not at the start of harmless read-only work. Show
the exact proposed changes before requesting live-write approval.

## Protected data

- Keep financial data local. Do not upload dumps, logs, transaction lists, or
  screenshots to web services.
- Never print passwords, DSNs with credentials, tokens, encryption keys, or the
  contents of `pg_password`.
- Redact user identifiers from transferable reports. Show transaction details
  only to the owner when needed for semantic approval.
- Use a mode-`0700` temporary directory and mode-`0600` repair artifacts.
- Remove only temporary paths created by the current run, and only after the
  user approves cleanup. Retain verified live recovery snapshots.

## Prohibited shortcuts

- Do not change `alembic_version` to bypass a missing or rejected revision.
- Do not run a downgrade for the canonical transaction migration. Restore a
  verified snapshot or fix forward.
- Do not use a development Docker database as evidence for the packaged app.
- Do not delete or merge ledgers until all foreign keys plus structured JSON
  and text snapshot references have been proven absent or mapped.
- Do not mark proposals expired merely from age; use the active state-machine
  contract and preserve groups, items, revisions, and audit history.
- Do not reinterpret an original-currency number as an account-currency number.
- Do not synthesize an FX settlement amount without showing the source, rate,
  date, rounding rule, and before/after balance effect to the user.
- Do not assign transactions to leaves solely because the leaf name looks close.
- Do not hide unresolved transactions from normal projections to make startup
  succeed. If semantics cannot be proven, stop and offer a clearly labelled
  read-only recovery mode or product hotfix.
- Do not repeatedly relaunch Electron during a long, non-resumable RAG cutover.

## Fail-closed conditions

Stop live work when:

- the snapshot cannot be verified or both databases are not present;
- installed app code and repair/migration code do not match;
- the app or any writer cannot be proven stopped;
- clone findings differ from live pre-write assertions;
- a financial mapping lacks evidence or user approval;
- the repair would require deleting history, weakening an integrity constraint,
  or inventing a value;
- RAG is already in an inconsistent partial-cutover state and no verified clean
  restore point exists.
