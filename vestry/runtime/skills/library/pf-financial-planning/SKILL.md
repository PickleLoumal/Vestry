---
name: pf-financial-planning
display_name: Financial planning
domain: personal_finance
version: "8"
priority: 72
description: "Develop a wealth strategy connecting the user's earning capacity, financial resources, risks and life goals through funded choices."
when_to_use: "Use for comprehensive financial analysis, household or owner-operated-business planning, cash forecasts, budgets, reserves and goal funding."
allowed_tools:
  - market_fx_rates
  - web_search
  - analysis_exec
  - analysis_write
---

# Financial planning

Before applying this Skill, call `Skill` again with
`{"skill":"pf-financial-planning","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Use existing VQL domain results for diagnosis. Calculate new comparisons and
proposed financial choices with `ledger_client` in `analysis_exec`. Link fields through
`reference(cell)` or named relations. Read configured thresholds from their
domain relations. Declare proposed choices and external premises as
`Program.inputs`; calculate their comparisons and consequences with
`Program.metrics` and relation operations. Expose the assumptions and decision
outputs as named result fields, carrying their units, periods and scenarios.

For example, this evaluates an illustrative spending choice against observed
cash flow in one query:

```python
import ledger_client as lc

model = lc.query(lc.Program(
    queries=[lc.Query(name="health", domain="financial", view="health")],
    inputs=[lc.AssumptionInput(
        name="saving", kind="assumption", value="500", unit="HKD/month",
        label="Proposed monthly spending reduction", scenario_id="lower_spending",
    )],
    metrics=[lc.Metric(
        name="surplus", expression="health.avg_monthly_net_flow + saving",
    )],
    outputs=["saving", "surplus"],
))
for name, table in model["items"].items():
    print(name, table["meaning"])
    print([{field: row[field] for field in table["default_columns"]}
           for row in table["rows"]])
```

Inspect the relation's selected columns, as above. Select further fields through
VQL Views as the analysis needs them. Each cell prints its value, unit and source
reference together. The same cells serve inspection and the
report: `f"Monthly surplus: {lc.scalar(model['items']['surplus'], 'value')}"`.
Their emitted Markdown can be used directly in the final answer. Result
references insert whole tables. `.value` is the raw machine value for data
interchange; the cell itself is the source-bearing representation for analysis.

Develop the interpretation, alternatives and recommendations in your own prose.
Use the same scenario's named assumptions and outputs when explaining its
trade-offs and actions.
Use current official sources for external rules, products and market assumptions.
Analysis produces a recommendation or sourced artifact; ledger changes follow
the user's requested action through the command interface.
