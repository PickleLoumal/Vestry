# Stage 1 Phase 1 — Methodology Blueprint

## Research Paradigm

**Pragmatist** — the goal is not theoretical purity but a usable, falsifiable framework that explains observed budgeting heterogeneity across users. Drawing from multiple disciplines is a feature, not a compromise.

## Method

**Integrative literature review** with conceptual framework synthesis.

- Not a systematic review: no PRISMA flow, no exhaustive coverage claim.
- Not a pure narrative review: source selection criteria are explicit and reproducible.
- Cross-disciplinary by design: deliberately samples across economics, finance, statistics, psychology, and behavioral economics rather than within a single field.

This method is justified because the research question (RQ) requires synthesizing assumptions from disciplines that rarely cite each other. A within-discipline systematic review would over-represent one tradition (e.g., mental accounting alone) and under-represent the constraint logic of household economics or the volatility logic of cash-flow statistics.

## Data Strategy

**Secondary sources only.** No primary data collection in v1.

### Source Tiers

- **Tier A (core argument):** peer-reviewed journal articles, classic monographs, authoritative institutional reports (e.g., FINRA, CFPB, OECD, Federal Reserve, World Bank).
- **Tier B (background and contemporary context):** working papers from established research groups (e.g., NBER, IFS, JPMorgan Chase Institute), CFP Board / Financial Planning Association practitioner research.
- **Tier C (excluded from core argument):** popular finance media, blog posts, books without academic provenance — usable only for background framing or to characterize a methodology's popular formulation, never as evidence for a behavioral or financial claim.

### Inclusion Criteria

- Directly addresses one of the five disciplinary lenses (economics, finance, statistics, psychology, behavioral economics) as applied to household budgeting, financial decision-making, or financial behavior.
- Verifiable via DOI, publisher page, or stable institutional URL.
- Published or working-paper version available (no paywalled-only abstracts as core sources).
- Recency: prefer 2010–present, but classic foundational works (Friedman 1957, Modigliani & Brumberg 1954, Thaler 1985 / 1999, etc.) are included regardless of date.

### Exclusion Criteria

- Predatory journals.
- Non-personal-finance budgeting (corporate, government, institutional).
- Investment / portfolio papers unless the paper directly discusses budgeting as the precondition.
- Sources used to praise or attack any specific consumer fintech product.

## Search Strategy

### Disciplinary Sweep (parallelized in Phase 2)

| Discipline | Seed Queries |
|------------|--------------|
| Economics | permanent income hypothesis household budgeting; life-cycle hypothesis personal finance; household resource allocation |
| Finance | personal financial management effectiveness; financial planning behavior; cash-flow management household |
| Statistics / Math | income volatility household; expense forecast error personal; emergency fund buffer sizing |
| Psychology | self-control financial behavior; planning fallacy budgeting; ego depletion spending |
| Behavioral economics | mental accounting Thaler; nudge savings; present bias intertemporal choice; envelope budgeting cash |

### Method-Specific Queries

| Method | Queries |
|--------|---------|
| 50/30/20 | 50/30/20 budget rule effectiveness; income allocation heuristic |
| Zero-based | zero-based budgeting personal finance; YNAB methodology evidence |
| Envelope | envelope budgeting cash psychology; physical separation spending |
| Pay-yourself-first | automatic savings default; commitment device savings |
| Values/goal-based | values-based budgeting; goal-setting financial behavior |
| Cash-flow | cash-flow forecasting household; rolling budget personal |

### Outcome Queries

- household financial well-being measurement
- subjective financial wellbeing scale
- financial stress survey US household
- liquid asset poverty
- financial fragility unexpected expense

## Analytical Framework

Each verified source is coded along four dimensions for synthesis:

1. **Discipline lens.** Economics / Finance / Statistics / Psychology / Behavioral.
2. **Method coverage.** Which of the six budgeting methods (if any) the source illuminates.
3. **User-context variable.** Which of the seven user-context variables (income stability, fixed-cost ratio, debt pressure, goal clarity, spending variability, self-control, cash buffer) the source illuminates.
4. **Outcome connection.** Which of the five outcome criteria (adherence, unplanned spending, goal progress, cash-flow stress, perceived control) the source connects to.

This 4-axis coding produces the **synthesis matrix** that drives the Budget Fit Framework.

## Validity & Reliability

- **Construct validity.** "Correct budget" is operationally defined upfront (RQ Brief §Operational Definition); all claims are evaluated against that definition, not a moral or ideological one.
- **Internal validity.** Each non-trivial claim must trace to at least one Tier A or Tier B source; chains of inference longer than one step are flagged in the synthesis.
- **External validity.** The framework is presented as an explanatory and design heuristic, not a tested intervention. Limitations section is explicit about this.
- **Reliability.** Search strategy, inclusion/exclusion, and coding axes are documented (this file) so the work is reproducible.

## Risk and Bias Mitigation

- **Confirmation bias.** The Devil's Advocate checkpoint at end of Phase 1 and end of Phase 3 challenges assumptions before they harden.
- **Source cherry-picking.** Synthesis must report contradictions where literature disagrees (e.g., evidence on mental accounting's net welfare effect is mixed; this must be acknowledged, not smoothed).
- **Discipline imbalance.** The 4-axis coding matrix lets us audit whether one discipline is dominating the framework; if so, search is widened in that gap.
- **Recency bias.** Classic foundational works are explicitly included to prevent the brief from becoming a behavioral-economics-only paper.

## Stage 1 Deliverables

- `01_rq_brief.md` — RQ Brief (DONE)
- `02_methodology.md` — Methodology Blueprint (this file)
- `03_bibliography.md` — Annotated bibliography, APA 7.0
- `04_synthesis.md` — Cross-source synthesis + gap analysis
- `05_stage1_report.md` — Compiled APA 7.0 Stage 1 report (handoff to Stage 2)

## Stage 1 Phases (deep-research full mode)

- Phase 1 SCOPING — RQ + methodology + Devil's Advocate Checkpoint 1
- Phase 2 INVESTIGATION — bibliography + source verification
- Phase 3 ANALYSIS — synthesis + Devil's Advocate Checkpoint 2
- Phase 4 COMPOSITION — compile Stage 1 report
- Phase 5 REVIEW — editor + ethics review
- Phase 6 REVISION — final Stage 1 report
