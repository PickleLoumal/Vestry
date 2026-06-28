# LedgerBench v0.6 — Real-Tools Native Arm (20260628_125646)

Native arm = the **real** Vestry production pipeline (`GraphRuntimeService.invoke`) with the **real** tool registry (`create_tool_registry`), executed against the seeded PostgreSQL demo ledger (627 txns). No custom benchmark tools.

| qid | difficulty | #tools (mean) | in_tok | out_tok | total_tok | latency_s | completed |
|---|---|---:|---:|---:|---:|---:|---|
| L1_dining_total | easy | 3.0 | 90530 | 223 | 90753 | 27.5 | yes |
| L2_cashflow | medium | 6.0 | 129908 | 1236 | 131144 | 47.7 | yes |
| L3_budget_diag | medium-hard | 5.0 | 90568 | 965 | 91533 | 38.3 | yes |
| L4_full_analysis | hard | 10.0 | 123692 | 3279 | 126971 | 72.9 | yes |

## Tools actually invoked per question

- **L1_dining_total** (easy): `['Skill', 'Skill', 'quant_get_expenses']`
- **L2_cashflow** (medium): `['Skill', 'Skill', 'quant_get_cashflow', 'quant_get_income', 'quant_get_expenses', 'quant_get_expenses']`
- **L3_budget_diag** (medium-hard): `['Skill', 'Skill', 'budget_get_plan', 'quant_get_expenses', 'quant_get_budget_diagnostics']`
- **L4_full_analysis** (hard): `['Skill', 'Skill', 'Skill', 'Skill', 'quant_get_balance', 'quant_deep_scan', 'quant_get_cashflow', 'quant_get_expenses', 'quant_get_income', 'quant_get_budget_diagnostics']`
