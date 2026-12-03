# Vestry Financial Tool Contracts

Use this module for Ledger, Quant, Budget, accounts, cash flow, forecasts,
simulations, and financial evidence. Apply it on top of the cross-domain
[professional tool contract](tool-contracts.md); this module adds financial
quantity, scope, and state semantics instead of redefining the common runtime.

## Contents

1. [Financial method selection](#financial-method-selection)
2. [One analysis scope](#one-analysis-scope)
3. [Explicit metric and unit semantics](#explicit-metric-and-unit-semantics)
4. [Typed availability and state](#typed-availability-and-state)
5. [Handler owns the tool boundary](#handler-owns-the-tool-boundary)
6. [Compact model view, full evidence ledger](#compact-model-view-full-evidence-ledger)
7. [Overview period contract](#overview-period-contract)
8. [Budget tool contract](#budget-tool-contract)
9. [Credit-card payment contract](#credit-card-payment-contract)
10. [Financial formula rules](#financial-formula-rules)
11. [Foreign expense settlement](#foreign-expense-settlement)
12. [Duplicate transactions and reconciliation](#duplicate-transactions-and-reconciliation)
13. [Category hierarchy contract](#category-hierarchy-contract)
14. [Real runtime analysis protocol](#real-runtime-analysis-protocol)
15. [Review checklist](#review-checklist)

## Financial Method Selection

Use [engineering research](engineering-method.md#evidence-ownership-and-mature-solutions)
to identify established methods and their variants. For personal-finance
analysis, budgets, savings, debt, and suggested questions, prioritize public
wealth-management frameworks from leading investment banks and private banks.
For economic research, read institutional research and original academic
methods. For statement/accounting behavior, also compare actual bank statements,
authoritative business definitions, and mature ledger implementations.

Read the source's actual reasoning, inputs, assumptions, and applicability;
reuse its method faithfully rather than borrowing its terminology or inventing
a rigid checklist. Explain material adaptation to Vestry's available data and
product scope. A firm's reputation or a broad paper does not validate a local
protocol; apply [research evidence](research-evidence.md#evidence-and-transfer)
when making that claim. Use current official/primary software sources for the
implementation contract.

Keep skills/prompts to necessary financial semantics, operating contracts, and
the adopted method. Let the model select relevant factors rather than forcing
the same indicators into every answer. Start initial analysis from confirmed
onboarding inputs; missing transaction history limits observed historical
claims without invalidating that baseline. Preserve the period distinction in
[One Analysis Scope](#one-analysis-scope). Evaluate professional reasoning,
completeness, and actionable value alongside numerical correctness.

## One Analysis Scope

Create one `FinancialAnalysisScope` at the beginning of an analysis and pass it
to every contributing service/tool.

```text
FinancialAnalysisScope
  - actor / user
  - ledger_id / entity scope
  - start_date / end_date / as_of
  - timezone
  - reporting_currency and FX policy
  - category view / hierarchy grain
  - transaction inclusion/exclusion policy
  - window semantics (MTD, complete months, trailing days, custom)
  - scope_fingerprint
```

- Do not let each tool independently reinterpret “six months,” month end,
  current day, timezone, or exclusions.
- Fingerprints include ledger/entity identity; identical dates/currency across
  two ledgers are not the same scope.
- A report refuses to combine ordinary metrics with incompatible fingerprints.
- Explicit comparisons retain both scopes and declare comparison semantics.
- Do not overwrite a strict requested-window metric with an onboarding
  baseline built from a different period and then label it with the strict
  window's fingerprint.

## Explicit Metric And Unit Semantics

Names encode units and meaning:

- `savings_rate_ratio = 0.0626`
- `savings_rate_percent = 6.26`

Do not preserve an ambiguous `savings_rate` field when consumers can interpret
it both ways. If removal is intentionally breaking, migrate all consumers and
generated contracts in the same slice instead of leaving permanent semantic
debt.

Apply the same discipline to:

- currency versus scalar;
- percent versus percentage points;
- count versus ratio;
- balance versus flow;
- current snapshot versus period sum;
- average versus percentile/reserve bound;
- gross assets/liabilities versus signed net values.

Display values and canonical values must agree. `1.0 ratio` rendered as `100%`
needs an explicit conversion; it cannot be verified by comparing visible 100
to canonical 1 as if they were the same unit.

## Typed Availability And State

Do not encode missing or special states as ordinary numbers.

- No budget is `unavailable/no_effective_plan`, not budget `0`.
- A non-depleting runway is a typed `not_depleting` state, not 999/9999 months.
- Already depleted is checked before future non-depletion and cannot become
  `SAFE` because current net cash flow is non-negative.
- Missing expense baseline produces `indeterminate/unavailable`, not Healthy,
  and must not format `None` as a number.
- Empty/all-zero observed series is distinct from synthetic zero-fill used for
  chart continuity.

Every state defines what the model may conclude and what the UI may show.

## Handler Owns The Tool Boundary

The Chat handler is responsible for producing a validated tool result.

```text
validated input
  -> service/repository
  -> response-model validation
  -> evidence materialization
  -> qualitative summary + availability
  -> JSON-safe runtime/persistence boundary
  -> model projection
```

- REST and Chat must not silently use different response contracts.
- A ToolDef's extractor registration does not run itself. The handler/runtime
  must call the canonical evidence attachment path.
- Serialize `date`, `datetime`, `Decimal`, UUID, and Pydantic models at the
  event/wire boundary. Keep canonical Decimal/date types inside calculations
  and hashing until then.
- `RunwayState` is the single depletion-state vocabulary for engines, REST,
  and Chat. Its JSON value is the wire form; do not keep a second `str`
  state field or a parallel wire model just to revalidate a dump.
- A derived currency-per-period amount must declare `per_unit` at the
  evidence producer (`day` for daily budget, `month` for recurring charges).
  Formula multiplication already uses that identity; do not infer a rate
  from the label.
- A tool-owned model projector projects that tool's completed payload,
  including a typed domain failure. Generic runtime envelopes (`error=True`
  with `error_type`) stay on the shared evidence-only failure view.
- Keep raw financial Decimal identity separate from presentation. A Quant
  producer may declare exact whole-unit or decimal-place quantization, but the
  compiler must never infer nearest-value tolerance.
- Verify canonical source hashes remain stable across JSON-safe transport.
- Reject malformed tool output at the adapter with a clear tool-local failure;
  do not create “evidence generated, event failed” half-success.

## Compact Model View, Full Evidence Ledger

The model needs the decision-relevant subset, not a blind dump of every fact.

- Keep complete evidence and immutable source snapshots for inspection.
- Project core metrics, anomalies, top contributors, and specifically requested
  details to the model.
- Expand category/account/tag detail on demand.
- Keep aggregation and transaction-detail responsibilities distinct: Quant
  ranks and summarizes; the canonical Ledger transaction query searches,
  filters, sorts, and cursor-paginates source rows.
- Keep reference namespaces distinct: `e_` aliases cite facts, `tr_` references
  hydrate persisted tool results, and opaque cursors continue the same source
  query with unchanged filters. Never introduce a second fetch path to paper
  over an unclear continuation contract.
- Do not advertise transaction samples or account activity in an aggregate or
  snapshot tool when its model projection cannot expose those rows with
  source-bound aliases.
- Include a number-free summary and availability state.
- Do not send 100+ category/tag evidence rows merely because evidence
  attachment was restored.
- Do not remove every raw field before confirming evidence/summary exists.

Prompt size is not assumed to be the latency cause, but redundant evidence is
still a correctness and attention problem. Optimize projection based on task
relevance, not arbitrary character targets.

## Overview Period Contract

One inclusive Overview period read model owns every date-aware KPI, total, and
trend for the selected range.

- Stock metrics use actual ledger positions at each observation boundary.
- Flow metrics use exact date-clipped buckets.
- Comparison metrics use the immediately preceding equal-length range.
- Net worth and liquid cash are never reconstructed from income minus expense.
- Every Overview consumer uses the same resolved start/end dates and response;
  do not mix `/financial/overview-period` values with independently scoped
  transaction totals or financial report windows.
- Optional resilience/financial report enrichment may remain current-date scoped, but
  it cannot replace or relabel the canonical selected-period series.

## Budget Tool Contract

Budget reads are first-class read tools, not proposal-factory side effects.

A budget result exposes:

- availability and reason;
- effective month/period and `as_of`;
- source type (template, override, or another canonical type);
- total amount and reporting currency;
- complete category/tag allocations as separate cap systems;
- pace/spent/remaining/projection with their calculation dates;
- fixed-category suggestions and distribution evidence when applicable;
- scope fingerprint and source revision;
- bounded model-view evidence plus full ledger evidence.
- an explicit assumed-plan identity when `assume_total` supplies a budget for a
  month without a stored plan;
- history query scope/fingerprint and complete-versus-current period state.

Rules:

- Read the effective plan from the active Electron actor/ledger when debugging
  the desktop app; Docker/dev data is not a substitute.
- Pass `as_of` explicitly because spent, remaining, daily pace, and ETA change
  over time. Durable replay of the same arguments must not silently mean a
  different date.
- Validate the Chat result through the same response model/contract as REST.
- Materialize evidence before `evidence_only` projection.
- Do not publish a zero-valued budget fact when no plan exists.
- `assume_total` keeps real spending under an explicitly assumed budget; never
  disguise it as a persisted plan or convert it into writable definitions.
- Read budget history through one batched `/budgets/plan/history` request for
  the selected month range. Preserve its query scope/fingerprint.
- Calculate averages and reference benchmarks from completed months only;
  current-month pace and projection remain separately labeled.
- Category and tag allocations are independent semantics; do not merge them.
- Preserve untargeted allocations in relative edits.
- Keep fixed obligations anchored to authoritative ledger/history evidence.
- Use valid same-unit formulas for overspend, pace, and reserve calculations.

## Credit-Card Payment Contract

Credit-card payment tools are read-before-propose actions layered on the
approval contract in `tool-contracts.md`.

- Offer only finalized unpaid statement obligations. A manually closed or
  otherwise settled statement follows canonical lifecycle state, not hover/UI
  inference.
- Read payment options before proposing and bind the proposal to exact statement
  IDs, account/funding IDs, `as_of`, query-scope fingerprint, currency, amount,
  and statement snapshot fingerprint.
- Tool permission allows the proposal tool to run; proposal-group approval is
  the separate mutation gate. Create no ledger entry before approval.
- Re-read the statement/options at approval and fail closed when eligibility,
  balance, funding source, or snapshot fingerprint has drifted.
- Cross-currency funding requires exact user-supplied settlement amounts and
  currency identities. Do not infer an FX amount or silently rewrite the
  approved quantities.
- Keep the dedicated payment permission surface distinct from the later
  proposal approval surface and preserve both through history hydration.

## Financial Formula Rules

- Validate units and scope before evaluating.
- Treat quantity `measure` as the additive family. Producers put compatible
  income, expense, budget, and net-flow amounts in an explicit shared family
  while retaining their analytical role in `metric_id`; the evaluator never
  makes two named families compatible by dropping `measure`.
- Derived evidence lists all input evidence IDs and the formula/method.
- Output quantity identity is derived and checked, not supplied optimistically.
- Output scope matches input scopes unless explicitly a comparison.
- Cross-period difference/growth/mean outputs require one typed metric/entity
  series, distinct fact periods, an explicit comparison relation, and a
  deterministic formula. Visible rounding is a presentation transform, not
  the formula output identity.
- Reject only the invalid formula in a batch; retain valid sibling results.
  A fully failed batch is still a typed result: keep the row-level errors
  on the model projection so the caller can repair arguments.
- Never let a Dream/memory number enter a ledger formula as an untyped scalar.
  Convert it to a source-preserving alias first.
- Historical Dream/profile evidence never auto-binds as current ledger truth;
  require an explicit handle and preserve its authority class.

## Foreign Expense Settlement

Chat `propose_transaction` / `propose_transactions` and the manual create form
share one write path: original charge currency may differ from the paying
account currency.

- `amount` / `currency` are the original charge (USD 17.74 on an HKD card).
- The ledger FX-converts to the paying account currency and stores
  `settled_amount` / `settled_currency`, matching REST `_payload_with_automatic_fx`.
- An explicit user-supplied posted amount is `settled_amount`; do not overwrite it
  with a market estimate.
- Transfers still require the actual received amount. Do not auto-FX a transfer.
- Domain `ValueError` from this validation must reach the model as
  `tool_domain_rejection` with the authored message, not a generic execution failure.

## Duplicate Transactions And Reconciliation

- SQL and in-memory/report paths use the same duplicate definition and
  confidence semantics.
- Group identity is stable and ledger-scoped.
- Confidence canonical unit and display conversion agree.
- A possible duplicate remains evidence about similarity, not an automatic
  deletion or reconciliation decision.

## Category Hierarchy Contract

- Parent and child categories are both valid financial assignment targets for
  transactions, subscriptions, installments, imports, and proposal tools.
- Category validation still enforces canonical ID, active ledger ownership, and
  income/expense type compatibility; having child categories is not a write
  rejection.
- Keep `is_leaf` as descriptive tree metadata for rendering and navigation. Do
  not use it as an eligibility gate or turn a parent-only source row into an
  artificial `Uncategorized` child.
- When a picker uses a parent row to open a child cascade, the cascade must also
  expose the parent itself as a selectable category.

## Real Runtime Analysis Protocol

Resolve the active sidecar, actor, and ledger, then apply this module's scope,
units, state, and evidence contracts through normalized Quant/Ledger tools.
Cross-check authoritative totals where the conclusion depends on them; report
incompatible results instead of choosing the number that fits the narrative.
Real model evaluation follows [research-evidence.md](research-evidence.md#real-model-experiments).

## Review Checklist

- [ ] One analysis scope reaches every contributing tool.
- [ ] Ledger/entity identity is in the scope fingerprint.
- [ ] Metric field names state units and semantics.
- [ ] Missing/special states are typed, not sentinel numbers.
- [ ] REST and Chat validate the same result contract.
- [ ] Handler attaches evidence before projection.
- [ ] Serialization occurs at the boundary and preserves source hash identity.
- [ ] Model view is bounded but not semantically empty.
- [ ] Overview KPIs, totals, and trends share one canonical period response.
- [ ] Budget includes availability, effective date, source type, and `as_of`.
- [ ] Assumed budgets remain explicitly assumed and cannot become writes.
- [ ] Budget history is batched, fingerprinted, and averages completed months.
- [ ] Credit-card payments bind finalized statement/options snapshots and write
      only after drift-safe proposal approval.
- [ ] Formula input/output units and scopes are checked.
- [ ] Canonical financial Decimals are not replaced by rounded display values.
- [ ] Depleted and missing-baseline branches cannot produce false Safe/Healthy.
- [ ] Duplicate confidence canonical/display units agree.
- [ ] A real active-runtime replay verifies evidence and answer quality.
