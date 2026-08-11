---
name: vestry-canonical-migration-recovery
description: Diagnose and safely repair Vestry macOS desktop databases blocked by fail-closed canonical transaction migrations, including 0.2.4 errors about parent categories assigned to transactions, duplicate ledgers, ambiguous FX rows, proposals, Journals, or RAG cutovers. Use when Vestry shows VESTRY_DESKTOP_FATAL stage=migrations, canonical transaction migration refused, an 0084/0085 upgrade failure, or a user asks Codex to recover a packaged local Vestry database.
---

# Vestry canonical migration recovery

Recover the user's real packaged Vestry database without guessing financial
semantics. A successful migration is not enough: the repaired ledger must be
complete, auditable, and able to start through the installed desktop runtime.

## Required reading

Read every companion completely before acting:

- [safety-contract.md](safety-contract.md)
- [workflow.md](workflow.md)
- [preflight-catalog.md](preflight-catalog.md)
- [parent-category-repair.md](parent-category-repair.md)
- [repair-manifest.md](repair-manifest.md)
- [validation-checklist.md](validation-checklist.md)
- [evidence.md](evidence.md)

Resolve paths from the base directory supplied by the Skill tool. Also read the
matching checkout's `.agents/skills/vestry-workflow/SKILL.md` and the relevant
desktop recovery guidance when available.

## Non-negotiable gates

1. Identify the installed app version, exact data home, PostgreSQL runtime,
   Ledger/RAG revisions, and fatal log before proposing a repair.
2. Treat diagnosis as read-only. Do not start Vestry repeatedly: every failed
   attempt may create another large snapshot or leave a long RAG cutover half-run.
3. Stop all Vestry writers before any rehearsal or live repair. Never contend
   with the desktop sidecar, automations, or auto-posting.
4. Create and verify a fresh two-database Vestry snapshot before live writes.
   Preserve it after success.
5. Reproduce and repair in an isolated clone first, using the installed build's
   PostgreSQL major version and the exact migration code that will run live.
6. Never edit `alembic_version`, downgrade 0085, merge financial data, invent
   exchange rates, delete transactions, or silently omit ambiguous rows.
7. Obtain explicit user approval for every financial or classification mapping.
   A request to “fix startup” does not authorize guessed semantic changes.
8. Apply live only the exact manifest rehearsed in the clone, guarded by
   before-state assertions and one transaction. Stop on any drift.
9. Run the full migration chain again after each repaired preflight. The first
   error may conceal later blockers.
10. Verify database invariants and a real packaged-sidecar startup before
    declaring success.

## 0.2.4 known first blocker

For `parent categories are assigned to transactions; map them to leaves first`,
follow [parent-category-repair.md](parent-category-repair.md). Present the parent,
its existing leaf choices, affected transaction IDs/descriptions, and proposed
mapping. Do not default to a newly created `未分类` leaf and do not infer silently
from merchant text. Preserve parent-level budgets as parent summaries unless
the active product contract proves otherwise.

This is not a one-error repair. Before changing live data, extract and evaluate
the complete migration gate catalog, rehearse the repair, and keep running the
full Ledger/RAG migration until the clone reaches the intended head with no
remaining gate. Never repair the first visible error directly in production.

## Completion contract

Return:

- root cause and exact failing revision;
- snapshot path, digest, permissions, and verification result;
- approved repair manifest and changed row counts;
- clone and live migration revisions;
- Ledger/RAG integrity and packaged startup results;
- retained recovery points and anything not verified.
