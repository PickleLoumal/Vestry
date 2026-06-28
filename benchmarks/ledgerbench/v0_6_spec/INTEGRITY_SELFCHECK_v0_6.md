# Stage 2.5 — Integrity Self-Check (LedgerBench v0.6 Spec)

Per `academic-pipeline` Stage 2.5, the written artifact is audited for academic integrity before
proceeding. This check covers **the specification itself** (not run results — there are none).
Scope: does the v0.6 spec structurally close the v0.x failures, is it internally consistent, and
is it construct-valid by design?

Audit date: 2026-06-28 · Auditor: pipeline self-check · Verdict: **PASS with declared open items**

---

## 1. 30-injection-point closure verification

Each catalogued site (governance Appendix A) checked against the spec section that eliminates it.
Status: `CLOSED` (design makes it impossible) · `CLOSED*` (closed but depends on an
implementation invariant that must be enforced + tested at build time).

| # | Site (mechanism) | Closed by | Status |
|---|---|---|---|
| 1 | native `task_scoped_facts` gold inject | builders forbidden to import gold; factorial parity | CLOSED* |
| 2 | native `authority_facts` inject | same | CLOSED* |
| 3 | native `account_roles` pre-resolved | reachable via real tool, not pre-injected | CLOSED* |
| 4 | native `ledger_metrics` answer-scoped | computed by real tool from fixture | CLOSED* |
| 5 | native required-groups satisfied by construction | reachability measured, not asserted | CLOSED* |
| 6 | `_case_facts` answer-shaped pack | deleted; no fact pack concept | CLOSED |
| 7 | synthetic native `tool_trace` | real tool calls logged, not fabricated | CLOSED* |
| 8 | connector `.discard(manual_assets)` | symmetry audit bans per-arm deletion | CLOSED |
| 9 | spreadsheet trimmed vs native | symmetry audit | CLOSED |
| 10 | rag corpus narrowed vs native | symmetry audit; same corpus | CLOSED |
| 11 | per-arm author fact diffs | friction must come from real transport | CLOSED |
| 12 | per-arm required-group satisfaction | uniform reachability logging | CLOSED |
| 13 | connector schema blanked | authentic schema; limits documented not engineered | CLOSED* |
| 14 | spreadsheet crippled read-only | steelman spec §3.2 | CLOSED* |
| 15 | `BASE_SCORES` hardcoded | simulation removed from claim path | CLOSED |
| 16 | `ARM_CAPABILITIES` advantage | same | CLOSED |
| 17 | per-arm capability deltas | same | CLOSED |
| 18 | native critical-error=0 prior | live oracle measures it | CLOSED |
| 19 | priors tuned for large dz | effect sizes from real GLMM only | CLOSED |
| 20 | native-favoring sensitivity grid | n/a (no sim claim) | CLOSED |
| 21 | alias substring matching | oracle apply→diff; validator deleted | CLOSED |
| 22 | aliases contain answer literals | substring path removed | CLOSED |
| 23 | numeric any-match | exact-cent Decimal compare | CLOSED |
| 24 | wide numeric tolerance | tolerance = 0.005 | CLOSED |
| 25 | fact-hit on prose mention | grade applied state only | CLOSED |
| 26 | pass from `flat_text` keywords | removed | CLOSED |
| 27 | parse-error partial credit | binary oracle, no keyword credit | CLOSED |
| 28 | `HashEmbeddingFunction` fake RAG | Voyage real embeddings mandated | CLOSED* |
| 29 | deterministic repeats as independent | `temp>0` genuine repeats + `(1|task)` GLMM | CLOSED |
| 30 | single fixture / no distractors | distractors mandatory; difficulty spread | CLOSED* |

**Result:** 30/30 addressed in design. 11 are `CLOSED*` — they require an implementation-time
invariant + test (no gold import, real tool traces, Voyage configured, distractors seeded). These
are tracked as build obligations in §4 and gated by the symmetry audit (baselines §4) and oracle
self-tests (oracle §8).

---

## 2. 7-mode failure-checklist (design-stage pass)

| Mode | Design-stage verdict | Evidence |
|---|---|---|
| 1 Methodology fabrication | PASS | metric = real apply→diff via production executors (oracle §2–4) |
| 2 Rigged baseline | PASS (with build gate) | factorial access factor + symmetry audit + Appendix A closure |
| 3 Bug-as-insight | PASS | Voyage embeddings, reachability logging, oracle round-trip/mutation self-tests |
| 4 Pseudo-replication | PASS | GLMM `(1|task)`, `temp>0`, Holm, power sim (SAP §2,§4,§6) |
| 5 HARKing/p-hacking | PASS | Pre-registration Form A/B + deviations log (governance §2) |
| 6 Ceiling non-discrimination | PASS | ≥30% hard, distractors, dev ceiling pilot (tasks §3) |
| 7 Construct under-spec/leakage | PASS | recall from corpus not answer; Cohen's κ; evaluator-blind scorer |

No FAIL. Mode 2 and 3 carry build-time gates (not design gaps).

---

## 3. Internal consistency & construct-validity review

- **Cross-references resolve.** All 6 reference docs are linked from the master; the master's 8
  decisions each map to a section. Claim boundary §6 ↔ controls (tasks §4) ↔ decision rule
  (SAP §8) ↔ invalidation triggers (governance §7) are mutually consistent.
- **Single primary construct.** "Executable ledger correctness" is defined once (methodology §3)
  and operationalized once (oracle §4); no competing definitions.
- **IV decomposition is coherent.** Factorial design (factorial §4) ↔ GLMM terms (SAP §2) ↔
  hypotheses (factorial §5) line up one-to-one, including the two control sets.
- **Falsifiability present.** The design can fail to support H1 and can be invalidated (null /
  competitor controls). A spec that could only confirm the moat would itself be a mode-2 failure;
  this one cannot.
- **Conflict of interest handled, not hidden.** Author==beneficiary is stated; mitigations are
  structural (separation of duties, evaluator-blind scorer, controls, prereg) plus the explicit
  "no investor claim without external replication."

---

## 4. Declared open items (honest gaps — not closed by a spec alone)

1. **Build obligations for the 11 `CLOSED*` sites** — enforced only when code lands:
   no-gold-import static check, real tool-trace logging, Voyage configured, distractor seeding,
   authentic-friction implementation.
2. **Oracle Phase-1 only.** Budget/reconciliation/multi-step (modules 11–15) are deferred; v0.6
   confirmatory claims are bounded to `create_transaction` + `transfer`.
3. **Single organization.** Separation of duties is intra-org named roles, not third-party. True
   independence requires external authoring (schema is ready; not yet exercised).
4. **Single model.** No cross-model generality; pre-declared limitation.
5. **Synthetic ledger.** Not a real user-ledger distribution.

These are disclosed in the methodology's standing limitations (§6.5) and the datasheet — they
limit the claim, they do not invalidate the methodology.

---

## 5. Verdict

The v0.6 specification **passes** the Stage 2.5 integrity self-check: it closes all 30 catalogued
injection sites in design, passes the 7-mode checklist with no FAIL, is internally consistent and
falsifiable, and discloses its remaining limitations honestly. The 11 `CLOSED*` items and the 5
open items are tracked, not papered over.

**Gate:** This is a MANDATORY checkpoint. Per `academic-pipeline`, the next stages (build the
oracle/harness, pre-register Form A, pilot, confirmatory run, Stage 4.5 post-results integrity
check) require explicit user go-ahead and are **out of scope** for this deliverable (decision 8:
spec only, no runs).
