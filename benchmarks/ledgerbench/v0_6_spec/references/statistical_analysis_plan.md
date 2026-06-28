# Statistical Analysis Plan (SAP) — Pre-Registered

Companion to [`../METHODOLOGY_v0_6.md`](../METHODOLOGY_v0_6.md). Frozen **before** any scoring
(Pre-registration Form B). Specifies the models, the unit of inference, multiplicity control,
effect sizes, power, and the reliability metric — so the analysis cannot be reverse-engineered to
a desired conclusion.

---

## 1. The problems this SAP fixes

- **Pseudo-replication (v0.2–v0.5).** Sign tests over deterministic (`temperature=0`) repeats
  treated correlated re-runs as independent → p-values like `3.553e-15`. v0.6 uses genuine
  repeats and a model that accounts for the clustering.
- **Inflated effect sizes.** Cohen's dz of 1.1–2.6 were simulator-prior artifacts. v0.6 reports
  effect sizes with CIs from the real GLMM and a Bayesian posterior.
- **No power analysis / no null evidence.** v0.6 pre-specifies power via simulation and uses a
  Bayesian model that can quantify evidence *for* the null.

---

## 2. Primary model — mixed-effects logistic regression (GLMM)

Outcome is binary per attempt (oracle `pass`/`fail`). Attempts are nested within tasks and the
4×2 design is within-task, so we model the clustering explicitly:

```
pass_{a,r,t,i} ~ Bernoulli(p)
logit(p) = β0
         + β_arch[architecture]               # 4 levels, vestry_native as planned-contrast ref
         + β_acc[access_regime]               # 2 levels
         + β_int[architecture × access_regime] # interaction (H3)
         + u_task                              # (1 | task)  random intercept
         + u_fixture                           # (1 | fixture) if >1 fixture
```

- **Unit of inference:** the **task** (random intercept `(1|task)`), not the attempt. This is the
  central correction to pseudo-replication.
- **Genuine repeats:** `k` attempts per cell at **`temperature > 0`** (locked value in Form A) so
  repeats carry real sampling variation. GLM client (`glm_responses.py`) supports `temperature`;
  k-repeats are orchestrated by the harness (not built in) and each attempt logged separately.
- **Random slopes:** if convergence allows, `(1 + access_regime | task)`; fallback to random
  intercept only, recorded as a deviation.
- **Estimation:** `statsmodels` / `pymer4` (lme4 via R) — tool fixed in Form B.

### 2.1 Hypothesis → contrast mapping
| Hypothesis | Test |
|---|---|
| H1 architecture main effect (equal_access) | planned contrasts: vestry_native vs each competitor at `access=equal` |
| H2 access main effect | β_acc Wald/LRT |
| H3 interaction | β_int LRT vs reduced model |
| H0-null control | fit on `null_placebo` subset; expect CI of arch contrasts covering 0 |
| H-comp control | fit on `competitor_should_win` subset; expect named competitor > native |

---

## 3. Secondary model — Bayesian hierarchical (robustness + null evidence)

```
brms/PyMC:  pass ~ architecture * access_regime + (1 | task) [+ (1|fixture)]
priors: weakly-informative (e.g. Normal(0, 1.5) on log-odds coefficients)  # frozen in Form B
```

- Report posterior distributions, 95% credible intervals, and (for H1/H3) **Bayes factors or
  region-of-practical-equivalence (ROPE)** so a *null* result is informative, not just
  "non-significant." Directly addresses the "no evidence for null" gap.
- Bayesian and frequentist conclusions reported side by side; disagreement is disclosed, not
  hidden.

---

## 4. Power & minimum detectable effect — simulation-based

Closed-form power is invalid for GLMMs with this structure. We use **simulation-based power**
(the `simr` paradigm, Green & MacLeod 2016):

1. Posit a plausible effect grid (e.g. native ASA advantage of 5/10/15 percentage points at
   `equal_access`) and plausible task-level variance (from the dev pilot, **not** the holdout).
2. Simulate datasets under the GLMM for candidate (`n_tasks`, `k`) settings.
3. Refit the primary model on each simulated dataset; estimate power = P(detect at α after
   multiplicity correction).
4. Choose the smallest (`n_tasks`, `k`) reaching **power ≥ 0.8** for the smallest effect we care
   about; report the resulting **MDE**.

`n_tasks` per module and `k` are written back into
[`task_taxonomy_and_gold_schema.md`](task_taxonomy_and_gold_schema.md) §7 and frozen in Form A.
The simulation script + seed are part of the reproducibility package.

---

## 5. Reliability metric — `pass^k`

Mean accuracy hides unreliability. Following τ-bench (arXiv:2406.12045) we report, per task and
per arm:

```
pass^k = P(all k i.i.d. attempts pass) , estimated from the k genuine repeats
```

Reported with bootstrap CIs. RQ3 is answered on `pass^k`, not mean ASA. A high mean with low
`pass^k` is reported as such (it is a real, publishable finding about reliability).

---

## 6. Multiplicity control

- Family = the set of confirmatory contrasts in Form B (the three native-vs-competitor contrasts
  at `equal_access`, the interaction, plus the two control-set checks).
- Correction: **Holm–Bonferroni** within the confirmatory family (controls FWER; less
  conservative than Bonferroni).
- Exploratory analyses (dev split, descriptive context metrics, soft rubric) are reported in a
  clearly labeled **exploratory** section and are **not** counted toward confirmatory claims.

---

## 7. Effect sizes & reporting (APA-style)

- Each contrast: odds ratio + 95% CI, and a probability-scale marginal effect (Δ predicted ASA
  in percentage points) for interpretability.
- Bayesian: posterior median + 95% CrI + ROPE/Bayes factor.
- `pass^k` per arm with CIs.
- Cost frontier: cost-per-correct-applied-change per arm (proxy, disclosed).
- Assumptions checked and reported: convergence diagnostics, residual/Pearson checks,
  separation/quasi-separation check (common in ceiling-prone data — if present, use penalized
  likelihood / Bayesian model and disclose).
- Full results table includes the **null and competitor-should-win** rows (claim boundary §6.3).

---

## 8. Pre-registered decision rule (what counts as support for H1)

H1 is considered **supported** only if **all** hold:
1. Primary GLMM: native-vs-each-competitor contrast at `equal_access` is positive and survives
   Holm correction; **and**
2. Bayesian model agrees in direction with 95% CrI excluding the ROPE null; **and**
3. `null_placebo` control shows no native advantage (CI covers 0); **and**
4. `competitor_should_win` control behaves as designed; **and**
5. The 7-mode failure checklist (governance) passes.

If 3 or 4 fails, the run is **invalidated** (not "partially supportive"). If 1 and 2 disagree,
the result is reported as **inconclusive**, not spun. No conclusion is drawn from a single
significant p-value in isolation.

---

## 9. Deviations protocol

Any departure from this SAP after Form B freeze (model didn't converge, fixture added, etc.) is
logged in a **deviations table** with timestamp and reason, and reported alongside results. Silent
re-specification is a pre-registration violation.
