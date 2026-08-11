# Validation checklist

## Before rehearsal

- [ ] Installed version and matching source/runtime identified.
- [ ] Real production data home identified from evidence.
- [ ] Vestry writers are stopped.
- [ ] Ledger and RAG revisions recorded.
- [ ] Fresh two-database snapshot created and fully verified.
- [ ] Snapshot digest and permissions recorded.

## Isolated clone

- [ ] Original fatal error reproduced.
- [ ] Gate extractor run against the exact matching migration source.
- [ ] Every extracted refusal and rollback gate appears in the coverage table.
- [ ] All migration preflights inventoried, not only the first failure.
- [ ] Repair manifest contains exact IDs, counts, before values, and references.
- [ ] Every semantic mapping has explicit user approval.
- [ ] Repair transaction aborts on count/value drift.
- [ ] Full Ledger migration reaches the intended head.
- [ ] Required RAG prepare/finalize reports completed.
- [ ] No parent category remains directly assigned to a transaction.
- [ ] No transaction silently disappears from the canonical projection.
- [ ] Transaction count and stable IDs reconcile before/after.
- [ ] Amount, currency, account, date, Journal lineage, and source identity
      reconcile except for approved changes.
- [ ] Journal/Postings are balanced under the active integrity service.
- [ ] FX contexts reconcile original and settlement legs.
- [ ] Proposal, subscription, installment, budget, source, and automation
      references remain valid.
- [ ] Packaged sidecar emits ready and Ledger/RAG health is good.
- [ ] A fresh clone run from the original snapshot applies the complete repair
      set once and passes without iterative manual patching.

## Live execution

- [ ] User approved the exact manifest/digest.
- [ ] Writers were rechecked as stopped.
- [ ] Immediate pre-write snapshot created and verified.
- [ ] Live before-state exactly matches the rehearsed assertions.
- [ ] Exact rehearsed repair applied atomically.
- [ ] Migration/cutover reaches intended revisions.
- [ ] All clone reconciliation checks pass on live data.
- [ ] Post-repair snapshot created and verified.
- [ ] Maintenance database stopped before launching the app.
- [ ] Real installed Vestry starts and health reports the expected build.
- [ ] Core user views can read accounts and transactions without 500 errors.
- [ ] No unexpected long-running or `idle in transaction` sessions remain.

## Closeout

- [ ] Pre- and post-repair recovery points retained.
- [ ] Temporary clone cleanup was explicitly approved.
- [ ] Report excludes credentials and unnecessary private data.
- [ ] Any unverified surface is named explicitly.
