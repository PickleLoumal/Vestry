---
name: pf-financial-planning
display_name: Financial planning
domain: personal_finance
version: "10"
priority: 72
description: "Develop a wealth strategy connecting the user's earning capacity, financial resources, risks and life goals through funded choices."
when_to_use: "Use for a multi-period financial plan connecting reserves, budgets and funded goals. Single-period household ledger forecasts use pf-finance-manager."
allowed_tools:
  - market_fx_rates
  - web_search
  - vql_query
  - vql_describe
---

# Financial planning

Before applying this Skill, call `Skill` again with
`{"skill":"pf-financial-planning","resource":"domain-method.md"}`. The
companion domain method is mandatory for method selection, calculations,
validation, and interpretation.

Use `vql_query` for financial observations and scenario calculations. Read
configured thresholds from their domain relations. Declare external premises and
proposed choices as named inputs carrying their units, periods and scenario IDs.
Select published outputs and use their evidence links when reporting results.

For example, evaluate a monthly spending reduction against observed cash flow:

```json
{"program":{
  "queries":[{"name":"health","domain":"financial","view":"health"}],
  "inputs":[{"name":"saving","kind":"assumption","value":"500","unit":"HKD/month",
             "label":"Proposed monthly spending reduction","scenario_id":"lower_spending"}],
  "metrics":[{"name":"surplus","expression":"health.avg_monthly_net_flow + saving"}],
  "outputs":["saving","surplus"]
}}
```

Develop the interpretation, alternatives and recommendations in your own prose.
Use the same scenario's named assumptions and outputs when explaining its
trade-offs and actions.
Use current official sources for external rules, products and market assumptions.
Analysis produces a recommendation or sourced artifact; ledger changes follow
the user's requested action through the command interface.
