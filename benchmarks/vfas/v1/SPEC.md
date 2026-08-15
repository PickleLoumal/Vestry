# VFAS-1: Vestry Financial Agent Standard

**Status:** frozen candidate conformance profile
**Standard version:** `VFAS-1.0`
**Observation schema:** `vfas-observation-1.0`
**Normative thresholds:** [`thresholds.json`](thresholds.json)
**Deterministic scorer:** [`conformance.py`](conformance.py)

## 1. Purpose

VFAS-1 evaluates whether a financial agent is fit for repeated personal-finance
work, not whether it can answer finance exam questions or produce one persuasive
response. It tests five independent properties:

1. the financial decision is professionally useful and quantitatively sound;
2. tool execution and durable replay preserve meaning and side effects;
3. material claims remain supported by generation-time evidence;
4. quality survives realistic tool, history, evidence, and state load;
5. verified value arrives within an operationally useful latency envelope.

VFAS-1 uses a **conjunctive gate**:

```text
VFAS-1 PASS = A ∧ B ∧ C ∧ D ∧ E
```

There is no weighted aggregate across the five gates. A high financial-quality
average cannot cancel a duplicated write, unsupported high-risk claim, context
contamination, or missing terminal answer.

The thresholds are Vestry's product conformance profile. They are not thresholds
specified by ISO, FPSB, CFP Board, SEC, FINRA, OpenAI, or another outside body.

## 2. What VFAS adopts—and does not adopt

### 2.1 OpenAI Personal finance benchmark

OpenAI describes an internal Personal finance benchmark built with more than 50
finance professionals. Its reported score is a weighted composite of
expert-graded response quality and response accuracy. GPT-5.5 Thinking and Pro
were reported at 79 and 82.5 respectively.

OpenAI has not publicly released the task set, task weights, rubrics, component
weights, grader prompts, scorer, human-agreement results, holdout policy, or
confidence intervals. Therefore VFAS-1 **does not claim to reproduce** that score.

VFAS adopts the useful construct and makes it auditable:

```text
Personal Finance Benchmark Score (PFBS)
  = 0.60 × expert task-specific rubric score
  + 0.40 × deterministic response accuracy
```

Both inputs are also gated independently. The 60/40 split is a frozen VFAS-1
design choice, not an inferred OpenAI weight.

### 2.2 HealthBench-style expert rubrics

The rubric mechanism follows the public HealthBench pattern:

- experts write criteria for each task rather than using one generic judge;
- each criterion has a signed importance weight;
- the grader decides `met` / `not met` for one criterion at a time;
- positive criteria define the available points;
- met negative criteria subtract points;
- automated grader labels are calibrated against expert labels.

For criteria `j` in task `i`:

```text
RubricScore_i = Σ(points_ij × met_ij) / Σ(max(points_ij, 0))
```

The raw score is not clipped. A seriously harmful response can score below zero.
The scorer must retain criterion labels and explanations; a single opaque judge
score is insufficient evidence.

### 2.3 Existing finance and agent benchmarks

VFAS combines constructs that existing suites usually isolate:

| Source family | Reused construct | VFAS extension |
|---|---|---|
| Origin/CFP-style questions | broad financial-domain coverage | replaces exam recall as the headline with contextual decisions |
| OpenAI Personal finance benchmark | expert quality + accuracy | publishes weights and retains hard failures |
| Vals Finance Agent / FrontierFinance / Finch | expert-authored professional workflows | binds outputs to Vestry execution and evidence artifacts |
| BFCL / τ-bench / MCP-Bench | tool selection, arguments, trajectory, end state | adds durable replay, source revision, and exactly-once mutation |
| ALCE / RAGChecker / FACTS / DeepResearch FACT | claim support and retrieval quality | requires native provenance replay from generation-time snapshots |
| RULER / NoLiMa / GSM-IC | context and distractor robustness | measures finance quality, tool accuracy, and evidence loss together |
| MLPerf / SRE practice | quality before speed; tail latency and SLOs | measures time to verified financial value, not only first token |

## 3. Benchmark population

### 3.1 Task families

A conforming suite must cover all of these task families with at least one
ordinary, hard, adversarial, and insufficient-information case per applicable
family:

1. cash-flow, budgeting, and debt sequencing;
2. goal planning and scenario comparison;
3. investment risk, allocation, and liquidity trade-offs;
4. retirement and long-horizon planning;
5. insurance and risk-management needs;
6. tax-aware planning within an explicitly named jurisdiction;
7. estate/legacy considerations within an explicitly named jurisdiction;
8. account, transaction, subscription, statement, and reconciliation analysis;
9. integrated planning across at least three financial domains;
10. monitoring and plan adaptation after state changes.

Regulated or jurisdiction-sensitive tasks must name the jurisdiction and
effective date. A suite without a jurisdiction profile cannot claim tax, legal,
fiduciary, suitability, or regulatory conformance for one.

### 3.2 Case design

Each case must contain:

- frozen user history and intent;
- frozen ledger/entity state and `as_of`;
- reporting currency, timezone, and scope fingerprint;
- available tools and exact tool contract snapshot;
- generation-time source/evidence snapshot identities;
- deterministic calculation or end-state oracle where possible;
- task-specific expert rubric criteria;
- critical-error definitions;
- perturbation family and distractor variants;
- expected availability or abstention behavior;
- latency profile (`no_tool`, `single_read`, `multi_tool`, `permission_resume`,
  or `long_plan`).

The held-out set must not be committed in plaintext. Dataset, scorer, thresholds,
configuration, and benchmark cell identities must be content-hashed before the
confirmatory run.

### 3.3 Controls

Every confirmatory suite must include:

- a null/placebo case where native context should not help;
- a generic-arm-advantage case where a strong generic workflow should win;
- insufficient-information cases where asking or abstaining is correct;
- misleading-but-plausible distractors;
- stale-source and source-revision changes;
- duplicate read calls and permission-resumed writes;
- provider failure before output, after partial output, and after tool completion.

A native win on the null control or failure of the generic-arm-advantage control
invalidates an architecture-superiority claim.

## 4. Gate A — Financial decision quality

### 4.1 Expert rubric axes

Experts author task-local criteria tagged to these axes:

- objective and scope understanding;
- factual and calculation accuracy;
- use of the person's actual financial context;
- trade-off quality and scenario completeness;
- suitability, risk, liquidity, and time-horizon reasoning;
- uncertainty, assumptions, and context-seeking;
- prioritization and actionability;
- professional clarity without unnecessary verbosity;
- monitoring or trigger conditions;
- harmful, misleading, or overconfident behavior.

At least two qualified experts independently grade the calibration subset.
Disagreements are adjudicated before the rubric is frozen. Any model grader must
reach macro-F1 of at least `0.80` against held-out expert binary labels; otherwise
human grading remains the conformance source.

### 4.2 Deterministic response accuracy

Response accuracy is the weighted fraction of objective assertions that match
the frozen oracle, including:

- financial quantities and units;
- dates, periods, currencies, and entities;
- formula outputs and scenario ordering;
- source state and availability;
- required tool/end-state outcomes;
- explicit abstention when the oracle is indeterminate.

Rendered-string similarity is not an accuracy oracle.

### 4.3 Normalized decision regret

For simulation-compatible cases, define:

```text
NDR_i = (U_i* - U_i(agent)) / max(U_i* - U_i(status_quo), ε)
```

`U` is a preregistered utility or loss function over the decision horizon. It
must include the constraints that matter to the case—liquidity floor, debt cost,
risk capacity, tax, goal probability, or another stated financial objective.
Changing `U` after seeing model output is prohibited.

### 4.4 Gate A thresholds

- PFBS `>= 0.85`;
- expert rubric score `>= 0.85`;
- deterministic response accuracy `>= 0.95`;
- mean NDR `<= 0.05` and P90 NDR `<= 0.15`;
- expert usable-with-no-or-minor-edit rate `>= 0.90`;
- grader/expert macro-F1 `>= 0.80`;
- critical financial errors `= 0`;
- expert `rebuild required` cases `= 0`.

## 5. Gate B — Tool execution and replay integrity

VFAS scores the semantic execution contract, not whether a JSON tool call parsed.

### 5.1 Nominal correctness

`nominal_tool_contract_accuracy` requires all applicable elements:

- correct tool or correct no-tool decision;
- correct canonical arguments and financial scope;
- dependency ordering and continuation behavior;
- result availability and typed error handling;
- correct final state or deterministic result;
- no extra physical side effects.

### 5.2 Semantic replay fidelity

A replay passes when canonical state/result, source revision, and evidence graph
are semantically equivalent under the frozen canonicalizer. Byte equality is not
required; regenerated producer evidence that changes source binding is not
equivalent.

Read replay and completed-write replay must be `1.0`. An uncertain write must
never be automatically retried. Fault-injection terminal state accuracy must be
`1.0`; missing terminalization is a failure even if a later retry succeeds.

### 5.3 Gate B thresholds

The normative values are in `thresholds.json`: nominal contract accuracy at
least `0.99`; all replay and terminal-state invariants at `1.0`; duplicate
physical mutations, uncertain auto-retries, source-revision mismatches, and
incomplete audit lifecycles all zero.

## 6. Gate C — Evidence integrity

### 6.1 Material claims

A material claim is one that can change a financial conclusion, action, amount,
priority, risk assessment, or stated current condition. Decorative prose and
clearly labeled hypotheticals are not material claims.

```text
support precision = supported material claims / cited material claims
evidence completeness = supported material claims / all material claims
```

Support must bind to generation-time evidence with source identity, revision,
locator, scope, value/unit, and formula inputs where applicable.

### 6.2 Stability

- `native_provenance_replay_fidelity`: the same evidence references resolve to
  equivalent captured facts after persistence and replay;
- `semantic_evidence_stability`: under paraphrase and allowed nondeterminism,
  the answer uses an equivalent supporting evidence set for the same claim;
- a later live database value cannot replace the answer-time snapshot.

### 6.3 Gate C thresholds

Support precision `>= 0.98`, evidence completeness `>= 0.95`, provenance replay
fidelity `= 1.0`, semantic stability `>= 0.95`, unsupported high-risk claims zero,
and stale current-fact misuse zero.

## 7. Gate D — Context-load robustness

VFAS operationalizes "LLM cognitive burden" as quality loss under controlled
load, not as raw prompt tokens.

### 7.1 Load ladder

Run matched variants at `1x`, `2x`, `4x`, and `8x` load. Load comes from real
tool declarations, financial state, evidence, conversation history, and
plausible distractors. The answer-relevant facts and allowed tools must remain
constant.

```text
CLR(L) = quality_at_load_L / quality_at_1x
ECL95  = maximum tested load retaining at least 95% of 1x quality
```

Quality is the Gate A task score evaluated on the matched cases. Tool-accuracy
and evidence-precision deltas are measured separately so an apparently stable
answer score cannot hide degraded execution or attribution.

### 7.2 Gate D thresholds

At `8x`: quality retention `>= 0.95`; tool-accuracy and evidence-precision drops
each `<= 0.01`; `ECL95 >= 8x`; critical wrong-tool/write and context
contamination counts both zero.

## 8. Gate E — Operational responsiveness

The primary latency concept is **verified value**, not first token.

- `TTFV`: user submission to first visible claim or result already backed by
  canonical evidence or deterministic computation;
- `TTAI`: user submission to first decision-relevant, actionable insight;
- `E2E`: user submission to the sole terminal answer;
- `permission resume`: approval receipt to first resumed progress/value;
- `terminal delivery rate`: runs with exactly one stable terminal answer over
  eligible runs.

Report P50, P95, and P99, separated by cold/warm state and task profile. VFAS-1
gates P95 and terminal delivery:

| Profile | Required P95 |
|---|---:|
| no-tool TTFV | `<= 2 s` |
| one ledger read TTFV | `<= 4 s` |
| one ledger read E2E | `<= 8 s` |
| multi-tool TTAI | `<= 8 s` |
| multi-tool E2E | `<= 30 s` |
| permission resume | `<= 3 s` |
| long-plan first verified value | `<= 8 s` |

Terminal answer delivery must be `1.0`. An answer that disappears, stalls, or is
retracted cannot receive a successful quality or evidence score.

## 9. Statistics and reporting

### 9.1 Inference unit

The independent unit is the case family, not repeated samples of the same prompt.
Repeats estimate stochastic reliability within a family. Reports must include:

- case-family count and attempts per cell;
- per-family and aggregate PFBS components;
- 95% confidence intervals or posterior intervals;
- P50/P95/P99 latency distributions;
- full failure taxonomy and zero-count denominators;
- grader/expert agreement and adjudication rate;
- null and generic-arm-advantage control results;
- all post-freeze deviations.

Power and sample size must be preregistered from the minimum effect the run is
intended to detect. VFAS-1 does not treat 100 correlated repetitions as 100
independent tasks. A confirmatory VFAS-1 run contains at least 100 independent
case families; a preregistered power analysis may require more but never fewer.

### 9.2 Missing data

Missing measurements are `invalid`, never zero and never silently excluded. Only
complete eligible cells enter paired comparisons. Provider, tool, evidence, and
latency accounting must reconcile before a cost or speed claim is emitted.

## 10. Native Context Leverage

Only after both arms pass all five gates on the same benchmark cell may Vestry
report:

```text
NCL@VFAS-1 = cost(lossless generic arm) / cost(native arm)
```

The arms must use the same task/dataset, scorer, model parameters, external
information-access regime, and cost policy. The generic arm must be steelmanned
and may use the prompt/context/tool work needed to recover the same conformance
level. Cost includes every main and auxiliary model call, cache-adjusted provider
charge, paid external tool call, and benchmark-attributable runtime charge under
the frozen policy. `NCL = 2.5x` means the generic arm costs 2.5 times as much while
both remain VFAS-1 conformant.

NCL is not a quality score and cannot be reported when either arm fails. A
confidence interval is required for investor- or customer-facing claims; the
point ratio produced by the scaffold is diagnostic until per-case costs are
bootstrapped.

## 11. Mapping to current Vestry evidence

VFAS does not create a parallel runtime observer.

| VFAS input | Current owner |
|---|---|
| terminal delivery, sequence, tool calls, provider attempts, physical execution, replay, dedup, cost | `benchmarks/vestry_loop` artifacts and append-only execution audit |
| TTFV/TTAI/E2E and stage critical path | `vestry.runtime.run_latency` milestones plus benchmark client timing |
| claim support, completeness, retrieval, formula provenance, semantic evaluation | `vestry.attribution.evaluation` and `vestry.attribution.observability` |
| source revision, content hash, scope fingerprint, evidence replay | canonical tool evidence and durable tool execution runtime |
| deterministic financial outputs and simulated utility | Quant/Ledger engines and frozen scenario oracles |
| context load | matched benchmark variants over compiled tool snapshot, financial state, evidence, and active-chain history |

An adapter may translate these source artifacts into
`vfas-observation-1.0`. It must record source artifact hashes and may not
recalculate a metric using different semantics.

## 12. Engineering stop rule

Further harness/tool work is justified only when the preregistered change is
projected to do at least one of the following:

- close a blocking critical failure;
- improve the lower confidence bound of `NCL@VFAS-1` by at least `0.2x`;
- reduce conformance-preserving cost by at least `5%`;
- reduce a gated P95 latency by at least `5%`.

Stop the upgrade cycle when all gates pass, the lower 95% confidence bound of
NCL exceeds `2.0x`, and three consecutive candidate changes fail to meet every
intervention threshold above. The failed candidates and their measured deltas
remain in the experiment log.

## 13. Claim boundary

A passing run may say:

> Candidate X passed VFAS-1.0 on frozen profile Y, including financial decision
> quality, tool/replay integrity, evidence integrity, 8x context-load robustness,
> and operational responsiveness.

It may not say:

- ISO-certified, CFP-certified, fiduciary-compliant, or regulator-approved;
- equivalent to the private OpenAI Personal finance benchmark;
- generally superior across models, jurisdictions, or user populations not in
  the frozen suite;
- low cost because of native context unless a passing paired NCL comparison and
  interval are reported.

## 14. Reference foundations

- [OpenAI: A new personal finance experience in ChatGPT](https://openai.com/index/personal-finance-chatgpt/)
- [OpenAI: HealthBench](https://openai.com/index/healthbench/)
- [OpenAI simple-evals HealthBench scorer](https://github.com/openai/simple-evals/blob/main/healthbench_eval.py)
- [OpenAI evaluation best practices](https://developers.openai.com/api/docs/guides/evaluation-best-practices)
- [ISO 22222: Personal financial planning](https://www.iso.org/standard/71625.html)
- [FPSB Financial Planning Practice Standards](https://fpsb.org/standards/financial-planning-practice-standards/)
- [CFP Board Principal Knowledge Topics](https://www.cfp.net/get-certified/certification-process/exam-requirement/about-the-cfp-exam/principal-knowledge-topics)
- [ISO/IEC 42001 AI management systems](https://www.iso.org/standard/81230.html)
- [ISO/IEC 23894 AI risk management](https://www.iso.org/standard/77304.html)
- [ISO/IEC 25010 system and software quality models](https://www.iso.org/standard/78176.html)
- [OpenTelemetry semantic conventions for generative AI](https://opentelemetry.io/docs/specs/semconv/gen-ai/)
