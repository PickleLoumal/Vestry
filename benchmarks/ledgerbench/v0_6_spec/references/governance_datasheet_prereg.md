# Governance, Datasheet, Pre-Registration & Integrity Gates

Companion to [`../METHODOLOGY_v0_6.md`](../METHODOLOGY_v0_6.md). Bundles the non-statistical
integrity machinery: dataset documentation, pre-registration forms, AI-usage disclosure,
contamination resistance, the AI-research failure-mode gate, and **Appendix A: the 30 catalogued
injection sites** that v0.6 must structurally close.

---

## 1. Datasheet for Datasets (Gebru et al., arXiv:1803.09010)

To be completed and frozen with the fixtures:

- **Motivation** — why LedgerBench exists; who funded/authored it; the conflict-of-interest note
  (author == benchmark beneficiary → mitigated by separation of duties + controls + external-
  replication invitation).
- **Composition** — # tasks per module, difficulty distribution, control-role distribution,
  synthetic-vs-real provenance (synthetic demo ledger), currencies, fixtures.
- **Collection process** — how the demo ledger was generated (`scripts/seed_demo_daily_life.py`
  semantics), how tasks/gold were authored, by whom (role tags).
- **Preprocessing/normalization** — snapshot normalization, FX rate table, category-id mapping.
- **Uses** — what this dataset may/may not support (mirror claim boundary §6); known misuse =
  citing dev results as confirmatory, or omitting controls.
- **Distribution** — dev split released; holdout encrypted + canary; license.
- **Maintenance** — versioning, hash registry, deviation log ownership.

---

## 2. Pre-registration protocol

Two-form freeze (git-timestamped; optional OSF mirror), addressing HARKing/p-hacking
(arXiv:2606.11217, arXiv:2311.18807):

- **Form A — Design (freeze before any model run):** RQs, hypotheses + directions, arms,
  regimes, taxonomy, difficulty assignment, dev/holdout split + hashes, `temperature`, `k`,
  sample sizes from the power sim, oracle version hash, scorer version hash.
- **Form B — Analysis (freeze before scoring):** the exact GLMM + Bayesian model, priors,
  contrast family, Holm correction, ROPE/BF thresholds, decision rule (SAP §8), software/tool
  versions.

Deviations after freeze → **deviations table** (timestamp + reason), reported with results.

---

## 3. AI-usage disclosure & conflict of interest

- Disclose that the model under test (GLM-5.2) and any LLM-as-judge are AI; disclose any AI use
  in task/gold authoring and the human verification applied to it.
- Conflict of interest stated plainly: Vestry authors the benchmark and benefits from a native
  win. Mitigations: separation of duties (§5 tasks doc), null + competitor-should-win controls,
  evaluator-blind locked scorer, pre-registration, released methodology+fixtures for external
  replication. **No investor-facing superiority claim without independent replication.**

---

## 4. Contamination resistance (arXiv:2605.19999)

- Holdout never committed in plaintext; encrypted + checksummed.
- **Canary string** embedded in holdout artifacts; a future training-data audit can grep for it.
- Perturbation audit: holdout tasks are paraphrase/number-perturbed variants tracked so that
  memorized-surface performance can be distinguished from genuine grounding.
- Distractor facts in every fixture defeat substring/recall shortcuts.
- Single-model scope ⇒ no implicit train/test leakage across a model zoo.

---

## 5. Data & code availability (reproducibility package)

- Frozen fixtures (file-exported), dev split, locked oracle + scorer (hashed), runner, SAP
  scripts incl. power simulation + seeds, raw per-attempt JSONL schema, Form A/B, deviations log,
  datasheet. Holdout gold released only post-publication or to verified replicators.

---

## 6. AI-research failure-mode gate (7 modes) — BLOCKING

Run at Stage 2.5 (design) and Stage 4.5 (post-results). Each mode is PASS/FAIL/N-A with evidence;
any FAIL blocks reporting. There is no silent override.

| # | Failure mode | What it looks like here | v0.6 guard |
|---|---|---|---|
| 1 | **Methodology fabrication** | Inventing a metric ("Final Ledger State Accuracy") that is actually substring matching | Oracle = real apply→diff via production executors; substring validator deleted |
| 2 | **Rigged baseline / injected advantage** | Gold facts to native, field deletion for competitors | Factorial access factor; symmetry audit; Appendix A closure; no gold import in builders |
| 3 | **Bug-as-insight** | A harness bug (fake hash embeddings) misread as "RAG is weak" | Real Voyage embeddings; reachability logged; oracle self-tests (round-trip/mutation) |
| 4 | **Pseudo-replication / stats inflation** | Sign tests over deterministic repeats, p≈1e-15 | GLMM with `(1|task)`, `temp>0` genuine repeats, Holm, power sim |
| 5 | **HARKing / p-hacking** | Choosing hypotheses/analyses after seeing results | Pre-registration Form A/B + deviations log |
| 6 | **Ceiling/floor non-discrimination** | All arms 100% → "no advantage" or trivial tasks | Difficulty spread ≥30% hard, distractors, dev pilot ceiling check |
| 7 | **Construct under-specification / leakage** | Context-recall computed from answer key; soft scores uncalibrated | Recall from reachable corpus only; Cohen's κ calibration; evaluator-blind scorer |

---

## 7. Run-invalidation triggers (hard stops)

The run is **invalid** (results unreportable as confirmatory) if any occur:
- `null_placebo` shows a native advantage (residual leakage).
- `competitor_should_win` does not behave as designed (rigged harness).
- Any context builder is found importing gold/answer artifacts.
- Oracle fails its own round-trip self-test on the gold.
- A Form A/B element was changed without a logged deviation.

---

## Appendix A — The 30 catalogued injection sites (must be closed)

From the readonly audit of `live_ai_v0_5_benchmark.py`, `demo_architecture_benchmark.py`,
`academic_v0_4_simulation.py`, and `live_ai_real_infra_benchmark.py`. Grouped by mechanism; each
must be demonstrably absent in v0.6 (verified in the Stage 2.5 self-check log,
[`../INTEGRITY_SELFCHECK_v0_6.md`](../INTEGRITY_SELFCHECK_v0_6.md)).

**Group I — Gold-fact injection into the native arm (context builders)**
1. `_native` injects `task_scoped_facts` from `_case_facts(arm="vestry_native")`.
2. `_native` injects `authority_facts` via `_authority_slice(task)`.
3. `_native` injects `account_roles` pre-resolved for the task.
4. `_native` injects `ledger_metrics` scoped to the task answer.
5. `_native` returns `required_fact_groups` as fully satisfied by construction.
6. `_case_facts` keyed to the task's required groups (answer-shaped fact pack).
7. Native `tool_trace` synthesized to imply successful gold retrieval.

**Group II — Asymmetric field deletion for competitor arms**
8. `_connector` `.discard("manual_assets")` (and similar) only for connector.
9. `_spreadsheet` fact-set trimmed relative to native.
10. `_rag` corpus/fact-set narrowed vs native.
11. Per-arm `facts` set differences applied by author, not by real transport.
12. Required-group satisfaction computed differently per arm.
13. Connector schema blanked of fields the task needs.
14. Spreadsheet exposed as read-only/trimmed vs a real power-user surface.

**Group III — Hardcoded superiority priors (simulation)**
15. `BASE_SCORES` hardcoded with native > competitors (`academic_v0_4_simulation.py`).
16. `ARM_CAPABILITIES` encoding native advantage multipliers.
17. Per-arm capability deltas set to predetermine ranking.
18. Simulated critical-error rates set to 0 for native.
19. Priors chosen to yield large Cohen's dz.
20. Sensitivity grid centered on native-favoring assumptions.

**Group IV — Validator leakage & weak matching**
21. `validate_live_proposal` uses `_fact_aliases(group)` substring matching.
22. Aliases include task-specific literal answer strings (validator-blind leak).
23. Numeric "any-match" over all numbers in the text.
24. Wide numeric tolerance permitting near-misses to pass.
25. Fact "hit" counted on prose mention, not applied state.
26. Pass derived from `flat_text` keyword presence.
27. Parse-error handling that credits partial keyword hits.

**Group V — Replication & embedding fakes**
28. `HashEmbeddingFunction` (deterministic hash) standing in for real RAG embeddings.
29. Attempt-level deterministic repeats (`temperature=0`) treated as independent trials.
30. Single shared fixture with no distractors → ceiling/any-match shortcuts.

**Closure mapping (where each group is structurally eliminated):**
- I, II → [`factorial_design.md`](factorial_design.md) (access factor, fairness rules),
  [`baselines_realism.md`](baselines_realism.md) §4 symmetry audit, oracle §7 no-gold-import.
- III → simulation deleted from the claim path; v0.6 is live-run only for confirmatory claims.
- IV → [`oracle_spec.md`](oracle_spec.md) (apply→diff, exact tolerance, substring validator
  removed).
- V → [`baselines_realism.md`](baselines_realism.md) §3.4 (Voyage), SAP §2/§5 (genuine repeats,
  GLMM, `pass^k`), tasks §3 (distractors, difficulty).
