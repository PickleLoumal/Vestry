# Vestry Project Structure

*Last scanned: 2026-04-02T15:37:55Z*  
*Git history cross-checked: 2026-04-02 against `git log --after=2026-03-16`.*

High-level map of the **Vestry** repo: dual-core architecture (PostgreSQL ledger + LangGraph / multi-agent reasoning), Clean Architecture on the backend, and a **pages + components + shared** web client (Feature-Sliced Design is aspirational, not strict).

## Backend (`vestry/`)

### Domain layer (`domain/`)

- **`entities/`**: core finance types — `Transaction`, `Asset`, `Portfolio`, `PiggyBank`, cash-flow models; single source of truth for domain shapes used upward by application and agents.
- **`interfaces/`**: protocols for orchestration, agents, repositories, and external clients (`IOrchestrator`, `IPipelineService`, repository and market/LLM interfaces). Surface is still narrower than the concrete ledger/repository API in places.
- **`identity/`**: markdown identity/docs adjacent to domain; not runtime code.
- **`health.py`**: health and degradation contracts.

### Application layer (`application/`)

- **`services/analysis.py`**: analysis entry used by agent-facing routes and orchestration wiring.
- **`services/pipeline.py`**: historical / compatibility path for streamed AI runtime, reference capture, entity extraction, success-case learning, session persistence — coexists with LangGraph-first runtime in `runtime/`.
- **`services/session_history.py`**: session assembly, titles, and history contracts for chat.
- **`services/chat_service` consumers**: chat streaming is wired through `runtime/chat_service.py` + DI (`get_langgraph_chat_service`); pipeline remains the deeper compatibility layer.
- **`services/transaction_parse.py`**: natural-language bookkeeping and parse flow.
- **`services/transaction_write.py`**: write-side orchestration for transactions (validation, ledger integration).
- **`services/references.py`**, **`reference_parser.py`**: provenance and reference normalization.
- **`services/facts.py`**: shared fact assembly for agents / quant surfaces.
- **`services/proposals.py`**, **`proposals_store.py`**: ledger proposal records and persistence for human-in-the-loop decisions.
- **`services/installments.py`**, **`recurring_journal.py`**, **`journal.py`**: installment lifecycle, recurring journal automation, journal semantics.
- **`services/habit.py`**: recurring-finance / behavioral logic.
- **`admin/`**: operator-only flows — `reset_ledger.py`, `import_cookie.py`, `diag.py` (admin router, destructive/diagnostic).

### Runtime package (`runtime/`) — LangGraph-first streaming

- **`contracts.py`**: **authoritative runtime event model** for LangGraph streaming (phases, tool call/result, permissions, verification, artifacts, retrieval, provenance). Intentionally separated from legacy presentation `streaming` schemas where types diverge.
- **`graph_service.py`**: `GraphRuntimeService` — compiles/runs the LangGraph app, maps graph state to `RuntimeStreamEvent` frames, handles run lifecycle/errors.
- **`chat_service.py`**: `LangGraphChatService` — session-aware chat orchestration over `GraphRuntimeService`; primary dependency for `presentation/routers/agents.py` SSE endpoints (`/analyze/sse`, tool-permission resolution streams).
- **`__init__.py`**: re-exports public contract types for routers and clients.

### Infrastructure layer (`infrastructure/`)

- **`clients/`**: LLM and provider adapters — `llm.py` plus **Responses-API-style** clients (`gemini_responses.py`, `xai_responses.py`, `deepseek_responses.py`), shared `responses_types.py`; market/search and LangChain-related wiring as needed.
- **`rag/`**: `RagStore`, `KnowledgeStore`, `MemoryService`, digest pipeline, `entity_extractor.py`, `loaders/`, tiered memory models.
- **`repositories/`**: **stub only** (`__init__.py`); live persistence lives under `ledger/repositories/`.

### Presentation layer (`presentation/`)

- **`app.py`**: FastAPI factory — routers, middleware, telemetry/logging, OpenAPI, startup hooks (ledger prewarm, background tasks such as subscription auto-post where configured).
- **`routers/`**: `health`, `admin`, `agents`, `transactions`, `accounts`, `categories`, `budgets`, `subscriptions`, `installments`, `piggy_banks`, `ledgers`, `quant`, `market`, `context`.
- **`schemas/`**: Pydantic DTOs per domain area, agent/chat payloads, streaming/OpenAPI helpers, `registry.py` where relevant.
- **`dependencies/`**: auth (`auth.py`), cached provider graph — **composition root** in `providers.py` (agents, tools, memory, RAG, `LangGraphChatService`, `GraphRuntimeService`, ledger services).

### Agents (`agents/`)

- **`scout/`**: research, tools, web/market inputs, memory/context helpers; `facts.py` for structured scout outputs.
- **`quant/`**: ledger analytics, engines under `engines/` (e.g. `cashflow.py`), `facts.py`, `engine_facts.py`, `tools.py`, `agent.py`.
- **`guardian/`**: verification — `verification.py`, `ground_truth.py`, `calc.py`, rulesets, adversarial checks on strategist/orchestrator claims.
- **`strategist/`**: final synthesis, formatters, markdown output assembly.
- **`ledger/`**: **`tools.py`**, package init — ledger-facing tool surface and **`proposal_runtime_context`** for proposal flows tied into agents router.

### Orchestrator (`orchestrator/`)

- **`agent.py`**, **`models.py`**, **`tools.py`**: core orchestration models and tool registration.
- **`langgraph/`**: **`graph.py`** (`LangGraphApp`), **`nodes.py`**, **`state.py`**, **`types.py`**; **`providers/`** (xAI, Gemini, base registry); **`retrieval/`** (provenance-aware retrieval service and types).
- **Tool execution stack**: `tool_contract.py`, `tool_pool.py`, `tool_scheduler.py`, `tool_policy.py`, `tool_search.py`, `tool_result_store.py`, `tool_runtime_handlers.py`, `tool_runtime_state.py`, `tool_display.py` — permissioning, scheduling, display payloads, and result materialization for the graph.
- **`responses_loop.py`**: provider loop integration for responses-style APIs.
- **`citation_normalizer.py`**: citation cleanup for streamed answers.
- **`prompts/`**: orchestrator runtime prompts (parallel to `vestry/prompts/` registry).

### Ledger subsystem (`ledger/`)

- **`db.py`**: async SQLAlchemy engine/session lifecycle, health.
- **`models.py`**: accounts, categories, transactions, budgets, subscriptions, installments, piggy banks, journal/installment flags, events, etc.
- **Multi-currency / FX**: base-currency SSOT, unified FX, journal write cutover, and analytics rebuilt land in ledger + migrations after 2026-03-17 (e.g. `2231856`, Alembic **0005**); `repositories/fx.py` feeds aggregates and reporting.
- **`repositories/base.py`**: canonical-ledger resolution; **single-ledger** semantics.
- **`repositories/`**: `transaction`, `account`, `category`, `budget`, `subscription`, `installment`, `installment_confirmation`, `piggy_bank`, `ledger`, `analytics`, `fx`, etc. — **primary persistence boundary** for CRUD and SQL analytics.
- **`reconcile.py`**: reconciliation helpers.

### Prompts (`prompts/` — registry & agent trees)

- **`registry.py`**, **`assembler.py`**, **`date_header.py`**.
- **`orchestrator/`**, **`scout/`**, **`guardian/`**, **`strategist/`** (including **`strategist/skills/`** e.g. fact-citation skill assets).
- **`shared/`**: **`rules/`** (citation rules), **`persona/`**, **`skills/`**.

### Supporting backend modules

- **`config.py`**: Pydantic settings.
- **`logging.py`**: structured logging bootstrap.
- **`utils/`**: tracing, citation helpers, shared utilities.
- **`cli/`**: Python Typer/Textual CLI and TUI (`tui/`, `widgets/`) calling application/ledger internals directly.

**Note:** There is no in-tree `vestry/mcp_servers/` package; MCP integrations, if used, live outside this namespace or in tooling config.

---

## Frontend (`frontend/src/`)

### Entry and shell

- **`main.tsx`**: Vite/React entry.
- **`App.tsx`**: **live shell** — `QueryClientProvider`, `BrowserRouter`, route table, single **`GlobalNav`**, `useMarketData` owner for non-landing routes.
- **`app/`**, **`app/providers/`**: thin provider re-exports; `app/index.tsx` may lag the live route table — treat **`App.tsx`** as source of truth for routing.

### Pages (`pages/`)

- **`landing/`**: marketing home (`/`).
- **`quant/`**: quantitative dashboard (`/quant`).
- **`ChatPage/`**: streamed chat, sessions, verification UI, wealth sidebar (`/chat`); implementation is modular (`useAgentAnalyzeStream`, `chatPageReducer`, `chatStreamUtils`, Vitest coverage) rather than a single monolithic component.
- **`RuntimeInspectorPage/`**: developer-oriented runtime/stream inspection (`/chat/runtime-inspector`).
- **`TransactionsPage/`**: journal, quick-add, tag-driven history (`/transactions`).
- **`InstallmentsPage/`**: installment management (`/installments`).
- **`SavingsPage/`**: piggy banks (`/savings`).
- **`SubscriptionsPage/`**: recurring expenses (`/subscriptions`).
- **`LedgerSettingsPage/`**: accounts/categories/canonical ledger settings (`/settings/ledger`).
- **`ChangelogPage/`**: release notes (`/changelog`).

### Components-first layout (`components/`)

- **`transactions/`**, **`subscriptions/`**, **`savings/`**, **`installments/`**, **`dashboard/`** — feature-scoped UI, local hooks/types where used.
- **`widgets/`**: markdown, citations, structured document / transcript renderers, cross-cutting chat blocks.
- **`ui/`**: primitives and chrome including **`GlobalNav`**.
- **`layout/`**, **`common/`**, **`contracts/`**, **`core/`**: shared or legacy boundaries.
- **`landing/`**: landing-specific blocks.

### Shared infrastructure

- **`shared/api/`**: OpenAPI/Orval outputs — `schema.ts`, `openapi.json`, `fetcher.ts`, `runtime.ts`, `streaming.ts`, **`generated/`** (models, zod, endpoints). Regenerate via `just codegen-offline` / `npm run codegen` per `CLAUDE.md`.
- **`hooks/`**: e.g. `useMarketData`, stream hooks for chat.
- **`lib/`**: utilities (`utils.ts`, etc.).
- **`types/`**, **`test/`**, **`assets/`**: typings, Vitest, static assets.

### FSD divergence (explicit)

The tree is **`pages + components + shared + hooks + lib`**, not strict Feature-Sliced `widgets/features/entities`. **`GlobalNav`** remains in shell but may import chat-adjacent UI — a known boundary tension documented for contributors.

---

## Supporting top-level directories

### Clients and surfaces

- **`packages/cli/`**: TypeScript **Ink** CLI — `src/index.tsx`, `commands/*` (account, budget, category, diag, import, installment, ledger, piggy, reset, **runtime**, subscription, tx, auth), `api/client.ts`, **`headless.ts`** for non-TTY use.
- **`desktop/`**: **scaffold** (`package.json`, `tsconfig.json`) for a future Electron/desktop shell — not yet a full app tree in-repo.
- **`ios/Vestry/`**: SwiftUI client with `Features/` for **Dashboard**, **Chat**, **Transactions**, **Subscriptions**, **PiggyBanks**, **Categories**, **Budgets**, **Accounts**, and **Settings**, plus `Services/`, `Models/`, `Navigation/`, and `Core/`.
- Detached root **`app.tsx`**, root **`components/`**, root **`package.json`**: experimental/sandbox — **not** the production Vite app under `frontend/`.

### Data, migrations, tests, docs

- **`alembic/`**: migrations; notable heads include single-ledger consolidation and follow-ons:
  - `20260212_0001_create_ledger_schema.py`
  - `20260316_0002_enhance_installments.py`
  - `20260316_0003_consolidate_single_ledger.py`
  - `20260316_0004_add_installment_frequency_and_confirmations.py`
  - `20260317_0005_add_journal_ledger_foundation.py`
  - `20260320_0006_add_transaction_and_installment_exclusion_flags.py`
- **`scripts/`**: operator and maintenance helpers — OpenAPI export, Langfuse prompt sync, Docker helpers, ledger verification, data cleanup/migration, SQL/test utilities.
- **`tests/`**: pytest suite — routers, agents, ledger SQL, CLI, frontend API contracts, single-ledger and tag semantics.
- **`docs/`**, **`second_brain/`**, **`second_brain_site/`**, **`mkdocs.yml`**: documentation pipeline.
- **`data/`**: local mutable artifacts — notably `chroma_db/` (vector store state), `imports/`, and `tool_results/` (persisted tool-result payloads emitted by the newer tool runtime).

---

## Key files

| Path | Role |
|------|------|
| `vestry/presentation/app.py` | FastAPI application factory |
| `vestry/presentation/dependencies/providers.py` | DI composition root |
| `vestry/runtime/contracts.py` | LangGraph-first runtime event schemas |
| `vestry/runtime/graph_service.py` | Graph execution → stream events |
| `vestry/runtime/chat_service.py` | Chat SSE over graph runtime |
| `vestry/presentation/routers/agents.py` | Chat/analyze SSE, proposals, tool permissions |
| `vestry/orchestrator/langgraph/graph.py` | LangGraph app assembly |
| `vestry/application/services/pipeline.py` | Legacy/compatibility AI pipeline services |
| `vestry/ledger/repositories/base.py` | Canonical single-ledger resolution |
| `vestry/ledger/repositories/transaction.py` | Transaction CRUD, tags, history |
| `alembic/versions/20260316_0003_consolidate_single_ledger.py` | Irreversible multi-ledger → single ledger |
| `frontend/src/main.tsx` | Web app entry |
| `frontend/src/App.tsx` | Router, providers, GlobalNav, routes |
| `frontend/src/shared/api/runtime.ts` | API base URL and auth token resolution |
| `packages/cli/src/index.tsx` | Packaged `vestry` CLI entry |
| `vestry/cli/entry.py` | Python CLI/TUI entry |
| `pyproject.toml` | Python project metadata and deps |
| `frontend/package.json` | Frontend tooling and codegen scripts |
| `justfile` | Dev/test/docker tasks |
| `config/.env.local` | Local secrets and env; repo `.gitignore` ignores `config/` (2026-03-27), so rely on a private copy or template — see `CLAUDE.md` / team conventions |

---

## Primary data and AI paths

1. **Chat / analyze (LangGraph-first)**  
   `presentation/routers/agents.py` → `LangGraphChatService` → `GraphRuntimeService` → `orchestrator/langgraph/*` + `agents/*` + `infrastructure/rag/*` + `ledger` tools as invoked.

2. **CRUD / reporting**  
   `presentation/routers/*` → `ledger/repositories/*` → PostgreSQL (often **direct** repository construction; application layer not always interposed).

3. **Single-ledger semantics**  
   Operational ledger is canonical per `ledger/repositories/base.py`; historical multi-ledger identity is expressed via **transaction tags**, not parallel active ledgers.

---

## Structural notes and risks

- **Clean Architecture is partial**: many CRUD routers construct ledger repositories directly; some code still reaches `presentation.schemas` from lower layers.
- **Two streaming schema families**: `runtime.contracts` (preferred for new LangGraph paths) vs older presentation streaming types — align codegen and frontend consumers when touching SSE payloads.
- **Dual CLIs**: `packages/cli` (HTTP/OpenAPI) vs `vestry/cli` (in-process). Both are supported; contributors should pick by integration target.
- **Frontend layering**: components-first with mixed data access (generated hooks, feature `api.ts`, raw streaming). `RuntimeInspectorPage` reflects tooling for debugging the new runtime path.
- **`infrastructure/repositories`**: non-repository; avoid placing new persistence code there.

---

## Recent changes (since prior structure scan)

- **`vestry/runtime/`** — **LangGraph-first** streaming boundary (`contracts`, `GraphRuntimeService`, `LangGraphChatService`), wired through **`agents` router** and **`providers.py`** (see `9c07a38`, `230f5bd`, follow-on runtime fixes).
- **Orchestrator** — **responses-native** loop (`4652f24`), **tool pool / scheduler / policy / result store** (`cb2da58`, `2de8bf0`, `3fab200`), **langgraph** providers + retrieval, **citation normalizer** (`1da4179`); types flow to OpenAPI/generated clients and persisted tool artifacts now appear under `data/tool_results/`.
- **Guardian** — verification unified across graph and chat UI (`92a3698`).
- **Application** — **session titles / history** (`d54e974`), **proposals** (`4652f24`), **facts**, journal/installment services, **reference parser**; **`pipeline.py`** remains a compatibility layer beside LangGraph.
- **`agents/ledger/`** — proposal runtime context and ledger tools for approval flows.
- **Infrastructure** — **DeepSeek** Responses adapter and reasoning payloads (`c0d4e77`, UI in `d93fd3a`).
- **Frontend** — **ChatPage** split into hooks/reducer/tests (`80beadc`); **RuntimeInspectorPage**; transactions **month navigation / period deltas** (`0231aa5`); subscriptions visual pass (`9ae7c73`); **`config/`** untracked (`c8cf16e`).
- **Ledger / Alembic** — multi-currency journal SSOT + FX (**0005**, `2231856`); **exclusion flags** + importer work (**0006**, `87a47c0`); base-currency aggregates / transfers (`f61865a`).
- **`desktop/`** — Electron workspace scaffold (`904016c`).

### Commit history alignment (after 2026-03-16)

Cross-check with:

`git log --after=2026-03-16 --oneline`

| Theme | Example commit(s) | Covered in this doc |
|--------|-------------------|---------------------|
| Multi-currency journal, FX SSOT | `2231856` | Ledger, Alembic **0005** |
| Responses orchestrator + proposals | `4652f24` | Application proposals, `agents/ledger`, runtime |
| Streaming / Strategist SSE evolution | `528c85e`, `0848b9f` | `runtime/contracts`, orchestrator |
| LangGraph hard-cut, SSE analyze | `9c07a38`, `230f5bd` | `runtime/*`, `langgraph/*`, `agents.py` |
| Session titles, chat shell | `d54e974`, `8f69229` | `session_history`, ChatPage |
| ChatPage modularization | `80beadc` | ChatPage hooks/reducer/tests |
| Guardian ↔ UI verification | `92a3698` | Guardian, runtime verification events |
| Tool system PR1–PR7 | `cb2da58`, `2de8bf0`, `3fab200` | `orchestrator/tool_*` |
| Citations | `1da4179` | `citation_normalizer.py` |
| Transactions journal UX | `0231aa5`, `eb0cc83` | TransactionsPage |
| Exclusion flags, importer | `87a47c0` | Alembic **0006**, admin import |
| Desktop scaffold | `904016c` | `desktop/` |

No commit after 2026-03-16 reverts the **LangGraph + `runtime/`** chat path or removes the **`orchestrator/langgraph`** tree; the map above remains the live stack.
