# Tax strategy domain method

## Scope and required inputs

Establish jurisdiction, year, residency, filing status, entity/ownership structure,
accounting method, compensation, income character, deductions and credits, payment
history, investment tax lots, retirement/benefit plans, basis and carryforwards.
Build the tax liability and cash-payment schedule using current official rules before
proposing a strategy. Reconcile the baseline to recorded facts and make unsupported
tax classifications explicit.

## Canonical domain definitions

- Bookkeeping labels, tax treatment, eligibility, substantiation, elections, and
  cash payment timing remain separate.
- Current-year liability, multi-year present value, permanent saving, deferral,
  after-tax cash, compliance cost, basis, and carryforwards are distinct measures.
- Entity-level tax, owner-level tax, payroll tax, benefits, compensation, and
  distributions must be modeled together for an entity strategy.
- Official rules, observed taxpayer facts, user decisions, analyst assumptions,
  and calculated strategies remain separate evidence classes.

## Ordered analysis workflow

Evaluate the relevant families without assuming all are available:

- entity structure, election, owner compensation, payroll, benefits, and distribution;
- business deductions, capitalization, depreciation/amortization, credits, and
  substantiation;
- withholding, estimated payments, safe harbors, payment timing, and tax reserves;
- retirement-plan and employee-benefit design, contribution timing, and eligibility;
- capital-gain realization, tax-lot selection, loss harvesting, wash-sale or analogous
  restrictions, charitable transfers, and basis effects;
- income, expense, conversion, and deduction timing across multiple tax years.

For each candidate, state the legal eligibility condition, changed cash flows,
current-year effect, multi-year present-value effect, implementation deadline,
administrative cost, liquidity, reversibility, downside if assumptions fail, and
records or elections needed. Distinguish permanent savings from timing deferral.

After constructing the baseline, screen strategy families for legal eligibility,
model each eligible strategy against the same baseline, recompute interactions,
rank decision-relevant after-tax outcomes, and build an implementation calendar
with evidence/approval dependencies.

## Formulas and decision rules

Use a common baseline and calculate incremental tax and after-tax cash, not just
gross deductions. Model bracket interactions, phase-outs, payroll and entity taxes,
state/local effects, carryforwards, and the cost of compliance. In entity analyses,
include reasonable-compensation assumptions and benefits rather than comparing one
rate in isolation. In investment analyses, preserve holding period, basis, lot,
currency, transaction cost, and portfolio exposure.

Rank options by decision-relevant after-tax value, cash timing, confidence in rule
eligibility, execution burden, and reversibility. Do not sum mutually exclusive
strategies or claim both sides of the same timing election.

```text
incremental_tax = strategy_total_tax - baseline_total_tax
after_tax_cash_effect = pretax_cash_effect - incremental_tax - implementation_cost
present_value_effect = sum(after_tax_cash_effect_t / (1 + discount_rate)^t)
```

Rank by after-tax value, cash timing, rule/eligibility confidence, implementation
cost, liquidity, reversibility, and downside. Mutually exclusive elections and
strategies cannot be summed.

## Validation and reconciliation

- Recompute the full tax schedule after each material strategy; incremental effects
  must reconcile to the baseline and combined strategies must reflect interactions.
- Tie every rule to jurisdiction/year and every claimed amount to an evidence-backed
  fact or labeled assumption. Separate bookkeeping labels from tax treatment.
- Confirm deadlines, approvals, elections, forms, payment dates, and substantiation.
- Reconcile combined strategies for interactions, basis/carryforward changes,
  entity/owner layers, and mutually exclusive elections.

## Scenario interpretation and limitations

Test income, timing, entity/compensation, rate/limit, investment-lot, and
documentation cases that can alter the ranking. A deferral can reverse later;
future rules, taxpayer facts, reasonable-compensation standards, market exposure,
and administrative cost remain uncertain. Educational strategy comparison is not
a return, filing position, or guaranteed authority outcome.

## Evidence-bearing output requirements

Deliver jurisdiction/year/entity scope, sourced baseline schedule, strategy
eligibility, ranked incremental tax and after-tax cash table, multi-year present-
value and timing effects, sensitivity cases, recommended sequence, implementation
calendar, elections/forms, record checklist, unresolved facts, and professional-
review items. Every rule and amount carries source/date or labeled assumption and
every derived result names its formula and baseline.
