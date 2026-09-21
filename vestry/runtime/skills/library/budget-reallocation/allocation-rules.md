# Allocation Rules

## Category types

Do not classify categories by hard-coded names. Inspect the complete-month history in `analysis_exec`, then ask the user before treating any category as fixed.

- A possible fixed pattern has the same positive amount in every observed complete month. It is only a pattern, not a final fact.
- `sparse_observed`: one or fewer active months in the diagnostic window.
- `variable_observed`: spending varies across complete months.
- Unknown or newly created categories require a user question before strong budget treatment.

Any possible fixed pattern must be confirmed with the user before it receives fixed-category treatment.

## Floors and caps

- Confirmed fixed categories use the stable repeated amount as the floor unless the user explicitly changes it.
- Variable categories default to the P75 calculated from sufficient complete-month history. With only a short history, show the available observations and ask before applying a strong cap.
- Sparse categories must not be zeroed or materially cut without asking the user.
- Categories with anomalous peaks should be budgeted with an explicit buffer or cycle explanation, not by blindly annualizing a peak month.
- `budget_get_plan` is the authored allocation definition, not execution analysis or a category classifier. `budget_analyze_execution` describes the current month, while possible fixed treatment must come from complete-month history analysis plus user confirmation—never from category names.

## Distribution bounds

- P75 is the suggested target for normal recurring flexible spend.
- P90 is a reserve-planning bound; if the target is below P90, explain whether the uncovered amount belongs in buffer.
- P95 is tail-risk evidence and should not become the default target unless the user explicitly chooses a loose/risk-absorbing plan.
- High CV categories should not be permanently lifted to P90/P95 by default; use buffer unless the spending pattern is recurring.

## Sparse categories

If a category has `active_months <= 1` or all recent months are zero, ask the user before setting it to zero or materially reducing it.

## Three-tier totals

Use canonical income and category history together in `analysis_exec`:

- Loose: near executable history but trims clear excess.
- Balanced: aligns planned spending with average income and aims to stop net outflow.
- Tight: creates savings room and protects liquidity.
