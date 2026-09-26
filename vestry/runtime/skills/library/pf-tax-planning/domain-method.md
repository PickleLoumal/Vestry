# Tax planning domain method

## Scope and required inputs

Confirm jurisdiction, tax year, residency, filing status, taxpayer/entity type,
ownership, accounting method, income sources, investment lots, retirement accounts,
withholding and estimated payments, carryforwards, and the decision horizon. Every
rate, limit, deadline, safe harbor, deduction, credit, and eligibility rule must be
tied to the correct year and an official source.

Ledger categories are bookkeeping evidence, not a tax conclusion. For each material
item, determine taxpayer, business/personal nexus, timing rule, substantiation,
limitation, and whether an election or form is required.

## Canonical domain definitions

- Bookkeeping classification, legal tax treatment, eligibility, substantiation,
  timing, and cash payment are different facts.
- Taxable income bases, deductions, credits, marginal rate, effective rate,
  withholding/estimated payments, balance due/refund, and tax reserve remain distinct.
- Current-year saving, multi-year present-value saving, and timing deferral are not
  interchangeable. Carryforwards and basis persist across modeled years.
- Official current rules, recorded facts, user assumptions, and calculated
  alternatives remain separate evidence classes.

## Ordered analysis workflow

1. Reconcile gross receipts and other income to the source records.
2. Classify exclusions and above-the-line adjustments.
3. Determine the deduction path and separately test credits.
4. Apply brackets and special-rate schedules to the appropriate income bases.
5. Add employment, self-employment, investment, entity-level, local, and other
   applicable taxes; then subtract credits, withholding, and estimated payments.
6. Reconcile modeled liability, payments, expected balance due/refund, and the cash
   reserve needed by each payment date.

## Formulas and decision rules

```text
modeled_balance_due = total_tax_liability - credits - withholding - estimated_payments
effective_tax_rate = total_tax_liability / stated_income_base
incremental_tax = strategy_tax_liability - baseline_tax_liability
after_tax_cash_effect = pretax_cash_effect - incremental_tax - implementation_cost
```

Show marginal rate for the next relevant unit of income and effective rate as total
tax divided by the stated income base. Do not apply a headline bracket to all income.

## Validation and reconciliation

- Reconcile modeled income and deductible expenses to the selected ledger scope;
  list excluded, ambiguous, and unsupported items.
- Test phase-ins, phase-outs, interactions, caps, and eligibility instead of adding
  isolated benefits independently.
- Confirm payment dates and reserve sufficiency under a downside income case.
- Recompute the full schedule after each material choice and reconcile incremental
  tax, payments, basis, and carryforwards to the baseline.

## Scenario interpretation and limitations

Model only choices available under the sourced rules: income/expense timing,
retirement or benefit contributions, deduction/credit eligibility, withholding and
estimated-payment adjustments, entity election and owner compensation, capital-gain
realization or loss harvesting, and charitable or business expenditure timing.
For an entity comparison, include payroll taxes, benefits, compliance/admin cost,
reasonable compensation assumptions, distribution treatment, and state/local effects.

Compare current-year tax, multi-year tax, cash timing, implementation cost,
liquidity, reversibility, and documentation burden. A deferral is not automatically
a permanent saving. Preserve loss, credit, and basis carryforwards across years.

Compare baseline, timing, entity/compensation, contribution, investment-lot, and
downside-income cases only when the sourced rules make them available. Tax law,
facts, elections, documentation, reasonable compensation, state/local interaction,
and future income can change the result; do not extrapolate static rates or treat
an educational model as a filed return.

## Evidence-bearing output requirements

Present jurisdiction/year/status/entity scope, official-rule citations, reconciled
income and deduction schedule, baseline liability/payment/reserve schedule, ranked
alternatives, incremental tax and after-tax cash, multi-year/timing effects,
implementation dates, elections/forms, required records, unresolved classifications,
and professional-review questions. Every claimed amount traces to recorded evidence
or a labeled assumption and formula.
