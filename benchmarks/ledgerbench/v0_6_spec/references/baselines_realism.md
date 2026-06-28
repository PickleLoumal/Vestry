# Baseline Realism & Steelman Protocol

Companion to [`../METHODOLOGY_v0_6.md`](../METHODOLOGY_v0_6.md). A comparison is only meaningful
if the competitor arms are implemented at their **strongest honest form**. A benchmark that wins
against deliberately weak baselines proves nothing. This document fixes what "real baseline"
means for each arm and how steelmanning is audited.

---

## 1. Principle: steelman, not strawman

For every competitor arm we implement the version a competent engineer who *believed in that
architecture* would build. The native arm gets no implementation effort the competitors don't,
and the competitors are tuned to their honest best before any comparison is locked.

---

## 2. Reusable real-infra components (audited as existing)

A readonly subagent audit confirmed `live_ai_real_infra_benchmark.py` already contains real
(non-mocked-at-the-wrong-layer) infrastructure we reuse:

| Component | Reuse | Source |
|---|---|---|
| `LedgerFixtureStore` | Export frozen file fixtures for the oracle & all arms | `benchmarks/ledgerbench/live_ai_real_infra_benchmark.py` |
| `SpreadsheetMCPRuntime` (FastMCP) | Real MCP server backing `spreadsheet_mcp` arm | same |
| `ConnectorHttpRuntime` (Plaid-like mock) | Real HTTP connector backing `connector_api` arm | same |
| `RealChromaRagRunner` (Chroma) | Real vector store backing `rag_transactions` arm | same |
| v0.5 statistics block | Starting point for the SAP harness (then replaced by GLMM) | `live_ai_v0_5_benchmark.py` |

These are kept. What is **discarded**: the v0.5 context builders (`_native/_spreadsheet/
_connector/_rag`) with their gold-fact injection and `.discard()` deletions, and the
`validate_live_proposal` substring/alias/any-match validator.

---

## 3. Per-arm steelman specification

### 3.1 `vestry_native`
- Typed read tools + typed operation schema with invariant enforcement, exactly as the product
  exposes them — no extra gold facts injected (the v0.5 `task_scoped_facts` / `authority_facts`
  gold injection is removed).

### 3.2 `spreadsheet_mcp`
- Real FastMCP server exposing the same underlying ledger as a spreadsheet (cells/ranges,
  formula-style reads). Steelman: provide the tabular operations a power spreadsheet user would
  have (lookup, aggregation), not a crippled read-only dump.

### 3.3 `connector_api`
- Real HTTP mock of a Plaid-like normalized-transactions connector. Steelman: the *normalized*
  schema a real connector returns, with its genuine fields — not an artificially blanked schema.
  Where the connector schema genuinely lacks a field (e.g. manual asset valuation), that is an
  **authentic architectural limitation** surfaced under `differential_access` and documented as a
  finding — never a per-task deletion to manufacture failure.

### 3.4 `rag_transactions` — **real semantic embeddings (mandatory fix)**
- v0.x used `HashEmbeddingFunction` (deterministic hash) — a fake that makes RAG look worse than
  any real RAG system. **Banned.**
- v0.6 uses the production **`VoyageEmbeddingFunction`** (`vestry/infrastructure/rag/
  embeddings.py`), configured via existing `voyage_api_key` / `voyage_model` settings
  (`vestry/config.py`).
- Steelman: tune chunking, top-k, and reranking to a competent honest configuration on the **dev**
  split (never the holdout), and freeze before the confirmatory run. The retrieval config is
  recorded in the datasheet so the RAG baseline cannot later be dismissed as "obviously
  under-built."

---

## 4. Symmetry audit (anti-injection)

Before freeze, a checklist is run (and recorded in the datasheet / Stage 2.5):

- [ ] No context builder imports the gold module / answer key / target numbers / alias lists.
- [ ] No arm receives pre-extracted gold facts the others don't.
- [ ] No `.discard()` / field deletion that targets only competitor arms.
- [ ] Effort ceilings (max tool calls, retrieval depth) are equal and logged as covariates.
- [ ] System/task prompt scaffolds are byte-identical across arms except the transport section.
- [ ] RAG uses Voyage, not hash embeddings.
- [ ] Each arm's `differential_access` friction is produced by its real implementation, not by
      author edits per task.

Any unchecked box blocks the run.

---

## 5. Reachability is measured, not assumed

For each task×arm×regime, the harness logs **what the arm could actually reach** through its real
transport (retrieved chunks, connector fields, MCP cells). This produces an auditable reachability
record that (a) backs the `differential_access` friction claims with evidence and (b) lets the
analyst confirm `equal_access` truly delivered parity. Context-recall metrics are computed from
this record vs the reachable corpus — **never** from the gold answer.

---

## 6. What this buys the claim

If, after all of the above, `vestry_native` still wins under `equal_access` on the holdout with
the controls behaving correctly, the result cannot be dismissed as "you rigged the baselines" —
because the baselines are real, steelmanned, embeddings are real, and the friction is authentic.
That is the entire point of this document.
