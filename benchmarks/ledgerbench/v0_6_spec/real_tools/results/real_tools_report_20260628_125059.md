# LedgerBench v0.6 — Real-Tools Native Arm (20260628_125059)

Native arm = the **real** Vestry production pipeline (`GraphRuntimeService.invoke`) with the **real** tool registry (`create_tool_registry`), executed against the seeded PostgreSQL demo ledger (627 txns). No custom benchmark tools.

| qid | difficulty | #tools (mean) | in_tok | out_tok | total_tok | latency_s | completed |
|---|---|---:|---:|---:|---:|---:|---|
| L1_dining_total | easy | 0.0 | 68588 | 220 | 68808 | 24.9 | yes |
| L2_cashflow | medium | 0.0 | 106185 | 1146 | 107331 | 45.2 | yes |
| L3_budget_diag | medium-hard | 0.0 | 87924 | 666 | 88590 | 36.9 | yes |
| L4_full_analysis | hard | 0.0 | 214704 | 2981 | 217685 | 84.3 | yes |

## Tools actually invoked per question

- **L1_dining_total** (easy): `[]`
- **L2_cashflow** (medium): `[]`
- **L3_budget_diag** (medium-hard): `[]`
- **L4_full_analysis** (hard): `[]`
