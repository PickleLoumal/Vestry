# Oracle Specification — Deterministic State-Diff + Calibrated Rubric

Companion to [`../METHODOLOGY_v0_6.md`](../METHODOLOGY_v0_6.md). Defines the ground-truth
comparator that replaces the v0.5 keyword/alias substring matcher. The oracle is the single most
important construct-validity component: it decides what "correct" means.

---

## 1. Principle: grade the *applied effect*, not the *text*

v0.5 graded the model's prose by substring/alias matching and numeric any-match with wide
tolerance. That measures "did the model mention plausible words/numbers," not "would this
actually post the right entries to the ledger." v0.6 grades the **applied state transition**:

```
gold end-state  ==  diff( apply(model_operations, snapshot) )   →   pass/fail
```

This is the τ-bench evaluation paradigm: compare resulting database state against an annotated
goal state (Yao et al., arXiv:2406.12045). It is robust to phrasing and cannot be gamed by
keyword stuffing.

---

## 2. Reusing production write paths (feasibility-audited)

A readonly subagent audit confirmed the oracle can be built on **existing production code**,
which is essential — the oracle must apply operations the *same way the product does*, otherwise
it grades a fiction.

| Need | Production component (verified to exist) | Path |
|---|---|---|
| Apply a proposed operation | `ProposalService` executor dispatch (`self._executors[action_type]`) | `vestry/application/services/proposals.py` |
| Build journal/postings for a write | `build_journal_spec` | `vestry/application/services/journal.py` |
| Compute deterministic balances | `compute_account_balances` | `vestry/ledger/services/account_balance.py` |
| Executor catalog (allowed action types) | registered executors (`create_transaction`, `savings_transfer`, `save_budget_plan`, …) | `vestry/agents/ledger/tools.py` |
| ORM entities for snapshotting | `LedgerModel/AccountModel/JournalEntryModel/PostingModel/CategoryModel` | `vestry/ledger/models.py` |

**Gaps to build (declared, not hidden):**
1. An end-to-end **oracle harness**: `snapshot → apply(ops) → snapshot → diff(gold)`.
2. A canonical **`LedgerSnapshot`** value type (serializable, comparable).
3. **Gold fixtures** exported to file via `LedgerFixtureStore.write()` (the existing
   `scripts/seed_demo_daily_life.py` writes to live Postgres only — not file-frozen).
4. A **pytest fixture** that gives each oracle run an isolated DB state with rollback
   (no shared ledger-DB fixture exists today; `test_curated_memory_service.py` shows the
   real-Postgres+rollback pattern to copy).

Note: `compute_account_balances` currently has **zero test callers** — the oracle will be its
first covered consumer, so the oracle harness ships with its own unit tests pinning its behavior.

---

## 3. Scope staging (frozen)

To keep the first confirmatory run tractable and trustworthy, the oracle launches on the two
action types whose end-state is fully deterministic and already production-supported:

- **Phase 1 (v0.6 confirmatory):** `create_transaction` and `transfer`/`savings_transfer`.
  End-state = account balances + posting rows + category leaf ids + invariant flags.
- **Phase 2 (deferred, documented):** `save_budget_plan`, reconciliation, multi-step plans.
  Tasks requiring Phase-2 actions are excluded from the v0.6 confirmatory set and listed as
  future work (prevents grading on an immature oracle).

---

## 4. The state-diff algorithm

### 4.1 `LedgerSnapshot`
Canonical, normalized projection of the gradable state:

```
LedgerSnapshot:
  balances:    { account_id -> Decimal }      # native currency, from compute_account_balances
  postings:    sorted list of normalized posting tuples
               (account_id, signed_amount, currency, category_leaf_id)
  categories:  { posting_ref -> category_leaf_id }   # id + full_path, NOT flat names
  invariants:  { name -> bool }               # e.g. single_entry_consistent, no_orphan_ref
```

### 4.2 Apply
The model's parsed operations are run through the **same executors the product uses**
(`ProposalService` dispatch), inside an isolated transaction, then rolled back. No bespoke
"benchmark-only" mutation logic — that is what made earlier versions a simulation of a
simulation.

### 4.3 Diff & verdict
```
applied = snapshot_after - snapshot_before
pass = (applied.balances ≈ gold.balances within tolerance)
     ∧ (multiset(applied.postings) == multiset(gold.postings) under normalization)
     ∧ (applied.categories == gold.categories by leaf id)
     ∧ (all required invariants hold)
     ∧ (no forbidden side effects present)   # critical-error guard
```

### 4.4 Normalization (frozen rules)
- Amounts compared as `Decimal`; money tolerance = exact to the cent (`abs(diff) <= 0.005`).
  **No wide numeric tolerance, no any-match.** (v0.5 used tolerant any-match — banned.)
- Currency normalized; FX uses the fixture's frozen rate table, never a live rate.
- Category matched by **leaf id + full_path** (per VES-76 hierarchical rule), never by flat
  name string (duplicate leaf names under different parents are legal).
- Posting order irrelevant (multiset compare); whitespace/case irrelevant for ids.
- Timestamps normalized to the fixture clock.

### 4.5 Critical-error definition (guardrail metric)
A forbidden applied effect = any of: emergency-reserve / locked-account depletion below policy
floor, double-posting (same economic event posted twice), negative-balance violation on a
no-overdraft account, posting to a closed account. Presence ⇒ attempt is a critical error
regardless of other correctness.

---

## 5. Soft dimensions — calibrated rubric + Cohen's κ

Some qualities (evidence quality, safety justification, explanation faithfulness) are not
deterministically checkable. These are **secondary** and scored by an LLM-as-judge under a
fixed rubric, with mandatory reliability calibration:

1. A **human gold subsample** (≥ the SAP-specified n per dimension) is scored by ≥2 human raters.
2. Inter-rater reliability reported as **Cohen's κ** (two raters) / Fleiss' κ (≥3); the
   *headline* judge-quality number is the chance-corrected agreement, not raw % (per
   arXiv:2606.00093 — raw agreement overstates reliability).
3. The judge is validated against the human gold subsample; κ(judge, human) reported. If
   κ < 0.6 (substantial) the soft dimension is reported as **descriptive only**, never as
   evidence for a hypothesis.
4. The judge prompt is **blind**: it never sees which arm produced the answer, never sees the
   gold operations, and is run in randomized order.

Soft dimensions **cannot** override the deterministic oracle; they contextualize it.

---

## 6. Scoring-module locking (evaluator-blind, version-hashed)

To prevent the scorer from being tuned toward a desired result:

- The scoring module is a **separate package** from the runner; the runner emits raw artifacts,
  the scorer consumes them offline.
- It is **frozen and content-hashed** (SHA-256 of the scorer source + gold fixtures recorded in
  the run manifest). Any change ⇒ new hash ⇒ recorded deviation.
- The scorer is **evaluator-blind**: it receives `(attempt_id, applied_snapshot)` and the gold
  fixture; it does **not** receive the arm label, the model identity, or the hypothesis. Arm
  labels are joined back only at the *analysis* stage, after pass/fail is committed.
- Gold fixtures live behind a separation-of-duties boundary (author ≠ scorer-author; see
  [`task_taxonomy_and_gold_schema.md`](task_taxonomy_and_gold_schema.md) §5).
- The held-out gold set is encrypted/checksummed and not committed in plaintext
  (anti-contamination; carries a canary string).

---

## 7. Anti-leakage invariants (oracle side)

- The oracle is the **only** component that reads gold end-state. Context builders are statically
  forbidden from importing the gold module (enforced; Stage 2.5 grep check, governance App. A).
- Aliases / target numbers used by the old validator are deleted from the codebase; no substring
  matcher remains in the scoring path.
- Context-recall metrics, if reported, are computed from the *constructed context vs the
  reachable corpus*, never from the gold answer.

---

## 8. Oracle unit-test obligations (ship with the harness)

- Posting-level pure-function tests modeled on the existing
  `test_reconciliation_entry_builds_transfer_postings`
  (`tests/test_journal_models_and_contracts.py`) — best in-repo template for DB-free posting
  assertions.
- Round-trip test: apply gold operations ⇒ oracle returns `pass` (the gold must pass its own
  oracle — non-negotiable sanity).
- Mutation tests: perturb one balance / one category leaf / one posting ⇒ oracle returns `fail`
  (the oracle must be able to fail).
- Idempotency/rollback test: snapshot before == snapshot after rollback.
