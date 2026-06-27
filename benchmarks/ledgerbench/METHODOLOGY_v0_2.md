# Vestry LedgerBench v0.2 Methodology

LedgerBench is an architecture benchmark, not a generic AI answer-quality test. It evaluates whether a system can translate a natural-language personal-finance intent into an auditable, executable, and validated ledger state change.

## Architecture Arms

Main arms:

- Vestry Native Ledger Runtime
- Excel/Sheets + MCP Tool Mediation
- Generic AI + Plaid-like Connectors
- RAG over Transaction Database
- Auto-categorization Accounting App

Vestry ablations:

- No Guardian trace
- No memory partition
- No account roles
- No typed tool contracts

Hugging Face / Inspect AI / LightEval are model-layer eval tools. They are useful for LLM backend comparison but are intentionally not mixed into the ledger-runtime architecture claim.

## Data

v0.2 uses the Vestry demo account seed data, not production user ledger rows.

- Source: `scripts/seed_demo_daily_life.py`
- Output directory: `outputs/ledgerbench/v0_2_demo_run/`
- Attempts: 810
- Tasks: 18
- Repeats per task-arm: 5
- Main architecture arms: 5
- Vestry ablation arms: 4

## Metrics

Primary metrics:

- Final Ledger State Accuracy
- Task-Level Accuracy
- Critical Error Rate
- Execution Validity Rate
- Cost per Correct Executed Decision

Supporting metrics:

- Schema Validity Rate
- Context Recall
- Context Precision
- Pass@k
- Consistency@k
- Manual Intervention Rate

## Statistical Design

v0.2 reports both attempt-level and task-level results. Attempt-level data is retained for reliability analysis, but headline interpretation uses task-level accuracy and cluster bootstrap intervals because repeated attempts under the same task are not fully independent.

Paired comparisons use the same task/repeat key across systems and report:

- paired attempt differences
- exact sign test p-values
- task-level accuracy differences
- cluster bootstrap confidence intervals
- task-level perfect-pass comparisons

## Anti-Overfitting Controls

v0.2 fixes the v0.1 Native fact-oracle issue:

- Native no longer reports `set(task.required_facts)` as its measured fact set.
- `facts_seen` is extracted from the actual constructed context payload.
- The validator is arm-blind: it receives the task, ledger state, and proposal, not a system-specific scoring path.
- Raw JSONL records are preserved for every attempt.
- Holdout and adversarial splits are included.
- Ablation arms test whether Vestry components materially affect outcomes.

## Result Boundary

v0.2 supports a controlled demo-ledger claim:

> Vestry's native ledger runtime produces more reliable executable financial state changes than spreadsheet/tool, connector-only, and auto-categorization style architectures under controlled demo-ledger conditions.

The v0.2 architecture arms are simulations of those access patterns. They do
not start a real MCP server, read a real Excel workbook, query a real vector
index, or call a live Plaid-style API. They are useful for locking the task
set, facts, validator, metrics, and failure taxonomy before a live integration
run.

v0.2 does not yet support:

- market-wide claims about all real user ledgers
- real integration claims about MCP, Excel, Plaid, Finverse, SGFinDex, Chroma, FAISS, or pgvector
- vendor-certified competitor product measurements
- a claim that 100% demo accuracy proves zero overfitting
- a claim that model capability differences equal architecture differences
- statistically strong superiority over RAG; the RAG comparison remains `share_with_caveats`

Next version requirements:

- at least three independent tasks per high-priority BP claim
- independently authored hidden holdout tasks
- locked scoring module separated from the runner
- separately run model-layer evals when comparing LLM backends
- a real-infra benchmark arm set: native typed tools, XLSX/CSV through MCP, mock Plaid-style HTTP API, and Chroma/pgvector retrieval
