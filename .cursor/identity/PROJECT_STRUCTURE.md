# Vestry Project Structure

*Last scanned: 2026-03-16T11:37:19Z*

## Backend (vestry/)

### Domain Layer
- `entities/`: core finance types such as `Transaction`, `Asset`, `Portfolio`, `PiggyBank`, and cash-flow/reporting models.
- `interfaces/`: protocols for orchestration, agents, repositories, and external clients (`IOrchestrator`, `IPipelineService`, `ITransactionRepository`, `IMarketDataClient`, `ILLMClient`).
- `health.py`: degradation and health-report contracts.
- Note: the public protocol surface is still narrower than the concrete runtime repository surface.

### Application Layer
- `services/analysis.py`: API-facing analysis entry used by agent routes.
- `services/pipeline.py`: main streamed AI runtime, reference capture, entity extraction, success-case learning, and session persistence.
- `services/transaction_parse.py`: natural-language bookkeeping and transaction parsing flow.
- `services/references.py`: shared provenance/reference normalization.
- `services/habit.py`: recurring-finance / behavioral logic.
- `admin/`: destructive reset/import/diagnostic flows (`reset_ledger.py`, `import_cookie.py`, `diag.py`) used by admin router and operator workflows.

### Infrastructure Layer
- `clients/`: LLM, LangChain, x.ai agent-tools, and market/search adapters.
- `rag/`: `RagStore`, `KnowledgeStore`, `MemoryService`, digest/entity extraction, loaders, and tiered memory models.
- `repositories/`: effectively legacy placeholder scaffolding; the live persistence path is no longer here.

### Presentation Layer
- `app.py`: real FastAPI factory; registers routers, telemetry/logging middleware, OpenAPI streaming schemas, ledger prewarm, and subscription auto-post background loop.
- `routers/`: `health`, `admin`, `agents`, `transactions`, `accounts`, `categories`, `budgets`, `subscriptions`, `installments`, `piggy_banks`, `ledgers`, `quant`, `market`, and `context`.
- `schemas/`: request/response DTOs, streaming chunk contracts, and schema injection helpers.
- `dependencies/`: auth gates plus cached provider composition root.

### Agents
- `agents/scout/`: research, source/tool selection, web/market inputs, and memory/context helpers.
- `agents/quant/`: ledger analytics, cashflow/risk/valuation engines, calculation helpers, and quant report models.
- `agents/guardian/`: verification/audit logic, formula extraction/normalization, and post-hoc fact checking.
- `agents/strategist/`: final markdown synthesis and formatter utilities.

### Orchestrator
- `orchestrator/agent.py`, `graph.py`, `models.py`, `tools.py`, `prompts/`: LangGraph/ReAct planning, tool execution, event streaming, and orchestration state.
- Current runtime is effectively orchestrator-led tool collection plus strategist synthesis; Guardian is more important as a follow-up verification surface than as a blocking inline stage.

### Ledger Subsystem (runtime data layer)
- `ledger/db.py`: async engine/session lifecycle and DB health checks.
- `ledger/models.py`: SQLAlchemy models for ledgers, accounts, categories, transactions, budgets, subscriptions, installments, piggy banks, and events.
- `ledger/repositories/base.py`: canonical-ledger resolution; this is where single-ledger semantics are enforced.
- `ledger/repositories/transaction.py`: transaction CRUD, pagination, tag-filtered history views, summary, and category breakdown.
- `ledger/repositories/analytics.py`: SQL single source of truth for net worth, cash flow, and aggregate metrics.
- `ledger/repositories/`: concrete runtime repositories for ledger/account/category/transaction/budget/subscription/installment/piggy-bank/analytics.
- `ledger/reconcile.py`: reconciliation helpers.

### Other Runtime Packages
- `cli/`: Python operator surface with Typer commands, Textual TUI, and a REPL path.
- `prompts/`: prompt registry, assembler, shared rules/personas, and agent-specific prompt trees.
- `config.py`: environment/settings model.
- `logging.py`: structured logging bootstrap.
- `utils/`: tracing and citation/runtime helpers.
- `domain/identity/`: markdown identity files are import-adjacent documentation, not part of the runtime architecture.

## Frontend (frontend/src/)

### App Entry And Shell
- `main.tsx`: active React entrypoint.
- `App.tsx`: real shell; owns `QueryClientProvider`, `BrowserRouter`, the live route table, the single `GlobalNav`, and shared market-data loading.
- `app/index.tsx`: stale alternate app root; no longer matches the live runtime or full route list.
- `app/providers/`: thin React Query provider re-export layer.

### Pages
- `landing/`: marketing home route.
- `quant/`: quantitative dashboard surface.
- `TransactionsPage/`: transaction journal and sticky quick-add workflow.
- `SavingsPage/`: piggy-bank management.
- `ChatPage/`: streamed assistant/chat workspace with session history, verification, and wealth sidebar.
- `ChangelogPage/`: release notes surface.
- `LedgerSettingsPage/`: canonical-ledger settings and account/category administration.
- `SubscriptionsPage/`: recurring expense management.

### Components-First Runtime Layout
- `components/transactions/`: `QuickAddForm`, `AiParseInput`, `TransactionList`, `TransactionCard`, selectors, and feature-local API/types.
- `components/subscriptions/`: subscription cards, form modal, and local data hooks.
- `components/savings/`: piggy-bank CRUD and detail flows.
- `components/dashboard/`: quant cards, charts, and analytics widgets.
- `components/ui/`: app chrome and primitives, including `GlobalNav`.
- `components/widgets/`: markdown/citation widgets and other cross-surface blocks.
- `components/layout/`, `components/common/`, `components/contracts/`: mixed older/shared UI roots with some stale or lightly used surfaces.
- There is no strict top-level `features/`, `entities`, or `widgets` tree; the live frontend is explicitly `pages + components + shared + hooks + lib`.

### Shared Infrastructure
- `shared/api/`: generated Orval/OpenAPI endpoint/model/zod clients plus runtime helpers (`fetcher.ts`, `runtime.ts`, `streaming.ts`, `openapi.json`, `schema.ts`).
- `shared/config.ts`: frontend config.
- top-level `hooks/`: shared hooks such as `useMarketData`.
- top-level `lib/`: shared utilities such as `lib/utils.ts`.
- Data access is mixed by surface:
  - generated React Query hooks in settings/admin-heavy screens
  - feature-local `components/*/api.ts` wrappers in transactions/subscriptions/savings
  - direct streaming/custom fetch in chat
  - legacy `hooks/useApi.ts` still used by quant/dashboard code

### Frontend Structure Note (FSD Divergence)
- The repo does not currently follow strict Feature-Sliced Design.
- `components/` absorbs responsibilities that a stricter FSD tree would split into `widgets/`, `features/`, and `entities`.
- `shared/` is mostly API/config infrastructure rather than the full bottom-layer UI/runtime surface.
- `GlobalNav` is app-owned in `App.tsx`, but it still imports some page-owned chat context UI, which inverts the intended shared/page boundary.

## Supporting Top-Level Directories

### Runtime / Client Surfaces
- `packages/cli/`: packaged TypeScript Ink CLI; `just cli`, `cli-build`, and the shipped `vestry` binary point here.
- `ios/Vestry/`: real SwiftUI client surface with dashboard/chat/transactions/subscriptions/settings features, services, models, and navigation.
- Root `app.tsx`, root `components/`, root `lib/`, and root `package.json`: detached prototype/sandbox React surface; not the production frontend.

### Schema / Data / Docs
- `alembic/`: database migration boundary; `20260316_0003_consolidate_single_ledger.py` is the irreversible single-ledger consolidation migration.
- `tests/`: substantial cross-layer contract/regression suite spanning agents, routers, CLI/admin, SQL analytics, frontend API wiring, and single-ledger architecture.
- `docs/`: human-authored docs and implementation plans.
- `second_brain/` + `second_brain_site/`: documentation pipeline inputs/outputs alongside `mkdocs.yml`.
- `data/`: local datasets and mutable knowledge artifacts (including local vector/chroma state).

## Key Files

| File | Purpose |
|------|---------|
| `vestry/presentation/app.py` | FastAPI entry, router wiring, telemetry, logging, startup/shutdown |
| `vestry/presentation/dependencies/providers.py` | Real backend composition root for agents, tools, memory, RAG, and services |
| `vestry/application/services/pipeline.py` | Main streamed AI runtime |
| `vestry/ledger/repositories/base.py` | Canonical-ledger resolution and single-ledger default semantics |
| `vestry/ledger/repositories/transaction.py` | Transaction CRUD plus tag-driven historical slicing |
| `alembic/versions/20260316_0003_consolidate_single_ledger.py` | Irreversible multi-ledger -> single-ledger consolidation |
| `frontend/src/main.tsx` | Active React entry |
| `frontend/src/App.tsx` | Active router, providers, `GlobalNav`, and market-data owner |
| `frontend/src/app/index.tsx` | Older alternate app root (stale) |
| `frontend/src/shared/api/runtime.ts` | Shared frontend API URL/token resolution |
| `packages/cli/src/index.tsx` | Packaged `vestry` CLI entry |
| `vestry/cli/entry.py` | Python CLI/TUI entry |
| `ios/Vestry/VestryApp.swift` | SwiftUI app root |
| `pyproject.toml` | Python packaging/runtime dependencies |
| `frontend/package.json` | Vite/React web client dependencies and codegen scripts |
| `justfile` | Operational task runner |
| `mkdocs.yml` | Docs site build configuration |
| `config/.env.local` | Local environment configuration |

## Cross-Layer Dependency Notes

- Primary AI runtime path:
  - `presentation/routers/agents.py` -> `application/services/analysis.py` / `pipeline.py` -> `orchestrator/*` + `agents/*` + `infrastructure/rag/*`
- Primary CRUD runtime path:
  - `presentation/routers/*` -> `ledger/repositories/*` -> PostgreSQL
- Current single-ledger compatibility path:
  - historical ledger identity survives mainly as transaction `tags`, not as active operational ledgers
- CLI split:
  - `packages/cli` is an HTTP/OpenAPI client over the backend
  - `vestry/cli` calls backend/application/ledger internals directly
- Notable backend coupling:
  - many CRUD routers still bypass the application layer and instantiate ledger repositories directly
  - `application` / `agents` / `orchestrator` still depend on `presentation.schemas` contracts in some places
  - `ledger/repositories` is the real persistence boundary even though `infrastructure/repositories` still exists conceptually
- Notable frontend coupling:
  - the frontend remains `components/`-first rather than strict FSD
  - `GlobalNav` reaches into `pages/ChatPage`, creating a shared-to-page boundary inversion
  - the data layer still mixes generated hooks, feature-local wrappers, streaming clients, and older manual hooks

## Structural Issues Detected

- Backend Clean Architecture is only partially enforced:
  - CRUD routers often instantiate ledger repositories directly
  - domain interfaces are incomplete relative to the concrete repository surface
  - `market` and `context` routers still keep some direct external-client behavior
- Repository placement remains conceptually confusing:
  - `vestry/infrastructure/repositories/` is effectively legacy
  - `vestry/ledger/repositories/` is the real runtime persistence surface
- AI runtime docs can be misleading if read literally:
  - the live stream path is closer to `Orchestrator -> Strategist`
  - Guardian is now more visible as a follow-up verification surface than as an inline stage
- Frontend app-root drift exists:
  - `frontend/src/main.tsx` uses `App.tsx`
  - `frontend/src/app/index.tsx` remains as a stale alternate root
- Frontend layering drift exists:
  - shell chrome still imports page-owned code
  - multiple generations of API access coexist
- Tooling/runtime duplication exists:
  - Python CLI (`vestry/cli`) and packaged TypeScript CLI (`packages/cli`) are both real surfaces
  - the detached root React prototype can confuse contributors about the primary web app

## Recent Changes

- Single-ledger consolidation is now first-class architecture:
  - `alembic/versions/20260316_0003_consolidate_single_ledger.py`
  - canonical-ledger resolution in `vestry/ledger/repositories/base.py`
  - multi-ledger runtime identity reduced to historical transaction tags
- Transaction/admin/CLI flows now use tag-driven historical slicing instead of active ledger selection.
- Legacy ledger-tag mapping has been repaired to preserve original Chinese tags (`日常开支`, `固定支出`, `意外支出`) across migration/import/reset flows.
- `TransactionsPage` is now tag-driven, and `QuickAddForm` has explicit in-form tag selection inside the field grid.
- `packages/cli` and `ios/Vestry` both deserve first-class mention in the structure map; they are no longer negligible side surfaces.
- The generated frontend API layer has expanded significantly around single-ledger contract cleanup and tag-based transaction views.
- New contract coverage now guards the architecture shift:
  - `tests/test_single_ledger_frontend_contracts.py`
  - `tests/test_legacy_ledger_tag_mapping.py`
