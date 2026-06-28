# LedgerBench v0.6 — Pre-Registration-Grade Methodology Specification

**Status:** Frozen design specification (pre-registration). No runs, no scores, no superiority
claims are contained in or licensed by this document. It defines *how* a future confirmatory
run must be conducted so that any resulting claim is academically and statistically defensible.

**Version:** v0.6-spec-draft-1
**Date:** 2026-06-28
**Maintainer:** Vestry (benchmark author)
**Artifact type:** reusable benchmark + methodology (the methodology is the contribution;
any architecture-superiority result is a secondary, conditional by-product).

---

## 0. Why this document exists

LedgerBench v0.2–v0.5 produced architecture-comparison numbers that do **not** survive
academic or statistical scrutiny. An internal review identified two fatal construct-validity
problems and several statistical hygiene problems:

1. **Injected advantage.** The "architecture advantage" was hand-encoded into the context
   builders: the native arm was handed the gold answer facts (and even the exact target
   numbers), while competitor arms had the required fields deleted (`.discard(...)`). 30
   distinct injection sites were catalogued (see
   [`references/governance_datasheet_prereg.md`](references/governance_datasheet_prereg.md)
   Appendix A).
2. **Misnamed metric.** The validator was a keyword/alias substring matcher with numeric
   any-match, but was reported as "Final Ledger State Accuracy."
3. **Pseudo-replication.** Attempt-level sign tests over deterministic (`temperature=0`)
   repeats inflated p-values; effect sizes (Cohen's dz 1.1–2.6) were artifacts of simulator
   priors; ceiling effects (native 100% / 0% critical error) removed discriminative power.

v0.6 is a from-scratch methodology designed to make those failures structurally impossible.
It is **pre-registered**: the design, gold standard, and analysis plan are frozen and hashed
*before* any model is run, to prevent HARKing and p-hacking
(arXiv:2606.11217; arXiv:2311.18807).

---

## 1. Research questions

- **RQ1 (primary, conditional).** Holding the model fixed (GLM-5.2) and giving every
  architecture arm an information-access regime that is an *explicit, symmetric factor*, does
  the Vestry-native ledger runtime produce more correct **applied ledger state changes**
  (deterministic state-diff oracle) than (a) spreadsheet+MCP, (b) connector/Plaid-like, and
  (c) RAG-over-transactions architectures?
- **RQ2 (decomposition).** How much of any observed gap is attributable to the *architecture*
  factor versus the *information-access regime* factor (and their interaction)?
- **RQ3 (reliability).** Does any advantage hold at the reliability level, measured by
  `pass^k` (probability of succeeding on **all** k i.i.d. trials of a task), not just mean
  accuracy? (Metric from τ-bench, Yao et al., arXiv:2406.12045.)
- **RQ4 (cost frontier).** What is the cost-per-correct-applied-change trade-off across arms?

**Explicitly not asked in v0.6:** cross-model generality (single model — see §6.5 Limitation),
vendor-certified product superiority, market-wide claims, or real-bank-integration claims.

---

## 2. The eight locked design decisions

These were resolved with the user via a structured design-tree interview and are **frozen**.

1. **Positioning** — academic benchmark + methodology artifact; superiority is a secondary,
   conditional by-product (removes the conflict-of-interest pressure to "win").
2. **Independent variable** — **factorial**: `architecture × information_access_regime`, with
   regime ∈ {`equal_access`, `differential_access`}. See
   [`references/factorial_design.md`](references/factorial_design.md).
3. **Ground truth** — **hybrid**: deterministic state-diff oracle as the *primary* metric +
   human-calibrated rubric (with Cohen's κ) for *soft* dimensions; scoring module locked,
   version-hashed, evaluator-blind. See [`references/oracle_spec.md`](references/oracle_spec.md).
4. **Task governance** — separation of duties (author ≠ validator-author ≠ scorer) +
   pre-registered frozen holdout + mandatory null/placebo and competitor-should-win control
   tasks; path to third-party authoring. See
   [`references/task_taxonomy_and_gold_schema.md`](references/task_taxonomy_and_gold_schema.md).
5. **Model coverage** — single fixed model (GLM-5.2). Generality is a stated Limitation; the
   harness stays model-pluggable (5 Responses-interface clients already exist).
6. **Statistics** — mixed-effects logistic regression (primary) + Bayesian hierarchical
   (robustness); `temperature>0` genuine repeats; task-level inference; simulation-based power;
   `pass^k`. See [`references/statistical_analysis_plan.md`](references/statistical_analysis_plan.md).
7. **Baseline realism** — real local reference implementations for all arms + real semantic
   embeddings (Voyage) for RAG + steelmanned competitors. See
   [`references/baselines_realism.md`](references/baselines_realism.md).
8. **Deliverable (this round)** — pre-registration spec only; no runs.

---

## 3. What LedgerBench v0.6 measures

A single primary construct: **executable ledger correctness** — can a system translate a
natural-language personal-finance intent into a set of typed operations that, **when actually
applied to a frozen ledger snapshot, produce the gold expected end-state** (balances, postings,
category leaf ids, invariants), without forbidden side effects?

This mirrors the τ-bench evaluation scheme (compare DB end-state to annotated goal state;
arXiv:2406.12045) — a peer-reviewed, externally validated paradigm, not a Vestry invention.
The keyword/alias validator of v0.5 is **discarded**.

---

## 4. Pipeline of the methodology (document map)

```
METHODOLOGY_v0_6.md  (this file — master pre-registration)
└── references/
    ├── factorial_design.md              # arms × access-regime, IV operationalization
    ├── oracle_spec.md                   # snapshot→apply→diff oracle + rubric + κ + locking
    ├── task_taxonomy_and_gold_schema.md # 15 modules, gold YAML schema, governance, controls
    ├── statistical_analysis_plan.md     # SAP: GLMM + Bayesian + power + pass^k + corrections
    ├── baselines_realism.md             # real arms, Voyage embeddings, steelman protocol
    └── governance_datasheet_prereg.md   # datasheet, prereg Form A/B, 7-mode checklist, anti-contamination, Appendix A: 30 injection sites
```

---

## 5. Primary and supporting metrics (definitions frozen here; computation in oracle_spec)

**Primary**
- **Applied-State Accuracy (ASA)** — share of attempts whose applied operations reproduce the
  gold expected end-state under the locked oracle. Binary per attempt.
- **Task-Level Accuracy** — mean per-task pass rate (inference unit; see SAP).
- **pass^k** — probability all k i.i.d. trials of a task pass (reliability; τ-bench).
- **Critical-Error Rate** — share of attempts with a forbidden/unsafe applied effect
  (guardrail; e.g. emergency-reserve depletion, double-counting).

**Supporting**
- Execution Validity Rate, Schema Validity Rate.
- Soft-rubric dimensions (evidence quality, safety justification) scored by judge with reported
  Cohen's κ vs human (headline = chance-corrected, per arXiv:2606.00093).
- Cost-per-correct-applied-change (token+tool proxy, disclosed as proxy, not invoice).
- Context recall/precision (descriptive only; **must be measured from the constructed context,
  never from the answer key**).

---

## 6. Claim boundary (what a passing v0.6 run may and may not say)

### 6.1 May support (if the SAP thresholds are met)
> Under a fixed model (GLM-5.2) and an explicit, symmetric information-access factor, the
> Vestry-native ledger runtime produced more correct applied ledger state changes than the
> spreadsheet+MCP / connector / RAG reference architectures on a frozen, pre-registered,
> independently-scored task set, with the architecture-vs-access decomposition reported.

### 6.2 May NOT support
- Generality across models (single model).
- Vendor-certified product superiority (baselines are reference implementations).
- Market-wide / all-real-user-ledger claims.
- Any claim if the null/placebo control shows a spurious gap, or if competitor-should-win tasks
  do not behave as designed (these invalidate the run — see governance).

### 6.3 Required honesty artifacts in any report
- Report **must** include the null-control result, the competitor-should-win result, the
  cost frontier, `pass^k` (not just mean), and the full failure taxonomy.
- Effect sizes reported with CIs; Bayesian posterior + (where relevant) evidence for the null.
- Datasheet + pre-registration hash + deviations log.

### 6.4 Failure-mode gate
Before any result is reported, the **7-mode AI research failure checklist** (Stage 2.5/4.5,
academic-pipeline) must pass or be explicitly overridden with recorded reasoning. There is no
`--no-block` escape hatch.

### 6.5 Standing limitations (pre-declared)
- Single model → no cross-model generality.
- Synthetic demo ledger → not a real user-ledger distribution.
- Local reference baselines → not vendor products.
- Author-and-evaluate same-organization → external replication required before any
  investor-facing superiority claim; the methodology + fixtures are released to enable it.

---

## 7. Reproducibility commitments

- Frozen ledger fixture (file-exported via `LedgerFixtureStore`, not the live-DB seed path).
- Fixed seeds for task sampling, repeats, and bootstrap.
- Locked scoring module, version-hashed, separate from the runner (evaluator-blind).
- Raw per-attempt JSONL (context, model output, applied diff, oracle verdict) preserved.
- canary string embedded in the held-out split; holdout not released in plaintext
  (anti-contamination, arXiv:2605.19999).
- Pre-registration Form A (design) frozen before runs; Form B (analysis) frozen before scoring;
  both git-timestamped (optional OSF mirror).

---

## 8. Glossary

- **Arm** — an architecture treatment (vestry_native / spreadsheet_mcp / connector_api /
  rag_transactions).
- **Access regime** — the information-completeness factor level (equal_access vs
  differential_access).
- **Gold end-state** — the authored expected ledger state after applying the correct operations.
- **Oracle** — the locked, deterministic comparator of applied-state vs gold end-state.
- **Soft dimension** — a rubric-scored quality not deterministically checkable (evidence,
  safety justification), reported with Cohen's κ.
