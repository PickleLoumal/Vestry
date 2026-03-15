# Vestry Project Structure

*Last scanned: 2026-03-15T05:32:00Z*

## Backend (vestry/)

### Domain Layer
- `entities/`: core finance models such as `Transaction`, `Portfolio`, `Asset`, `CashFlowItem`, and `PiggyBank`.
- `interfaces/`: protocol contracts for agents, orchestration, repositories, and external services (`IOrchestrator`, `IPipelineService`, `ITransactionRepository`, `IPiggyBankRepository`, `IMarketDataClient`, `ILLMClient`).
- `health.py`: degradation/status models (`DataHealthStatus`, `DataHealthReport`).
- Note: the contract layer lags the runtime breadth; many concrete ledger repositories still do not have matching domain interfaces.

### Application Layer
- `services/analysis.py`: API-facing analysis orchestration entry.
- `services/pipeline.py`: streamed multi-agent pipeline (`orchestrator -> scout/quant -> guardian -> strategist`).
- `services/references.py`: reference/provenance collection and normalization.
- `services/transaction_parse.py`: natural-language bookkeeping and transaction parsing flow.
- `services/habit.py`: behavioral / recurring-finance application logic.
- `admin/`: maintenance flows such as ledger reset and administrative operations.

### Infrastructure Layer
- `clients/`: external adapters for LLMs, market/search, and agent tooling (`llm.py`, `langchain_llm.py`, `market.py`, `xai_agent.py`).
- `rag/`: vector memory, tiered knowledge storage, embeddings, loaders, and success-case learning (`store.py`, `memory.py`, `knowledge_store.py`).
- `repositories/`: effectively a legacy placeholder package; real runtime repositories live under `vestry/ledger/repositories`.

### Presentation Layer
- `app.py`: FastAPI factory, CORS, telemetry, structured logging middleware, startup prewarm, and background subscription auto-post loop.
- `routers/`: HTTP endpoints for `health`, `admin`, `transactions`, `accounts`, `categories`, `piggy_banks`, `ledgers`, `budgets`, `subscriptions`, `installments`, `quant`, `agents`, `market`, and `context`.
- `schemas/`: Pydantic DTOs, schema registry, and streaming contracts injected into OpenAPI.
- `dependencies/`: auth gate and DI providers.

### Agents And Orchestration
- `agents/scout/`: web and market intelligence collection, source/tool adapters, synthesis helpers.
- `agents/quant/`: ledger analytics, simulation engines, quantitative tools.
- `agents/guardian/`: post-hoc verification, ground-truth lookup, and audit logic.
- `agents/strategist/`: final synthesis and response formatting.
- `orchestrator/`: LangGraph / ReAct routing, planning models, tool aggregation, graph state, and prompt assembly for agent coordination.

### Ledger Subsystem (Runtime Data Layer)
- `ledger/db.py`: async engine/session lifecycle and DB health checks.
- `ledger/models.py`: SQLAlchemy models for ledgers, accounts, categories, transactions, budgets, subscriptions, installments, piggy banks, and events.
- `ledger/repositories/`: concrete runtime repository implementations (`ledger`, `account`, `category`, `transaction`, `analytics`, `budget`, `subscription`, `installment`, `piggy_bank`).
- `ledger/reconcile.py`: ledger reconciliation support.
- Note: this is infrastructure in practice but remains its own top-level runtime package.

### Other Runtime Packages
- `cli/`: first-class CLI surface with Typer commands and a Textual TUI (`entry.py`, `main.py`, `tui/app.py`).
- `prompts/`: prompt assembler, shared prompt rules, and agent-specific prompt trees.
- `utils/`: tracing and runtime helpers.
- `config.py`: global environment/settings model.
- `logging.py`: structured logging bootstrap and logger helpers.

## Frontend (frontend/src/)

### App Entry And Shell
- `main.tsx`: real React entrypoint; mounts `App.tsx`.
- `App.tsx`: actual app shell with `QueryClientProvider`, `BrowserRouter`, single `GlobalNav`, shared market data hook, and live route table.
- `app/index.tsx`: alternate older app root that is no longer the runtime entry path.
- `app/providers/`: thin provider re-export layer.

### Pages
- `landing/`: marketing home route (`/`).
- `quant/`: quantitative dashboard (`/quant`).
- `TransactionsPage/`: transaction journal and quick-add flow (`/transactions`).
- `SavingsPage/`: piggy-bank management (`/savings`).
- `ChatPage/`: streaming chat, session history, verification, and wealth sidebar (`/chat`).
- `ChangelogPage/`: release notes (`/changelog`).
- `LedgerSettingsPage/`: ledger/account/category configuration (`/settings/ledger`).
- `SubscriptionsPage/`: recurring expense management (`/subscriptions`).

### Components-First Runtime Layout
- `components/`: the main UI bucket; absorbs roles that ideal FSD would split into `widgets/`, `features/`, and `entities`.
- Representative areas include `components/dashboard/`, `components/transactions/`, `components/savings/`, `components/subscriptions/`, `components/widgets/`, `components/contracts/`, and `components/ui/`.
- `components/ui/GlobalNav.tsx` is the shared app chrome and now consumes shared market data passed from `App.tsx`.

### Shared Infrastructure
- `shared/api/`: Orval-generated endpoints/models/zod plus hand-written request infrastructure:
  - `fetcher.ts`: shared REST client.
  - `streaming.ts`: NDJSON parser and stream helpers.
  - `runtime.ts`: runtime URL/token resolution helpers.
- `shared/config.ts`: frontend app and API config.
- Top-level `hooks/` and `lib/` still act as shared infra outside strict FSD boundaries.
- `hooks/useMarketData.ts`: app-shell shared market data loader.
- `hooks/useApi.ts`: older manual API hook that now shares runtime defaults but still uses direct `fetch`.

### Frontend Structure Note (FSD Divergence)
- The live runtime is `pages + components + shared`, not a strict `app/pages/widgets/features/entities/shared` tree.
- There is no dedicated top-level `features/`, `widgets/`, or `entities` directory.
- `app/index.tsx` has drifted stale relative to `App.tsx`.
- Data-fetching strategy is mixed: newer surfaces use `shared/api` helpers and generated contracts, while older code still uses manual hooks or local wrappers.

## Key Files

| File | Purpose |
|------|---------|
| `vestry/presentation/app.py` | FastAPI entry and lifecycle wiring |
| `vestry/cli/entry.py` | Runtime CLI / TUI dispatcher |
| `vestry/prompts/assembler.py` | Prompt assembly and registry fallback orchestration |
| `frontend/src/main.tsx` | Active React runtime entry |
| `frontend/src/App.tsx` | Active router, providers, nav shell, and shared market-data owner |
| `frontend/src/app/index.tsx` | Alternate older app root (not used by `main.tsx`) |
| `frontend/src/shared/api/runtime.ts` | Shared frontend API URL/token runtime resolution |
| `vestry/config.py` | Central env/settings model |
| `pyproject.toml` | Python package and dependencies |
| `frontend/package.json` | Frontend dependencies and scripts |
| `justfile` | Local task runner commands |
| `config/.env.local` | Local environment configuration |

## Cross-Layer Dependency Notes

- Primary AI runtime path:
  - `presentation/routers/agents.py` -> `application/services/pipeline.py` -> `agents/*` + `orchestrator/*` -> shared schemas/contracts
- Primary CRUD runtime path:
  - `presentation/routers/*` -> `ledger/repositories/*` -> PostgreSQL
- Notable backend coupling:
  - Many CRUD routers still bypass the application layer and talk directly to ledger repositories.
  - `application` and `orchestrator` still reference `presentation.schemas` in multiple places.
  - `ledger/repositories` is the real runtime repo surface even though `infrastructure/repositories` still exists conceptually.
- Notable frontend coupling:
  - The frontend remains `components/`-first rather than strict FSD.
  - Some shared/UI surfaces still reach into page modules, creating page-to-shared boundary inversion.
  - API-layer migration is in progress rather than complete.

## Structural Issues Detected

- Backend Clean Architecture is only partially enforced:
  - CRUD routers often instantiate ledger repositories directly.
  - Domain interfaces are incomplete relative to the concrete repository surface.
  - `market` and `context` router logic still contains direct external-client behavior that ideally belongs in infrastructure/application.
- Repository placement is conceptually confusing:
  - `vestry/infrastructure/repositories/` is effectively legacy.
  - `vestry/ledger/repositories/` is the real persistence surface.
- Frontend app-root drift exists:
  - `frontend/src/main.tsx` uses `App.tsx`.
  - `frontend/src/app/index.tsx` remains as an alternate, older root.
- Frontend layering drift exists:
  - `components/ui/GlobalNav.tsx` depends on page-level chat environment UI.
  - `shared/api` is modernizing the data layer, but not all consumers are migrated.

## Recent Changes

- `vestry/cli/` is now a real first-class runtime surface with Typer + Textual entry paths.
- `vestry/prompts/` has grown into a substantial subsystem with `assembler.py`, shared rules, and agent-specific prompt trees.
- `frontend/src/App.tsx` is now the real shell that owns `GlobalNav` and shared market data; `frontend/src/app/index.tsx` has become a stale alternate root.
- `SubscriptionsPage` is now a first-class route and page surface alongside ledger settings.
- Frontend API runtime centralization is underway:
  - added `frontend/src/shared/api/runtime.ts`
  - chat/session/environment/market flows now use shared URL/token helpers
  - `ChatPage` now routes streaming through `streamAgentChat()`
- Added `tests/test_frontend_chat_api_wiring.py` to guard against hardcoded API URL/token regressions in chat-related surfaces.
