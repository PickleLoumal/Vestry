# Vestry Project Structure

*Last scanned: 2026-07-22*

High-level map of the **Vestry** repo: dual-core architecture (PostgreSQL ledger + framework-free Vestry Loop reasoning), Clean Architecture on the backend, and a **pages + components + shared** web client (Feature-Sliced Design is aspirational, not strict).

## Backend (`vestry/`)

### Domain layer (`domain/`)

- **`entities/`**: core finance types — `Transaction`, `Asset`, `Portfolio`, `PiggyBank`, cash-flow models; single source of truth for domain shapes used upward by application and agents.
- **`interfaces/`**: specialist agent, transaction-repository, and external-client protocols (`IScoutAgent`, `IQuantAgent`, `IGuardianAgent`, `ITransactionRepository`, market/LLM interfaces). The public chat runtime contract lives in `runtime/`, not in a second domain streaming interface.
- **`identity/`**: markdown identity/docs adjacent to domain; not runtime code.
- **`health.py`**: health and degradation contracts.

### Application layer (`application/`)

- **`services/analysis.py`**: read-side analysis and session-history entry used by agent-facing routes.
- **`services/session_history.py`**: session assembly, titles, and history contracts for chat.
- Live chat execution is owned by `runtime/`; the application layer supplies
  domain services and read-side history rather than a second AI pipeline.
- **`services/transaction_parse.py`**: natural-language bookkeeping and parse flow.
- **`services/transaction_write.py`**: journal-backed transaction writes; **`resolve_expense_category_id`** validates expense categories by ledger + type. Categories are a **parent/child tree** (分类 → 子分类); postings may use **any depth**, not only deepest children. **`_resolve_category_id`** is shared by creates, updates, and recurring payloads.
- **`services/references.py`**, **`reference_parser.py`**: provenance and reference normalization.
- **`services/facts.py`**: shared fact assembly for agents / quant surfaces.
- **`services/proposals.py`**, **`proposals_store.py`**: ledger proposal records and persistence for human-in-the-loop decisions.
- **`services/installments.py`**, **`recurring_journal.py`**, **`journal.py`**: installment lifecycle, recurring journal automation, journal semantics.
- **`services/habit.py`**: recurring-finance / behavioral logic.
- **`admin/`**: operator-only flows — `reset_ledger.py`, `import_cookie.py`, `diag.py` (admin router, destructive/diagnostic).

### Runtime package (`runtime/`) — Vestry Loop and session execution

- **`loop/engine.py`**: `VestryLoop` — one cancellable turn task: combined route/skill prefetch, optional retrieval, model/tool execution, deterministic verification, final publication.
- **`loop/model_loop.py`**: `ModelToolLoop` — provider-native dynamic model → tools → model loop with frontier checkpoints, retries, permission continuation, and deterministic tool-result ordering.
- **`loop/context_assembly.py`**, **`loop/compaction.py`**: exact provider-input accounting and active-chain history assembly. Older completed tool turns project to their canonical user/final envelope; retained calls always keep strict call/output pairs.
- **`loop/event_stream.py`**, **`contracts.py`**: `RunEventEmitter` is the sole run-ID, gap-free sequence, and terminal owner over the authoritative runtime event contract.
- **`turn_coordinator.py`**: `TurnCoordinator` — admission, actor/ledger scopes, tool-permission continuation, interaction persistence, and post-turn work around `VestryLoop`.
- **`session_actor.py`**: resident `SessionActor` / `SessionManager`; serializes one active turn per session, persists structural events before WebSocket fan-out, replays after reconnect, and recovers durable continuations.
- **`durable_intent.py`**, **`permission_session.py`**, **`chat_run_events.py`**: checkpoint-before-publication, lease-based recovery, execute/replay/uncertain tool ledger, and append-only active-branch event history.
- **`providers/`**, **`retrieval/`**, **`post_turn/`**: provider registry/adapters, `ContextRetrievalService`, and `PostTurnMemoryExtractor`.
- **`json_types.py`**: dependency-neutral recursive JSON normalize/freeze/thaw contract for immutable snapshots and wire/persistence values.

### Infrastructure layer (`infrastructure/`)

- **`clients/`**: LLM and provider adapters — `llm.py` plus **Responses-API-style** clients (`gemini_responses.py`, `glm_responses.py`, `xai_sdk_responses.py`, `deepseek_responses.py`), shared `responses_types.py`; market/search wiring and `langchain-core` tool definitions where needed by Scout/Quant.
- **`rag/`**: `RagStore`, `KnowledgeStore`, `MemoryService`, digest pipeline, `entity_extractor.py`, `loaders/`, tiered memory models.
- **`repositories/`**: **stub only** (`__init__.py`); live persistence lives under `ledger/repositories/`.

### Presentation layer (`presentation/`)

- **`app.py`**: FastAPI factory — routers, middleware, telemetry/logging, OpenAPI, startup hooks (ledger prewarm, background tasks such as subscription auto-post where configured).
- **`routers/`**: `health`, `admin`, `agents`, `transactions`, `accounts`, `categories`, `budgets`, `subscriptions`, `installments`, `piggy_banks`, `ledgers`, `quant`, `market`, `context`.
- **`schemas/`**: Pydantic DTOs per domain area, agent/chat payloads, streaming/OpenAPI helpers, `registry.py` where relevant.
- **`dependencies/`**: auth (`auth.py`) and the cached **composition root** in `providers.py`: `get_provider_registry`, `get_context_retrieval_service`, `get_vestry_loop`, `get_turn_coordinator`, session manager, agents, tools, memory/RAG, and ledger services. **`get_bookkeeping_schema_provider`** injects category lines for the model using **all** `full_path` / `name` rows (no `is_leaf` filter) so parent and child categories appear in the bookkeeping snippet.

### Agents (`agents/`)

- **`scout/`**: research, tools, web/market inputs, memory/context helpers; `facts.py` for structured scout outputs.
- **`quant/`**: ledger analytics, engines under `engines/` (e.g. `cashflow.py`), `facts.py`, `engine_facts.py`, `tools.py`, `agent.py`.
- **`guardian/`**: verification — `verification.py`, `ground_truth.py`, `calc.py`, rulesets, adversarial checks on strategist/orchestrator claims.
- **`strategist/`**: final synthesis, formatters, markdown output assembly.
- **`ledger/`**: **`tools.py`** — ledger-facing tools and **`proposal_runtime_context`** for proposal flows. **`_match_category_reference`** resolves category names/paths against **all** typed categories (not restricted to `is_leaf`), matching hierarchical display paths. **`_resolve_transaction_references`** returns structured resolution tuples and populates **`revision.details`** for richer proposal/table display in chat.

### Orchestrator (`orchestrator/`)

- **`models.py`**, **`tools/`**: provider-independent orchestration models, tool definitions, registry, handlers, and model projections.
- **Tool execution stack**: `tool_contract.py`, `tool_pool.py`, `tool_scheduler.py`, `tool_policy.py`, `tool_search.py`, `tool_result_store.py`, `tool_runtime_handlers.py`, `tool_runtime_state.py`, `tool_display.py` — request-scoped exposure, permissioning, conflict-aware scheduling, durable dedupe, display payloads, and result materialization for `ModelToolLoop`.
- **`prompts/`**: orchestrator runtime prompts (parallel to `vestry/prompts/` registry).

The orchestrator package owns tools and prompt policy; turn lifecycle, provider
selection, retrieval, context, events, and recovery belong to `runtime/`.

### Ledger subsystem (`ledger/`)

- **`db.py`**: async SQLAlchemy engine/session lifecycle, health.
- **`models.py`**: accounts, categories, transactions, budgets, subscriptions, installments, piggy banks, journal/installment flags, events, etc.
- **Multi-currency / FX**: base-currency SSOT, unified FX, journal write cutover, and analytics rebuilt land in ledger + migrations after 2026-03-17 (e.g. `2231856`, Alembic **0005**); `repositories/fx.py` feeds aggregates and reporting.
- **`repositories/base.py`**: canonical-ledger resolution; **single-ledger** semantics.
- **`repositories/`**: `transaction`, `account`, `category`, `budget`, `subscription`, `installment`, `installment_confirmation`, `piggy_bank`, `ledger`, `analytics`, `fx`, etc. — **primary persistence boundary** for CRUD and SQL analytics.
- **`repositories/subscription.py`**: subscription CRUD; **`run_auto_post`** posts due rows via `TransactionWriteService.create_transaction`, **`async with session.begin_nested()`** per subscription so one failure does not roll back the whole batch. Create/update call **`resolve_expense_category_id`** for non-null `category_id`. **`presentation/routers/subscriptions.py`** maps **`ValueError`** from the repository to **HTTP 400** on create/patch.
- **`repositories/transaction.py`**: listing/CRUD and category resolution for reads/writes aligned with `transaction_write` (expense/income category by ledger + type; **no** “leaf-only” requirement on write).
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

Aligned with **`App.tsx`** nested routes under `AppLayout` (see **`components/layout/AppLayout.tsx`** — flex column + **`min-h-0`** on scroll regions so chat main pane scrolls correctly).

- **`landing/`**: marketing home (`/`).
- **`quant/`**: quantitative dashboard (`/quant`).
- **`ChatPage/`**: streamed chat, sessions, verification UI, wealth sidebar (`/chat`); modular stack (`useAgentAnalyzeStream`, `useChatPageController`, `chatPageReducer`, `chatStreamUtils`, Vitest). Proposal UX: **`ProposalTableCard.tsx`** + **`proposalTableDisplay.ts`** (normalized table copy); history replay uses **`isToolPermissionHistoryRow`** (+ related helpers in **`chatStreamUtils`**) so synthetic “approved tool permission” lines are not shown as standalone user turns.
- **`RuntimeInspectorPage/`**: developer-oriented runtime/stream inspection (`/chat/runtime-inspector`).
- **`TransactionsPage/`**: journal, quick-add, tag-driven history (`/transactions`).
- **`AccountsPage/`**, **`AccountDetailPage/`**: account list and detail (`/accounts`, `/accounts/:id`).
- **`BudgetingPage/`**: budgets (`/budgeting`).
- **`CategoriesPage/`**: category management (`/categories`).
- **`InstallmentsPage/`**: installment management (`/installments`).
- **`SavingsPage/`**: piggy banks (`/savings`).
- **`SubscriptionsPage/`**: recurring expenses (`/subscriptions`).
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

- **`alembic/`**: migrations; chain from single-ledger + journal through hierarchy and budgeting:
  - `20260212_0001_create_ledger_schema.py`
  - `20260316_0002_enhance_installments.py` … `0004` installment frequency / confirmations
  - `20260316_0003_consolidate_single_ledger.py`
  - `20260317_0005_add_journal_ledger_foundation.py`
  - `20260320_0006_add_transaction_and_installment_exclusion_flags.py`
  - `20260402_0007_hierarchical_categories.py` — `parent_id`, per-parent name uniqueness, category paths
  - `20260403_0008_account_card_network.py`, `0009_account_reconciliation.py`
  - `20260406_0010_credit_card_profiles.py` … `0012_budget_scope_model.py`
  - `20260407_0013_category_is_budgetable.py`, `0014_income_categories_not_budgetable.py`, `0015_repair_legacy_category_type_mismatches.py`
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
| `vestry/runtime/loop/engine.py` | Framework-free `VestryLoop` turn lifecycle |
| `vestry/runtime/loop/model_loop.py` | Dynamic provider/model/tool loop |
| `vestry/runtime/loop/event_stream.py` | Single run event envelope and sequence owner |
| `vestry/runtime/loop/context_assembly.py` | Active-chain provider input and exact context budget |
| `vestry/runtime/turn_coordinator.py` | Admission, scopes, permission continuation, persistence |
| `vestry/runtime/session_actor.py` | Resident per-session actor, event persistence/replay/fan-out |
| `vestry/runtime/durable_intent.py` | Durable frontier leases and exact-once tool journal |
| `vestry/runtime/contracts.py` | Authoritative runtime event schemas |
| `vestry/presentation/routers/agents.py` | `/agents/ws`, proposal groups, model/skill preferences |
| `vestry/ledger/repositories/base.py` | Canonical single-ledger resolution |
| `vestry/ledger/repositories/transaction.py` | Transaction CRUD, tags, history, category resolution |
| `vestry/ledger/repositories/subscription.py` | Subscriptions + isolated savepoint auto-post |
| `vestry/presentation/routers/subscriptions.py` | Subscription REST; 400 on bad category payload |
| `vestry/agents/ledger/tools.py` | propose_* tools; category fuzzy match (full tree) |
| `alembic/versions/20260316_0003_consolidate_single_ledger.py` | Irreversible multi-ledger → single ledger |
| `frontend/src/main.tsx` | Web app entry |
| `frontend/src/App.tsx` | Router, providers, GlobalNav, routes |
| `frontend/src/components/layout/AppLayout.tsx` | App chrome; **`min-h-0`** flex children for correct overflow scrolling (e.g. chat column) |
| `frontend/src/pages/ChatPage/proposalTableDisplay.ts` | Proposal table labels / display helpers for `ProposalTableCard` |
| `tests/test_turn_coordinator_persistence.py` | Coordinator interaction/event persistence contract |
| `tests/test_turn_coordinator_event_ownership.py` | One gap-free, non-restamped run event sequence |
| `tests/test_durable_tool_execution.py` | Tool execute/replay/uncertain and semantic read dedupe |
| `frontend/src/shared/api/runtime.ts` | API base URL and auth token resolution |
| `packages/cli/src/index.tsx` | Packaged `vestry` CLI entry |
| `vestry/cli/entry.py` | Python CLI/TUI entry |
| `pyproject.toml` | Python project metadata and deps |
| `frontend/package.json` | Frontend tooling and codegen scripts |
| `justfile` | Dev/test/docker tasks |
| `config/.env.local` | Local secrets and env; repo `.gitignore` ignores `config/` (2026-03-27), so rely on a private copy or template — see `CLAUDE.md` / team conventions |

---

## Primary data and AI paths

1. **Chat / analyze (Vestry Loop)**
   `presentation/routers/agents.py` → `SessionManager` / `SessionActor` → `TurnCoordinator` → `VestryLoop` → optional `ContextRetrievalService` → `ModelToolLoop` → `AnswerVerifier`; `RunEventEmitter` supplies the single ordered event stream persisted by the actor.

2. **CRUD / reporting**  
   `presentation/routers/*` → `ledger/repositories/*` → PostgreSQL (often **direct** repository construction; application layer not always interposed).

3. **Single-ledger semantics**  
   Operational ledger is canonical per `ledger/repositories/base.py`; historical multi-ledger identity is expressed via **transaction tags**, not parallel active ledgers.

---

## Structural notes and risks

- **Clean Architecture is partial**: many CRUD routers construct ledger repositories directly; some code still reaches `presentation.schemas` from lower layers.
- **Runtime event seam**: `runtime.contracts` is authoritative; align package CLI schemas and the WebSocket projector/hydration consumers when changing an event.
- **Dual CLIs**: `packages/cli` (HTTP/OpenAPI) vs `vestry/cli` (in-process). Both are supported; contributors should pick by integration target.
- **Frontend layering**: components-first with mixed data access (generated hooks, feature `api.ts`, raw streaming). `RuntimeInspectorPage` reflects tooling for debugging the new runtime path.
- **`infrastructure/repositories`**: non-repository; avoid placing new persistence code there.

---

## Recent changes (this scan / live stack notes)

- **Chat permission continuation** — `TurnCoordinator` and `PermissionSession` persist the private continuation checkpoint before publishing a permission request. The same `SessionActor` run identity resumes through `ModelToolLoop`; nested snapshots cross persistence/event seams through `vestry.runtime.json_types`.
- **Ledger proposals in chat** — **`agents/ledger/tools.py`**: **`_resolve_transaction_references`** returns resolution metadata for UI; **`revision.details`** carries display-facing fields consumed by the proposal table path.
- **Chat UI** — **`ProposalTableCard`** + **`proposalTableDisplay.ts`**; **`chatStreamUtils`** **`isToolPermissionHistoryRow`** and nearby replay helpers normalize history so permission rows do not masquerade as user prompts. **`AppLayout`** flex + **`min-h-0`** keeps the chat body scrollable inside the shell.
- **Route table** — **`AccountsPage`**, **`AccountDetailPage`**, **`BudgetingPage`**, **`CategoriesPage`** are first-class **`App.tsx`** routes ( **`LedgerSettingsPage`** is no longer a dedicated route in this shell).

**Earlier stack (still current):** hierarchical categories (Alembic **`0007`**–**`0015`**), transaction category resolution (parent/child allowed), subscriptions auto-post savepoints + **400** on bad category — see **Backend** sections above and `git log` for SHA-level detail.
